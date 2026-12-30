#!/usr/bin/env python3
"""Docs drift check: pages cite what they describe; flag citations gone stale.

Decision: docs/superpowers/decisions/docs-drift-check.md (opensrm-wwfc.5).

A page declares its sources, either in YAML front matter (markdown pages)
or in the manifest the config names (files that cannot carry front matter):

    sources:
      path:   [<member>/<repo-relative path>, ...]
      symbol: [<member>/<path>.py::<Name or Class.method>, ...]
      env:    [<member>:<ENV_VAR or PREFIX_*>, ...]
      field:  [<dotted v2 manifest path, "[]" for array items>, ...]
      command: [<member>:<script> [subcommand] [--flag ...], ...]

Commands:

    check    --config docs-drift.yaml --root <dir holding the member checkouts> [--list-uncited]
             exit 0: every citation holds; 2: stale citations (one per line);
             1: could not run (never a pass).
    affected --config docs-drift.yaml --changed <member>/<path> ...
             the pages citing any changed path (or a symbol in it); exit 0.

Deterministic: files are read, Python is parsed with ast, nothing is run or
imported. Needs PyYAML.
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
import tomllib
from pathlib import Path

import yaml

KINDS = ("path", "symbol", "env", "field", "command")


class ConfigError(Exception):
    """The check could not run: exit 1."""


# --- reading declarations -------------------------------------------------


def front_matter(text: str) -> dict | None:
    """The YAML front matter of a markdown page, or None if it has none.

    Read as MkDocs reads it: a leading BOM is ignored, and the fence lines
    are ``---`` with optional trailing spaces or tabs.
    """
    lines = text.removeprefix("\ufeff").split("\n")
    if lines[0].rstrip(" \t\r") != "---":
        return None
    for end in range(1, len(lines)):
        if lines[end].rstrip(" \t\r") == "---":
            break
    else:
        raise ValueError("front matter is not closed by a '---' line")
    data = yaml.safe_load("\n".join(lines[1:end])) or {}
    if not isinstance(data, dict):
        raise ValueError("front matter is not a mapping")
    return data


def normalise_sources(raw, where: str) -> dict[str, list[str]]:
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}: sources must be a mapping of kind to list")
    out: dict[str, list[str]] = {}
    for kind, items in raw.items():
        if kind not in KINDS:
            raise ConfigError(f"{where}: unknown citation kind {kind!r} (known: {', '.join(KINDS)})")
        if not isinstance(items, list) or not all(isinstance(i, str) and i for i in items):
            raise ConfigError(f"{where}: sources.{kind} must be a list of non-empty strings")
        out[kind] = items
    return out


def load_config(path: Path) -> dict:
    try:
        cfg = yaml.safe_load(path.read_text())
    except (OSError, yaml.YAMLError) as e:
        raise ConfigError(f"config {path}: {e}") from e
    if not isinstance(cfg, dict):
        raise ConfigError(f"config {path}: not a mapping")
    for key in ("roots", "members"):
        if not isinstance(cfg.get(key), list) or not cfg[key]:
            raise ConfigError(f"config {path}: '{key}' must be a non-empty list")
    cfg.setdefault("schema_root", "ServiceManifest")
    cfg["base"] = path.resolve().parent
    return cfg


def declarations(cfg: dict) -> tuple[dict[str, dict[str, list[str]]], list[str]]:
    """Map each page (repo-relative) to its sources; also the pages citing nothing."""
    base: Path = cfg["base"]
    pages: dict[str, dict[str, list[str]]] = {}
    uncited: list[str] = []
    seen: set[str] = set()
    for pattern in cfg["roots"]:
        matched = sorted(p for p in base.glob(pattern) if p.is_file())
        if not matched:
            raise ConfigError(f"root {pattern!r} matches no file")
        for p in matched:
            rel = p.relative_to(base).as_posix()
            if rel in seen:
                continue
            seen.add(rel)
            try:
                fm = front_matter(p.read_text(encoding="utf-8"))
            except (ValueError, yaml.YAMLError) as e:
                raise ConfigError(f"{rel}: {e}") from e
            if fm and "sources" in fm:
                pages[rel] = normalise_sources(fm["sources"], rel)
            else:
                uncited.append(rel)
    manifest = cfg.get("manifest")
    if manifest:
        mpath = base / manifest
        try:
            data = yaml.safe_load(mpath.read_text()) or {}
        except (OSError, yaml.YAMLError) as e:
            raise ConfigError(f"manifest {manifest}: {e}") from e
        if not isinstance(data, dict):
            raise ConfigError(f"manifest {manifest}: not a mapping of file to sources")
        for rel, entry in data.items():
            if not (base / rel).is_file():
                raise ConfigError(f"manifest {manifest}: {rel} is not a file in this repo")
            if rel in pages:
                raise ConfigError(f"{rel}: cited in both front matter and {manifest}")
            if not isinstance(entry, dict) or "sources" not in entry:
                raise ConfigError(f"manifest {manifest}: {rel} has no 'sources'")
            pages[rel] = normalise_sources(entry["sources"], f"{manifest}:{rel}")
            if rel in uncited:
                uncited.remove(rel)
    return pages, uncited


# --- checking one citation ------------------------------------------------


def split_member(cite: str, members: list[str], sep: str) -> tuple[str, str]:
    member, _, rest = cite.partition(sep)
    if not rest or member not in members:
        raise ValueError(f"must start with a member ({', '.join(members)}) then {sep!r}")
    return member, rest


def _bound_names(node: ast.stmt) -> set[str]:
    """Names a statement defines: a def or class, or a plain assignment."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return {node.name}
    if isinstance(node, ast.Assign):
        return {t.id for t in node.targets if isinstance(t, ast.Name)}
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
        return {node.target.id}
    return set()


def defines(tree: ast.Module, dotted: str) -> bool:
    """Whether ``Name`` or ``Class.member`` is defined at module level."""
    body = tree.body
    parts = dotted.split(".")
    for i, name in enumerate(parts):
        found = None
        for node in body:
            if name in _bound_names(node):
                found = node
        if found is None:
            return False
        if i < len(parts) - 1:
            if not isinstance(found, ast.ClassDef):
                return False
            body = found.body
    return True


def env_literal_in(src: Path, name: str) -> bool:
    """A string literal equal to ``name``; ``PREFIX_*`` matches one that starts
    with PREFIX_, f-string parts included (``f"PREFIX_{x}"``)."""
    prefix = name[:-1] if name.endswith("*") else None
    for f in sorted(src.rglob("*.py")):
        try:
            tree = ast.parse(f.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
                continue
            if node.value == name or (prefix and node.value.startswith(prefix)):
                return True
    return False


def script_module(member_dir: Path, script: str) -> Path | str:
    """The source file of a console script the member's pyproject declares, or why not."""
    pyproject = member_dir / "pyproject.toml"
    if not pyproject.is_file():
        return "no pyproject.toml"
    try:
        project = tomllib.loads(pyproject.read_text(encoding="utf-8")).get("project", {})
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
        return f"pyproject.toml does not parse: {e}"
    if not isinstance(project, dict):
        return "[project] in pyproject.toml is not a table"
    scripts = project.get("scripts", {})
    if not isinstance(scripts, dict):
        return "[project.scripts] in pyproject.toml is not a table"
    target = scripts.get(script)
    if not isinstance(target, str):
        return f"no console script {script!r} in [project.scripts]"
    dotted = target.partition(":")[0].strip()
    if not all(part.isidentifier() for part in dotted.split(".")):
        return f"script {script!r} points at {target!r}, which is not <module>:<function>"
    module = dotted.replace(".", "/")
    for f in (member_dir / "src" / f"{module}.py", member_dir / "src" / module / "__init__.py"):
        if f.is_file():
            return f
    return f"script {script!r} points at {target!r}, which has no file under src/"


def _scopes(tree: ast.Module) -> list[tuple[str, list[ast.AST]]]:
    """Each function's own nodes, and the module's, never a nested function's."""
    def own(body: list[ast.stmt]) -> list[ast.AST]:
        nodes: list[ast.AST] = []
        stack: list[ast.AST] = list(body)
        while stack:
            node = stack.pop()
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                continue
            nodes.append(node)
            stack.extend(ast.iter_child_nodes(node))
        return nodes
    scopes = [("<module>", own(tree.body))]
    scopes += [(f.name, own(f.body)) for f in ast.walk(tree) if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))]
    return scopes


def _adds_help(call: ast.Call) -> bool:
    """Whether a parser constructor provably keeps argparse's -h/--help.

    It does with no add_help or a literal add_help=True, and no prefix_chars
    or one containing '-'. Anything else, add_help=False, a computed value,
    **kwargs or a positional past prog that may carry either, reads as no
    help, so a cited -h/--help is stale rather than assumed.
    """
    if len(call.args) > 1:  # past prog, a positional may be add_help or prefix_chars
        return False
    for kw in call.keywords:
        if kw.arg is None:
            return False
        if kw.arg == "add_help" and not (isinstance(kw.value, ast.Constant) and kw.value.value is True):
            return False
        # argparse names help with '-' only when prefix_chars contains it
        if kw.arg == "prefix_chars" and not (isinstance(kw.value, ast.Constant)
                                             and isinstance(kw.value.value, str) and "-" in kw.value.value):
            return False
    return True


def argparse_tree(tree: ast.Module) -> tuple[set[str], dict[str, str], dict[str, set[str]]] | str:
    """Read an argparse CLI built in one function of one module, without running it.

    Returns the root parser names (bound to ArgumentParser(...)), each name
    bound to add_parser("<sub>", ...) on a ROOT parser's add_subparsers()
    object with its subcommand (a nested subcommand is not top level), and
    the option strings each name's add_argument calls declare (a group's
    under its parser; -h/--help under a parser that keeps them). Parsers are
    told apart by name, so the CLI is read in the one scope (a function, or
    the module body) that calls ArgumentParser.

    Returns the reason, a str, instead when it cannot be read that way:
    ArgumentParser is called in no scope or in more than one, the scope binds
    more than one ArgumentParser, or it binds a parser or group name twice.
    """
    def called(call: ast.Call, method: str, on: set[str] | None = None) -> bool:
        f = call.func
        if on is None:
            return (f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else "") == method
        return isinstance(f, ast.Attribute) and f.attr == method and isinstance(f.value, ast.Name) \
            and f.value.id in on

    def assigns_in(nodes: list[ast.AST]) -> list[tuple[str, ast.Call]]:
        return [
            (node.targets[0].id, node.value)
            for node in nodes
            if isinstance(node, ast.Assign) and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name) and isinstance(node.value, ast.Call)
        ]

    building = [(name, nodes) for name, nodes in _scopes(tree)
                if any(called(call, "ArgumentParser") for _, call in assigns_in(nodes))]
    if len(building) != 1:
        if not building:
            return "builds no ArgumentParser"
        where = ", ".join(name for name, _ in building)
        return f"builds an ArgumentParser in {where}, not in exactly one function"
    nodes = building[0][1]
    assigns = assigns_in(nodes)
    roots = {name for name, call in assigns if called(call, "ArgumentParser")}
    if len(roots) > 1:
        # a parents=[...] helper or a second CLI: whose options are whose is not readable
        return f"binds more than one ArgumentParser ({', '.join(sorted(roots))}) in {building[0][0]}"
    # an argument group's add_argument declares options of the parser it belongs to
    group_of = {
        name: call.func.value.id for name, call in assigns
        if (called(call, "add_argument_group") or called(call, "add_mutually_exclusive_group"))
        and isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Name)
    }
    bound = roots | set(group_of) | {
        name for name, call in assigns if called(call, "add_parser") or called(call, "add_subparsers")
    }
    # Every binding of a name counts, so a parser name rebound by any of them
    # is no longer one parser: Name targets (=, :=, +=, annotated, for, with)
    # here, except-as, import-as and match captures in the loop below. A
    # comprehension's own target binds in the comprehension's scope, not here.
    in_comprehension = {
        id(name) for node in nodes if isinstance(node, ast.comprehension)
        for name in ast.walk(node.target)
    }
    targets = [node.id for node in nodes
               if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store) and id(node) not in in_comprehension]
    # and the bindings that are not Name nodes: except ... as, import ... as,
    # and match captures
    for node in nodes:
        if isinstance(node, ast.ExceptHandler) and node.name:
            targets.append(node.name)
        elif isinstance(node, ast.alias):
            targets.append(node.asname or node.name.partition(".")[0])
        elif isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
            targets.append(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            targets.append(node.rest)
    reused = sorted(name for name in bound if targets.count(name) > 1)
    if reused:
        return f"binds {', '.join(reused)} to more than one parser in {building[0][0]}"
    top = {name for name, call in assigns if called(call, "add_subparsers", roots)}
    subs = {
        name: call.args[0].value
        for name, call in assigns
        if called(call, "add_parser", top) and call.args
        and isinstance(call.args[0], ast.Constant) and isinstance(call.args[0].value, str)
    }
    options: dict[str, set[str]] = {
        name: {"-h", "--help"} for name, call in assigns
        if (name in roots or name in subs) and _adds_help(call)
    }
    for node in nodes:
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and node.func.attr == "add_argument" and isinstance(node.func.value, ast.Name):
            flags = {a.value for a in node.args
                     if isinstance(a, ast.Constant) and isinstance(a.value, str) and a.value.startswith("-")}
            owner, seen = node.func.value.id, set()
            while owner in group_of and owner not in seen:  # a group nested in a group
                seen.add(owner)
                owner = group_of[owner]
            options.setdefault(owner, set()).update(flags)
    return roots, subs, options


def check_command(member_dir: Path, command: str) -> str | None:
    """None when <script> [subcommand] [--flag ...] is declared by the member's CLI, else why not."""
    words = command.split()
    if not words or words[0].startswith("-"):
        raise ValueError("must be <member>:<script> [subcommand] [--flag ...]")
    script, rest = words[0], words[1:]
    first_flag = next((i for i, w in enumerate(rest) if w.startswith("-")), len(rest))
    subcommands, flags = rest[:first_flag], rest[first_flag:]
    if any(not f.startswith("-") or "=" in f for f in flags):
        raise ValueError("cite flags, not their values or arguments")
    if len(subcommands) > 1:
        raise ValueError("one subcommand at most")
    module_or_why = script_module(member_dir, script)
    if isinstance(module_or_why, str):
        return module_or_why
    try:
        tree = ast.parse(module_or_why.read_text(encoding="utf-8"))
    except SyntaxError as e:
        return f"{module_or_why.name} does not parse: {e.msg}"
    cli_or_why = argparse_tree(tree)
    if isinstance(cli_or_why, str):
        return f"{module_or_why.name} {cli_or_why}; cite the handler's symbol"
    roots, subs, options = cli_or_why
    # argparse reads a root option only before the subcommand, so a cited
    # subcommand's flags are checked against its own parser alone.
    scope = set(roots)
    if subcommands:
        scope = {name for name, sub in subs.items() if sub == subcommands[0]}
        if not scope:
            return f"{script} has no subcommand {subcommands[0]!r}"
    declared = set().union(*(options.get(name, set()) for name in scope))
    missing = [f for f in flags if f not in declared]
    if missing:
        where = f"{script} {subcommands[0]}" if subcommands else script
        return f"{where} declares no {', '.join(missing)}"
    return None


def schema_defs(schema: dict) -> dict:
    """The schema's named definitions (draft-07 ``definitions`` or 2019+ ``$defs``)."""
    return schema.get("definitions", schema.get("$defs", {}))


def schema_has(schema: dict, dotted: str, start: str) -> bool:
    defs = schema_defs(schema)

    def resolve(node):
        seen = 0
        while isinstance(node, dict) and "$ref" in node and seen < 50:
            ref = node["$ref"]
            if not ref.startswith("#/"):
                return {}
            target = schema
            for part in ref[2:].split("/"):
                target = target.get(part, {}) if isinstance(target, dict) else {}
            node, seen = target, seen + 1
        return node if isinstance(node, dict) else {}

    def variants(node, depth=0):
        node = resolve(node)
        yield node
        if depth > 20:
            return
        for key in ("allOf", "anyOf", "oneOf"):
            for sub in node.get(key, []):
                yield from variants(sub, depth + 1)
        # Type-specific fields (a judgment SLO's measurement, say) are declared
        # only in an if/then branch, so the branches count as declarations.
        for key in ("then", "else"):
            if isinstance(node.get(key), dict):
                yield from variants(node[key], depth + 1)

    current = [defs.get(start, {})]
    for seg in dotted.split("."):
        array = seg.endswith("[]")
        name = seg[:-2] if array else seg
        nxt = []
        for node in current:
            for v in variants(node):
                # A property schema of ``false`` forbids the key (a ``then``
                # forbidding judgment_slo on a non-ai-gate service, say).
                prop = v.get("properties", {}).get(name)
                if prop is not None and prop is not False:
                    nxt.append(prop)
        if not nxt:
            return False
        if array:
            items = [v["items"] for n in nxt for v in variants(n) if isinstance(v.get("items"), dict)]
            if not items:
                return False
            nxt = items
        current = nxt
    return True


def check_citation(kind: str, cite: str, root: Path, cfg: dict, schema: dict | None) -> str | None:
    """None when the citation holds, else why not."""
    members = cfg["members"]
    try:
        if kind == "path":
            member, rel = split_member(cite, members, "/")
            return None if (root / member / rel).exists() else "no such file or directory"
        if kind == "symbol":
            target, sep, name = cite.partition("::")
            if not sep or not name:
                raise ValueError("must be <member>/<file>.py::<Name>")
            member, rel = split_member(target, members, "/")
            f = root / member / rel
            if not f.is_file():
                return "no such file"
            try:
                tree = ast.parse(f.read_text(encoding="utf-8"))
            except SyntaxError as e:
                return f"file does not parse: {e.msg}"
            return None if defines(tree, name) else f"{name} is not defined at module level"
        if kind == "env":
            member, name = split_member(cite, members, ":")
            src = root / member / cfg.get("env_src", "src")
            if not src.is_dir():
                raise ConfigError(f"{member}: no {src.name}/ directory under {root}")
            return None if env_literal_in(src, name) else f"no string literal {name!r} under {member}/{src.name}/"
        if kind == "field":
            if schema is None:
                raise ConfigError("a field citation needs 'schema' in the config")
            start = cfg["schema_root"]
            return None if schema_has(schema, cite, start) else f"not a field of the schema's {start}"
        if kind == "command":
            member, command = split_member(cite, members, ":")
            return check_command(root / member, command)
    except ValueError as e:
        return f"malformed citation: {e}"
    raise ConfigError(f"unknown kind {kind}")


def run_check(cfg: dict, root: Path) -> tuple[list[tuple[str, str, str, str]], int, list[str]]:
    """(stale citations as (page, kind, citation, why), citations checked, uncited pages)."""
    for m in cfg["members"]:
        if not (root / m).is_dir():
            raise ConfigError(f"member {m} is not checked out under {root}")
    pages, uncited = declarations(cfg)
    schema = None
    if cfg.get("schema"):
        try:
            schema = json.loads((root / cfg["schema"]).read_text())
        except (OSError, ValueError) as e:
            raise ConfigError(f"schema {cfg['schema']}: {e}") from e
    if schema is not None:
        start = cfg["schema_root"]
        if start not in schema_defs(schema):
            raise ConfigError(f"schema {cfg['schema']} defines no {start!r} (schema_root)")
    stale = []
    count = 0
    for page, sources in sorted(pages.items()):
        for kind in KINDS:
            for cite in sources.get(kind, []):
                count += 1
                why = check_citation(kind, cite, root, cfg, schema)
                if why:
                    stale.append((page, kind, cite, why))
    return stale, count, uncited


def cited_path(cite: str) -> str:
    """The file or directory a path or symbol citation names."""
    return cite.partition("::")[0].rstrip("/")


def command_paths(cite: str, members: list[str], root: Path | None) -> list[str]:
    """The files a command citation is read from: the member's pyproject.toml,
    and, with a root to resolve it under, the console script's module."""
    try:
        member, command = split_member(cite, members, ":")
    except ValueError:
        return []  # malformed: check reports it
    paths = [f"{member}/pyproject.toml"]
    words = command.split()
    if root is not None and words:
        module = script_module(root / member, words[0])
        if isinstance(module, Path):
            paths.append(f"{member}/{module.relative_to(root / member).as_posix()}")
    return paths


def run_affected(cfg: dict, changed: list[str], root: Path | None = None) -> list[str]:
    """Pages with a path or symbol citation equal to, or a directory above, a
    changed path, or a command citation read from a changed file."""
    pages, _ = declarations(cfg)

    def touches(cite: str) -> bool:
        p = cited_path(cite)
        return any(c == p or c.startswith(p + "/") for c in changed)

    def reads_changed(cite: str) -> bool:
        return any(p in changed for p in command_paths(cite, cfg["members"], root))

    return [
        page
        for page, sources in sorted(pages.items())
        if any(touches(cite) for kind in ("path", "symbol") for cite in sources.get(kind, []))
        or any(reads_changed(cite) for cite in sources.get("command", []))
    ]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("--config", type=Path, required=True)
    c.add_argument("--root", type=Path, required=True)
    c.add_argument("--list-uncited", action="store_true",
                   help="also print each page that cites nothing, as UNCITED <page> on stderr")
    a = sub.add_parser("affected")
    a.add_argument("--config", type=Path, required=True)
    a.add_argument("--changed", nargs="+", action="extend", required=True)
    a.add_argument("--root", type=Path,
                   help="the member checkouts, to match a command citation's console-script module "
                        "(without it, only the member's pyproject.toml)")
    args = ap.parse_args(argv)
    try:
        cfg = load_config(args.config)
        if args.cmd == "affected":
            for page in run_affected(cfg, args.changed, args.root.resolve() if args.root else None):
                print(page)
            return 0
        stale, count, uncited = run_check(cfg, args.root.resolve())
    except ConfigError as e:
        print(f"docs-drift: cannot run: {e}", file=sys.stderr)
        return 1
    for page, kind, cite, why in stale:
        print(f"STALE {page}: {kind} {cite}: {why}")
    if args.list_uncited:
        for page in uncited:
            print(f"UNCITED {page}", file=sys.stderr)
    print(f"docs-drift: {count} citations, {len(stale)} stale; {len(uncited)} pages cite nothing", file=sys.stderr)
    return 2 if stale else 0


if __name__ == "__main__":
    sys.exit(main())

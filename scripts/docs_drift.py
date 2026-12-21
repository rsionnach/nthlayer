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
from pathlib import Path

import yaml

KINDS = ("path", "symbol", "env", "field")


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


def run_affected(cfg: dict, changed: list[str]) -> list[str]:
    """Pages with a path or symbol citation equal to, or a directory above, a changed path."""
    pages, _ = declarations(cfg)

    def touches(cite: str) -> bool:
        p = cited_path(cite)
        return any(c == p or c.startswith(p + "/") for c in changed)

    return [
        page
        for page, sources in sorted(pages.items())
        if any(touches(cite) for kind in ("path", "symbol") for cite in sources.get(kind, []))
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
    a.add_argument("--changed", nargs="+", required=True)
    args = ap.parse_args(argv)
    try:
        cfg = load_config(args.config)
        if args.cmd == "affected":
            for page in run_affected(cfg, args.changed):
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

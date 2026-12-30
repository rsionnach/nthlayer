"""scripts/docs_drift.py: pages cite their sources; stale citations are flagged.

Decision: docs/superpowers/decisions/docs-drift-check.md (opensrm-wwfc.5).

Two kinds of fixture:

- A synthetic workspace under tmp_path for path, symbol and env citations:
  member checkouts holding small Python files, and a docs repo with a config,
  front-matter pages and a manifest. The citation forms are the ones the
  decision doc defines.
- The real OpenSRM v2 schema for field citations, read from the ecosystem
  root NTHLAYER_ECOSYSTEM_ROOT names. Unset, or no schema there, FAILS rather
  than skips. The field paths are taken from OPENSRM-CORE-v2 (spec.slo,
  spec.judgment_slo, spec.judgment_threshold, spec.owner.group,
  spec.dependencies[].service), and the v1 names it replaced (spec.slos,
  spec.owner.team) are the negatives.

Run (docs-drift.yml does this with every member checked out side by side):

    NTHLAYER_ECOSYSTEM_ROOT=<root> uv run --no-project --python 3.11 \\
      --with pytest --with pyyaml pytest -q test/test_docs_drift.py
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

import docs_drift  # noqa: E402

MEMBERS = ["docs", "lib"]


def _ecosystem_root() -> Path:
    raw = os.environ.get("NTHLAYER_ECOSYSTEM_ROOT")
    assert raw, "NTHLAYER_ECOSYSTEM_ROOT must name the directory holding the opensrm checkout"
    schema = Path(raw) / "opensrm" / "spec" / "v2" / "schema.json"
    assert schema.is_file(), f"no v2 schema at {schema}"
    return Path(raw)


@pytest.fixture(scope="module")
def v2_schema() -> dict:
    return json.loads((_ecosystem_root() / "opensrm" / "spec" / "v2" / "schema.json").read_text())


LIB_SOURCE = '''\
import os

TIMEOUT = 5
LIMIT: int = 3


def load():
    def inner():
        pass
    return os.environ.get("LIB_URL")


async def fetch():
    return os.environ[f"LIB_LEVEL_{1}"]


class Store:
    def save(self):
        pass

    async def close(self):
        pass
'''


def workspace(tmp_path: Path, pages: dict[str, str], manifest: str | None = None, config_extra: str = "") -> Path:
    """A root holding member 'lib' (code) and member 'docs' (the docs repo)."""
    lib = tmp_path / "lib" / "src" / "lib"
    lib.mkdir(parents=True)
    (lib / "core.py").write_text(LIB_SOURCE)
    (lib / "broken.py").write_text("def nope(:\n")
    docs = tmp_path / "docs"
    (docs / "site").mkdir(parents=True)
    for name, text in pages.items():
        (docs / "site" / name).write_text(text)
    cfg = "roots:\n  - \"site/**/*.md\"\nmembers: [docs, lib]\n"
    if manifest is not None:
        (docs / "sources.yaml").write_text(manifest)
        (docs / "diagram.json").write_text("{}")
        cfg += "manifest: sources.yaml\n"
    (docs / "docs-drift.yaml").write_text(cfg + config_extra)
    return tmp_path


def page(**sources) -> str:
    lines = ["---", "title: t", "sources:"]
    for kind, items in sources.items():
        lines.append(f"  {kind}:")
        lines += [f"    - {json.dumps(i)}" for i in items]  # quoted: a JSON string is a YAML scalar
    return "\n".join(lines) + "\n---\n\n# Page\n"


def check(root: Path) -> tuple[list[tuple[str, str, str, str]], int, list[str]]:
    """run_check's structured result: (stale, citations checked, uncited pages)."""
    return docs_drift.run_check(docs_drift.load_config(root / "docs" / "docs-drift.yaml"), root.resolve())


def run(root: Path, capsys) -> tuple[int, list[tuple[str, str, str]]]:
    """The CLI's exit code, and (page, kind, citation) of each stale citation.

    The code comes from main(); the citations come from calling run_check
    again on the same tree, so assertions read its tuples, never the printed
    lines (one test below pins the CLI's line format). Exit 1 (cannot run)
    has no citations to report, and run_check is not called again.
    """
    code = docs_drift.main(["check", "--config", str(root / "docs" / "docs-drift.yaml"), "--root", str(root)])
    capsys.readouterr()
    if code == 1:
        return code, []
    return code, [(page, kind, cite) for page, kind, cite, _ in check(root)[0]]


# --- path -------------------------------------------------------------------


def test_citations_that_hold_exit_zero(tmp_path, capsys):
    root = workspace(tmp_path, {"a.md": page(
        path=["lib/src/lib/core.py", "lib/src/lib"],
        symbol=["lib/src/lib/core.py::load", "lib/src/lib/core.py::fetch", "lib/src/lib/core.py::Store",
                "lib/src/lib/core.py::Store.save", "lib/src/lib/core.py::Store.close",
                "lib/src/lib/core.py::TIMEOUT", "lib/src/lib/core.py::LIMIT"],
        env=["lib:LIB_URL", "lib:LIB_LEVEL_*"],
    )})
    assert run(root, capsys) == (0, [])


def test_a_missing_path_is_stale(tmp_path, capsys):
    root = workspace(tmp_path, {"a.md": page(path=["lib/src/lib/core.py", "lib/src/lib/gone.py"])})
    assert run(root, capsys) == (2, [("site/a.md", "path", "lib/src/lib/gone.py")])


# --- symbol -----------------------------------------------------------------


@pytest.mark.parametrize("symbol", [
    "lib/src/lib/core.py::unload",         # no such function
    "lib/src/lib/core.py::Store.delete",   # no such method
    "lib/src/lib/core.py::load.inner",     # a function is not a namespace (load defines inner)
    "lib/src/lib/core.py::save",           # a method is not module level
    "lib/src/lib/gone.py::load",           # no such file
    "lib/src/lib/broken.py::nope",         # file does not parse
])
def test_a_symbol_that_is_not_defined_is_stale(tmp_path, capsys, symbol):
    root = workspace(tmp_path, {"a.md": page(symbol=[symbol])})
    assert run(root, capsys) == (2, [("site/a.md", "symbol", symbol)])


def test_a_symbol_name_only_used_not_defined_is_stale(tmp_path, capsys):
    # "os" is imported and "environ" is read in core.py; neither is defined there.
    root = workspace(tmp_path, {"a.md": page(symbol=["lib/src/lib/core.py::os", "lib/src/lib/core.py::environ"])})
    assert run(root, capsys) == (2, [("site/a.md", "symbol", "lib/src/lib/core.py::os"),
                                     ("site/a.md", "symbol", "lib/src/lib/core.py::environ")])


# --- env --------------------------------------------------------------------


@pytest.mark.parametrize("env", [
    "lib:LIB_TOKEN",       # never read
    "lib:LIB",             # a prefix of a literal is not the literal
    "lib:OTHER_*",         # no literal starts with OTHER_
    "lib:TIMEOUT",         # a name in code, not a string literal
])
def test_an_env_var_no_literal_names_is_stale(tmp_path, capsys, env):
    root = workspace(tmp_path, {"a.md": page(env=[env])})
    assert run(root, capsys) == (2, [("site/a.md", "env", env)])


def test_an_env_citation_reads_only_the_configured_source_dir(tmp_path, capsys):
    root = workspace(tmp_path, {"a.md": page(env=["lib:LIB_URL"])}, config_extra="env_src: lib_src\n")
    assert run(root, capsys) == (1, [])


# --- field ------------------------------------------------------------------


@pytest.mark.parametrize("field", [
    "apiVersion",
    "metadata.name",
    "spec.slo",
    "spec.slo[]",
    "spec.owner.group",
    "spec.service.type",
    "spec.dependencies[].service",
    "spec.dependencies[].fallback.type",
    "spec.judgment_threshold[].bounds",
    "spec.judgment_slo[].measurement.window",   # declared only in an if/then branch
    "spec.judgment_slo[].outcome_signal.source",
])
def test_a_v2_field_resolves(v2_schema, field):
    assert docs_drift.schema_has(v2_schema, field, "ServiceManifest")


@pytest.mark.parametrize("field", [
    "spec.slos",                  # the v1 name
    "spec.owner.team",            # the v1 owner shape
    "spec.service.bogus",
    "spec.judgment_slo[].bogus",
    "spec.slo.bogus[]",
    "spec.owner[].group",         # owner is an object, not an array
    "spec.owner[]",               # the same, as the last segment
])
def test_a_field_absent_from_v2_does_not_resolve(v2_schema, field):
    assert not docs_drift.schema_has(v2_schema, field, "ServiceManifest")


def test_a_field_a_branch_forbids_does_not_resolve():
    # The shape of the v2 ServiceManifest's allOf[0]: a then-branch that sets
    # judgment_slo to the false schema (forbidden) for a non-ai-gate service.
    # A key only ever named as false is forbidden, not declared.
    schema = {"definitions": {"M": {"properties": {"spec": {"properties": {"slo": {}}}}, "allOf": [
        {"if": {}, "then": {"properties": {"spec": {"properties": {"judgment_slo": False}}}}}]}}}
    assert docs_drift.schema_has(schema, "spec.slo", "M")
    assert not docs_drift.schema_has(schema, "spec.judgment_slo", "M")


def test_a_schema_keyed_by_defs_resolves():
    # JSON Schema 2019-09 and later name definitions "$defs"; draft-07 (the v2
    # schema) names them "definitions". Both are read.
    schema = {"$defs": {"M": {"properties": {"spec": {"properties": {"slo": {}}}}}}}
    assert docs_drift.schema_has(schema, "spec.slo", "M")
    assert not docs_drift.schema_has(schema, "spec.slos", "M")


def test_field_citations_in_a_page_are_checked_against_the_schema(tmp_path, capsys):
    root = workspace(tmp_path, {"a.md": page(field=["spec.slo", "spec.slos"])},
                     config_extra="schema: lib/schema.json\nschema_root: ServiceManifest\n")
    schema_path = _ecosystem_root() / "opensrm" / "spec" / "v2" / "schema.json"
    (tmp_path / "lib" / "schema.json").write_text(schema_path.read_text())
    assert run(root, capsys) == (2, [("site/a.md", "field", "spec.slos")])


def test_schema_root_defaults_to_service_manifest(tmp_path, capsys):
    # docs-drift.yaml may leave schema_root out: the decision doc's `field` row
    # resolves a dotted path "from ServiceManifest", the v2 schema's root.
    root = workspace(tmp_path, {"a.md": page(field=["spec.slo", "spec.slos"])},
                     config_extra="schema: lib/schema.json\n")
    schema_path = _ecosystem_root() / "opensrm" / "spec" / "v2" / "schema.json"
    (tmp_path / "lib" / "schema.json").write_text(schema_path.read_text())
    assert run(root, capsys) == (2, [("site/a.md", "field", "spec.slos")])


def test_a_field_citation_without_a_schema_cannot_run(tmp_path, capsys):
    root = workspace(tmp_path, {"a.md": page(field=["spec.slo"])})
    assert run(root, capsys) == (1, [])


# --- command ----------------------------------------------------------------
# A console script is a PEP 621 [project.scripts] entry, "module:function";
# its CLI is argparse: add_parser("<sub>") names a subcommand, add_argument's
# leading-dash strings are its option strings, and every parser gets -h/--help.

CLI_SOURCE = '''\
import argparse


def main():
    parser = argparse.ArgumentParser(prog="libcli")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="cmd")
    serve = sub.add_parser("serve", help="run")
    serve.add_argument("--port", type=int)
    build = sub.add_parser("build")
    build.add_argument("target")
    build.add_argument("-o", "--out")
    config = sub.add_parser("config")
    config_sub = config.add_subparsers(dest="action")
    show = config_sub.add_parser("show")
    show.add_argument("--all")
    output = build.add_argument_group("output")
    exclusive = output.add_mutually_exclusive_group()
    exclusive.add_argument("--json")
    # a lambda is its own scope: argparse runs this only if it is called
    later = lambda: build.add_argument("--hidden")  # noqa: E731

    def reset():
        # a function nested in main is its own scope: this parser is not main's
        parser = None
        return parser

    return parser


def entry():
    # main builds the CLI; this rebinding of parser, in another function, is not read
    parser = main()
    parser.parse_args()
'''


def cli_member(root: Path, scripts: str | None = None) -> None:
    """Give member 'lib' a pyproject and the argparse CLI above."""
    if scripts is None:
        scripts = 'libcli = "lib.cli:main"\nlibpkg = "lib.pkg:main"\nlibgone = "lib.gone:main"\nlibbad = 1\n'
    (root / "lib" / "pyproject.toml").write_text(f'[project]\nname = "lib"\n\n[project.scripts]\n{scripts}')
    (root / "lib" / "src" / "lib" / "cli.py").write_text(CLI_SOURCE)
    (root / "lib" / "src" / "lib" / "pkg").mkdir()
    (root / "lib" / "src" / "lib" / "pkg" / "__init__.py").write_text(CLI_SOURCE)


@pytest.mark.parametrize("command", [
    "lib:libcli serve --port",
    "lib:libcli build --out -o",
    "lib:libcli build --json",           # declared on a group nested in a group of build
    "lib:libcli --verbose",
    "lib:libcli config",
    "lib:libcli build --help",           # argparse adds -h/--help
    "lib:libcli serve -h",
    "lib:libcli",
    "lib:libpkg serve --port",           # the module is a package's __init__.py
])
def test_a_command_its_cli_declares_holds(tmp_path, capsys, command):
    root = workspace(tmp_path, {"a.md": page(command=[command])})
    cli_member(root)
    assert run(root, capsys) == (0, [])


@pytest.mark.parametrize("command,why", [
    ("lib:libcli serve --out", "libcli serve declares no --out"),       # another subcommand's flag
    ("lib:libcli --port", "libcli declares no --port"),                 # a subcommand's flag, at the root
    # argparse reads a root option only before the subcommand
    ("lib:libcli serve --verbose", "libcli serve declares no --verbose"),
    ("lib:libcli show", "libcli has no subcommand 'show'"),             # nested under config
    ("lib:libcli build --hidden", "libcli build declares no --hidden"),  # only inside a lambda
    ("lib:libbad", "no console script 'libbad' in [project.scripts]"),  # not a "module:function" string
    ("lib: ", "malformed citation: must be <member>:<script> [subcommand] [--flag ...]"),
    ("lib:libcli serve --json", "libcli serve declares no --json"),     # build's group, not serve's
    ("lib:libcli deploy", "libcli has no subcommand 'deploy'"),
    ("lib:nothere", "no console script 'nothere' in [project.scripts]"),
    ("lib:libgone", "script 'libgone' points at 'lib.gone:main', which has no file under src/"),
    ("lib:libcli serve 8080", "malformed citation: one subcommand at most"),
    ("lib:libcli serve --port 8080", "malformed citation: cite flags, not their values or arguments"),
    ("lib:libcli serve --port=8080", "malformed citation: cite flags, not their values or arguments"),
    ("lib:--verbose", "malformed citation: must be <member>:<script> [subcommand] [--flag ...]"),
])
def test_a_command_its_cli_does_not_declare_is_stale(tmp_path, capsys, command, why):
    root = workspace(tmp_path, {"a.md": page(command=[command])})
    cli_member(root)
    assert run(root, capsys) == (2, [("site/a.md", "command", command)])
    [(_, _, _, reason)], _, _ = check(root)
    assert reason == why


@pytest.mark.parametrize("source,why", [
    # p is rebound for each subcommand, so its options cannot be told apart
    (
    "import argparse\nparser = argparse.ArgumentParser()\nsub = parser.add_subparsers()\n"
    "p = sub.add_parser(\"plan\")\np.add_argument(\"--format\")\n"
    "p = sub.add_parser(\"apply\")\np.add_argument(\"--output-dir\")\n",
    "rebind.py binds p to more than one parser in <module>; cite the handler's symbol"),
    # an annotated assignment rebinds p as well
    (
    "import argparse\nparser = argparse.ArgumentParser()\nsub = parser.add_subparsers()\n"
    "p = sub.add_parser(\"plan\")\np.add_argument(\"--format\")\n"
    "p: argparse.ArgumentParser = sub.add_parser(\"apply\")\n",
    "rebind.py binds p to more than one parser in <module>; cite the handler's symbol"),
    # two root parsers, in two functions
    (
    "import argparse\ndef main():\n    parser = argparse.ArgumentParser()\n"
    "    parser.add_argument(\"--format\")\n"
    "def other():\n    parser = argparse.ArgumentParser()\n    parser.add_argument(\"--unrelated\")\n",
    "rebind.py builds an ArgumentParser in main, other, not in exactly one function; cite the handler's symbol"),
    # g is rebound to a group of each subcommand, so its options cannot be told apart
    (
    "import argparse\nparser = argparse.ArgumentParser()\nsub = parser.add_subparsers()\n"
    "plan = sub.add_parser(\"plan\")\napply = sub.add_parser(\"apply\")\n"
    "g = plan.add_argument_group(\"x\")\ng.add_argument(\"--format\")\n"
    "g = apply.add_argument_group(\"y\")\n",
    "rebind.py binds g to more than one parser in <module>; cite the handler's symbol"),
    # a second ArgumentParser in the same function (a parents=[...] helper)
    (
    "import argparse\ndef main():\n    common = argparse.ArgumentParser(add_help=False)\n"
    "    common.add_argument(\"--unrelated\")\n"
    "    parser = argparse.ArgumentParser(parents=[common])\n    parser.add_argument(\"--format\")\n",
    "rebind.py binds more than one ArgumentParser (common, parser) in main; cite the handler's symbol"),
    # a walrus rebinds p as well
    (
    "import argparse\nparser = argparse.ArgumentParser()\nsub = parser.add_subparsers()\n"
    "p = sub.add_parser(\"plan\")\np.add_argument(\"--format\")\n"
    "if (p := sub.add_parser(\"apply\")):\n    p.add_argument(\"--output-dir\")\n",
    "rebind.py binds p to more than one parser in <module>; cite the handler's symbol"),
    # so does a for target
    (
    "import argparse\nparser = argparse.ArgumentParser()\nsub = parser.add_subparsers()\n"
    "p = sub.add_parser(\"plan\")\np.add_argument(\"--format\")\n"
    "for p in [sub.add_parser(\"apply\")]:\n    p.add_argument(\"--output-dir\")\n",
    "rebind.py binds p to more than one parser in <module>; cite the handler's symbol"),
    # and the bindings that are not Name nodes: except-as, import-as, a match capture
    (
    "import argparse\nparser = argparse.ArgumentParser()\nsub = parser.add_subparsers()\n"
    "p = sub.add_parser(\"plan\")\np.add_argument(\"--format\")\n"
    "try:\n    pass\nexcept Exception as p:\n    pass\n",
    "rebind.py binds p to more than one parser in <module>; cite the handler's symbol"),
    (
    "import argparse\nparser = argparse.ArgumentParser()\nsub = parser.add_subparsers()\n"
    "p = sub.add_parser(\"plan\")\np.add_argument(\"--format\")\n"
    "import os as p\n",
    "rebind.py binds p to more than one parser in <module>; cite the handler's symbol"),
    (
    "import argparse\nparser = argparse.ArgumentParser()\nsub = parser.add_subparsers()\n"
    "p = sub.add_parser(\"plan\")\np.add_argument(\"--format\")\n"
    "match 1:\n    case p:\n        pass\n",
    "rebind.py binds p to more than one parser in <module>; cite the handler's symbol"),
    # import p.x binds p; *p and **p capture in a match; with ... as and += rebind
    (
    "import argparse\nparser = argparse.ArgumentParser()\nsub = parser.add_subparsers()\n"
    "p = sub.add_parser(\"plan\")\np.add_argument(\"--format\")\n"
    "import p.x\n",
    "rebind.py binds p to more than one parser in <module>; cite the handler's symbol"),
    (
    "import argparse\nparser = argparse.ArgumentParser()\nsub = parser.add_subparsers()\n"
    "p = sub.add_parser(\"plan\")\np.add_argument(\"--format\")\n"
    "match []:\n    case [*p]:\n        pass\n",
    "rebind.py binds p to more than one parser in <module>; cite the handler's symbol"),
    (
    "import argparse\nparser = argparse.ArgumentParser()\nsub = parser.add_subparsers()\n"
    "p = sub.add_parser(\"plan\")\np.add_argument(\"--format\")\n"
    "match {}:\n    case {**p}:\n        pass\n",
    "rebind.py binds p to more than one parser in <module>; cite the handler's symbol"),
    (
    "import argparse\nparser = argparse.ArgumentParser()\nsub = parser.add_subparsers()\n"
    "p = sub.add_parser(\"plan\")\np.add_argument(\"--format\")\n"
    "with sub.add_parser(\"apply\") as p:\n    p.add_argument(\"--output-dir\")\n",
    "rebind.py binds p to more than one parser in <module>; cite the handler's symbol"),
    (
    "import argparse\nparser = argparse.ArgumentParser()\nsub = parser.add_subparsers()\n"
    "p = sub.add_parser(\"plan\")\np.add_argument(\"--format\")\n"
    "p += 1\n",
    "rebind.py binds p to more than one parser in <module>; cite the handler's symbol"),
])
def test_a_command_whose_parsers_cannot_be_told_apart_is_stale(tmp_path, capsys, source, why):
    root = workspace(tmp_path, {"a.md": page(command=["lib:librebind --format"])})
    cli_member(root, scripts='librebind = "lib.rebind:main"\n')
    (root / "lib" / "src" / "lib" / "rebind.py").write_text(source)
    assert run(root, capsys) == (2, [("site/a.md", "command", "lib:librebind --format")])
    [(_, _, _, reason)], _, _ = check(root)
    assert reason == why


def test_a_comprehension_target_does_not_rebind_a_parser_name(tmp_path, capsys):
    # A comprehension has its own scope (Python reference, "Displays for lists,
    # sets and dictionaries"); its target does not rebind plan in main.
    root = workspace(tmp_path, {"a.md": page(command=["lib:libcomp plan --format"])})
    cli_member(root, scripts='libcomp = "lib.comp:main"\n')
    (root / "lib" / "src" / "lib" / "comp.py").write_text(
        "import argparse\ndef main():\n    p = argparse.ArgumentParser()\n    s = p.add_subparsers()\n"
        "    plan = s.add_parser(\"plan\")\n    plan.add_argument(\"--format\")\n"
        "    names = [plan for plan in (\"a\", \"b\")]\n    return names\n")
    assert run(root, capsys) == (0, [])


def test_a_command_whose_cli_is_built_in_an_async_function_holds(tmp_path, capsys):
    root = workspace(tmp_path, {"a.md": page(command=["lib:libasync --x"])})
    cli_member(root, scripts='libasync = "lib.aio:main"\n')
    (root / "lib" / "src" / "lib" / "aio.py").write_text(
        "import argparse\n\n\nasync def main():\n    parser = argparse.ArgumentParser()\n"
        "    parser.add_argument(\"--x\")\n"
    )
    assert run(root, capsys) == (0, [])


def test_a_command_whose_module_builds_no_parser_is_stale(tmp_path, capsys):
    root = workspace(tmp_path, {"a.md": page(command=["lib:libnone"])})
    cli_member(root, scripts='libnone = "lib.none:main"\n')
    (root / "lib" / "src" / "lib" / "none.py").write_text("def main():\n    return 0\n")
    assert run(root, capsys) == (2, [("site/a.md", "command", "lib:libnone")])
    [(_, _, _, reason)], _, _ = check(root)
    assert reason == "none.py builds no ArgumentParser; cite the handler's symbol"


@pytest.mark.parametrize("source,command", [
    ("p = argparse.ArgumentParser(add_help=False)\n", "lib:libnohelp --help"),
    ("p = argparse.ArgumentParser(add_help=False)\n", "lib:libnohelp -h"),
    ("p = argparse.ArgumentParser(**OPTS)\n", "lib:libnohelp --help"),          # may carry add_help
    ("p = argparse.ArgumentParser(add_help=HELP)\n", "lib:libnohelp --help"),    # computed
    ("p = argparse.ArgumentParser(prefix_chars=\"+\")\n", "lib:libnohelp --help"),  # help is +h/++help
    ("p = argparse.ArgumentParser(\"x\", None, None, None, [], argparse.HelpFormatter, \"-\", None, None,"
     " \"error\", False)\n", "lib:libnohelp --help"),                                 # add_help positionally
    ("p = argparse.ArgumentParser()\ns = p.add_subparsers()\nplan = s.add_parser(\"plan\", add_help=False)\n",
     "lib:libnohelp plan --help"),
])
def test_help_a_parser_turns_off_is_stale(tmp_path, capsys, source, command):
    # argparse docs: add_help=False leaves -h/--help off the parser.
    root = workspace(tmp_path, {"a.md": page(command=[command])})
    cli_member(root, scripts='libnohelp = "lib.nohelp:main"\n')
    (root / "lib" / "src" / "lib" / "nohelp.py").write_text("import argparse\n" + source)
    assert run(root, capsys) == (2, [("site/a.md", "command", command)])


def test_help_a_parser_keeps_explicitly_holds(tmp_path, capsys):
    root = workspace(tmp_path, {"a.md": page(command=["lib:libhelp -h"])})
    cli_member(root, scripts='libhelp = "lib.helpful:main"\n')
    (root / "lib" / "src" / "lib" / "helpful.py").write_text(
        "import argparse\np = argparse.ArgumentParser(\"x\", add_help=True, prefix_chars=\"-+\")\n")
    assert run(root, capsys) == (0, [])


@pytest.mark.parametrize("pyproject,why", [
    ("project = 1\n", "[project] in pyproject.toml is not a table"),
    ("[project]\nname = \"lib\"\nscripts = \"x\"\n", "[project.scripts] in pyproject.toml is not a table"),
    ("[project.scripts]\nlibcli = \".lib.cli:main\"\n",
     "script 'libcli' points at '.lib.cli:main', which is not <module>:<function>"),
])
def test_a_command_in_a_member_whose_pyproject_is_misshapen_is_stale(tmp_path, capsys, pyproject, why):
    root = workspace(tmp_path, {"a.md": page(command=["lib:libcli"])})
    cli_member(root)
    (root / "lib" / "pyproject.toml").write_text(pyproject)
    assert run(root, capsys) == (2, [("site/a.md", "command", "lib:libcli")])
    [(_, _, _, reason)], _, _ = check(root)
    assert reason == why


def test_a_command_in_a_member_whose_pyproject_is_not_utf8_is_stale(tmp_path, capsys):
    root = workspace(tmp_path, {"a.md": page(command=["lib:libcli"])})
    cli_member(root)
    (root / "lib" / "pyproject.toml").write_bytes(b"[project]\nname = \"\xff\"\n")
    assert run(root, capsys) == (2, [("site/a.md", "command", "lib:libcli")])
    [(_, _, _, reason)], _, _ = check(root)
    assert reason.startswith("pyproject.toml does not parse: ")


def test_a_command_in_a_member_without_a_pyproject_is_stale(tmp_path, capsys):
    root = workspace(tmp_path, {"a.md": page(command=["lib:libcli"])})
    assert run(root, capsys) == (2, [("site/a.md", "command", "lib:libcli")])
    [(_, _, _, reason)], _, _ = check(root)
    assert reason == "no pyproject.toml"


def test_a_command_in_a_member_whose_pyproject_does_not_parse_is_stale(tmp_path, capsys):
    root = workspace(tmp_path, {"a.md": page(command=["lib:libcli"])})
    cli_member(root)
    (root / "lib" / "pyproject.toml").write_text("[project\n")
    assert run(root, capsys) == (2, [("site/a.md", "command", "lib:libcli")])
    [(_, _, _, reason)], _, _ = check(root)
    assert reason.startswith("pyproject.toml does not parse: ")


def test_a_command_whose_cli_does_not_parse_is_stale(tmp_path, capsys):
    root = workspace(tmp_path, {"a.md": page(command=["lib:libbroken"])})
    cli_member(root, scripts='libbroken = "lib.broken:main"\n')
    assert run(root, capsys) == (2, [("site/a.md", "command", "lib:libbroken")])
    [(_, _, _, reason)], _, _ = check(root)
    assert reason.startswith("broken.py does not parse: ")


# --- manifest and pages -----------------------------------------------------


def test_manifest_citations_are_checked_and_uncited_pages_counted(tmp_path):
    manifest = "diagram.json:\n  sources:\n    path:\n      - lib/src/lib/gone.py\n"
    root = workspace(tmp_path, {"a.md": "# no front matter\n", "b.md": "---\ntitle: x\n---\n# no sources\n"},
                     manifest=manifest)
    stale, count, uncited = check(root)
    assert [(p, k, c) for p, k, c, _ in stale] == [("diagram.json", "path", "lib/src/lib/gone.py")]
    assert (count, uncited) == (1, ["site/a.md", "site/b.md"])


def test_the_cli_prints_one_line_per_stale_citation_and_a_summary(tmp_path, capsys):
    # The one test of the printed format; every other test reads run_check's tuples.
    manifest = "diagram.json:\n  sources:\n    path:\n      - lib/src/lib/gone.py\n"
    root = workspace(tmp_path, {"a.md": "# no front matter\n"}, manifest=manifest)
    argv = ["check", "--config", str(root / "docs" / "docs-drift.yaml"), "--root", str(root)]
    code = docs_drift.main(argv)
    out, err = capsys.readouterr()
    assert code == 2
    assert out.splitlines() == ["STALE diagram.json: path lib/src/lib/gone.py: no such file or directory"]
    assert err.splitlines() == ["docs-drift: 1 citations, 1 stale; 1 pages cite nothing"]
    assert docs_drift.main([*argv, "--list-uncited"]) == 2
    assert capsys.readouterr().err.splitlines() == ["UNCITED site/a.md",
                                                    "docs-drift: 1 citations, 1 stale; 1 pages cite nothing"]


@pytest.mark.parametrize("pages,manifest", [
    ({"a.md": page(path=["lib/src/lib/core.py"])}, "site/a.md:\n  sources:\n    path: [lib/src/lib/core.py]\n"),
    ({"a.md": "x"}, "missing.json:\n  sources:\n    path: [lib/src/lib/core.py]\n"),
    ({"a.md": "x"}, "diagram.json:\n  path: [lib/src/lib/core.py]\n"),
    ({"a.md": "x"}, "- diagram.json\n"),
    ({"a.md": page(nonsense=["x"])}, None),
    ({"a.md": "---\nsources: [lib/src/lib/core.py]\n---\n"}, None),
    ({"a.md": "---\nsources:\n  path: lib/src/lib/core.py\n---\n"}, None),
    ({"a.md": "---\nsources:\n  path: [\"\"]\n---\n"}, None),
    ({"a.md": "---\nsources:\n  path: [x]\n"}, None),
    ({"a.md": "---\n- a\n---\n"}, None),
])
def test_a_malformed_declaration_cannot_run(tmp_path, capsys, pages, manifest):
    root = workspace(tmp_path, pages, manifest=manifest)
    assert run(root, capsys) == (1, [])


@pytest.mark.parametrize("text", [
    "\ufeff---\nsources:\n  path: [lib/src/lib/gone.py]\n---\n# Page\n",    # BOM
    "--- \nsources:\n  path: [lib/src/lib/gone.py]\n---\t\n# Page\n",        # trailing blanks on the fences
    "---\r\nsources:\r\n  path: [lib/src/lib/gone.py]\r\n---\r\n# Page\r\n",  # CRLF
    "---\nsources:\n  path: [lib/src/lib/gone.py]\n---",                      # ends at the fence
])
def test_front_matter_mkdocs_accepts_is_read_not_dropped(tmp_path, capsys, text):
    # MkDocs reads pages as utf-8-sig and fences as ^-{3}[ \t]*$; a page it
    # treats as having front matter must not be counted as citing nothing.
    root = workspace(tmp_path, {"a.md": text})
    assert run(root, capsys) == (2, [("site/a.md", "path", "lib/src/lib/gone.py")])


def test_an_unknown_schema_root_cannot_run(tmp_path, capsys):
    root = workspace(tmp_path, {"a.md": page(field=["spec.slo"])},
                     config_extra="schema: lib/schema.json\nschema_root: NoSuchDefinition\n")
    schema_path = _ecosystem_root() / "opensrm" / "spec" / "v2" / "schema.json"
    (tmp_path / "lib" / "schema.json").write_text(schema_path.read_text())
    assert run(root, capsys) == (1, [])


@pytest.mark.parametrize("cite", ["other/src/x.py", "lib", "src/lib/core.py"])
def test_a_citation_naming_no_member_is_stale(tmp_path, capsys, cite):
    root = workspace(tmp_path, {"a.md": page(path=[cite])})
    assert run(root, capsys) == (2, [("site/a.md", "path", cite)])
    [(_, _, _, why)], _, _ = check(root)
    assert why == "malformed citation: must start with a member (docs, lib) then '/'"


@pytest.mark.parametrize("old,new", [
    ("roots:\n  - \"site/**/*.md\"\n", "roots: []\n"),
    ("roots:\n  - \"site/**/*.md\"\n", ""),
    ("members: [docs, lib]\n", "members: []\n"),
    ("members: [docs, lib]\n", ""),
])
def test_a_config_with_no_roots_or_members_cannot_run(tmp_path, capsys, old, new):
    # An empty roots list would check nothing and pass: it must not.
    root = workspace(tmp_path, {"a.md": page(path=["lib/src/lib/gone.py"])})
    cfg = root / "docs" / "docs-drift.yaml"
    text = cfg.read_text()
    assert old in text
    cfg.write_text(text.replace(old, new))
    assert run(root, capsys) == (1, [])


def test_a_page_two_roots_match_is_counted_once(tmp_path):
    root = workspace(tmp_path, {"a.md": "# uncited\n", "b.md": page(path=["lib/src/lib/core.py"])},
                     config_extra="")
    cfg = root / "docs" / "docs-drift.yaml"
    cfg.write_text(cfg.read_text().replace('  - "site/**/*.md"\n', '  - "site/**/*.md"\n  - "site/a.md"\n'))
    assert check(root) == ([], 1, ["site/a.md"])


def test_a_page_the_manifest_cites_is_not_counted_uncited(tmp_path):
    # A README-like page under the roots with no front matter, cited in the manifest.
    manifest = "site/a.md:\n  sources:\n    path: [lib/src/lib/core.py]\n"
    root = workspace(tmp_path, {"a.md": "# no front matter\n", "b.md": "# uncited\n"}, manifest=manifest)
    assert check(root) == ([], 1, ["site/b.md"])


def test_a_member_not_checked_out_cannot_run(tmp_path, capsys):
    root = workspace(tmp_path, {"a.md": page(path=["lib/src/lib/core.py"])})
    cfg = root / "docs" / "docs-drift.yaml"
    cfg.write_text(cfg.read_text().replace("members: [docs, lib]", "members: [docs, lib, absent]"))
    assert run(root, capsys) == (1, [])


def test_a_root_glob_matching_nothing_cannot_run(tmp_path, capsys):
    root = workspace(tmp_path, {"a.md": page(path=["lib/src/lib/core.py"])})
    cfg = root / "docs" / "docs-drift.yaml"
    cfg.write_text(cfg.read_text().replace("site/**/*.md", "nowhere/*.md"))
    assert run(root, capsys) == (1, [])


# --- affected ---------------------------------------------------------------


def test_affected_lists_pages_citing_a_changed_path(tmp_path, capsys):
    root = workspace(tmp_path, {
        "a.md": page(path=["lib/src/lib/core.py"]),
        "b.md": page(symbol=["lib/src/lib/core.py::Store"]),
        "c.md": page(path=["lib/src/lib"]),
        "d.md": page(path=["lib/src/lib/other.py"], env=["lib:LIB_URL"]),
        "e.md": page(path=["lib/src/lib/other.py", "lib/src/lib/core.py"]),   # one of two citations hits
        "f.md": page(path=["lib/src/lib/"]),                                  # a directory, trailing slash
    })
    code = docs_drift.main(["affected", "--config", str(root / "docs" / "docs-drift.yaml"),
                            "--changed", "lib/src/lib/core.py"])
    assert code == 0
    assert capsys.readouterr().out.splitlines() == ["site/a.md", "site/b.md", "site/c.md", "site/e.md", "site/f.md"]


def test_affected_keeps_every_path_of_a_repeated_changed(tmp_path, capsys):
    # argparse alone would keep only the last --changed (opensrm-1du41).
    root = workspace(tmp_path, {
        "a.md": page(path=["lib/src/lib/core.py"]),
        "b.md": page(path=["lib/src/lib/other.py"]),
        "c.md": page(symbol=["lib/src/lib/core.py::Store"]),
    })
    argv = ["affected", "--config", str(root / "docs" / "docs-drift.yaml")]
    assert docs_drift.main([*argv, "--changed", "lib/src/lib/core.py",
                            "--changed", "lib/src/lib/other.py"]) == 0
    assert capsys.readouterr().out.splitlines() == ["site/a.md", "site/b.md", "site/c.md"]


def test_affected_treats_a_cited_path_literally_not_as_a_glob(tmp_path, capsys):
    # The decision doc defines a path citation as a file or directory; a
    # glob-looking citation matches only itself.
    root = workspace(tmp_path, {"a.md": page(path=["lib/src/lib/*.py"])})
    docs_drift.main(["affected", "--config", str(root / "docs" / "docs-drift.yaml"),
                     "--changed", "lib/src/lib/core.py"])
    assert capsys.readouterr().out.splitlines() == []


def test_affected_does_not_match_a_sibling_with_a_shared_prefix(tmp_path, capsys):
    root = workspace(tmp_path, {"a.md": page(path=["lib/src/lib/core.py"]), "b.md": page(path=["lib/src/lib"])})
    docs_drift.main(["affected", "--config", str(root / "docs" / "docs-drift.yaml"),
                     "--changed", "lib/src/lib/core.py.bak", "lib/src/libx/y.py"])
    assert capsys.readouterr().out.splitlines() == ["site/b.md"]


@pytest.mark.parametrize("changed,with_root,listed", [
    ("lib/src/lib/cli.py", True, ["site/a.md"]),      # the console script's module
    ("lib/src/lib/cli.py", False, []),                # unresolvable without the checkouts
    ("lib/pyproject.toml", False, ["site/a.md", "site/c.md"]),  # where scripts are declared
    ("lib/pyproject.toml", True, ["site/a.md", "site/c.md"]),
    ("lib/src/lib/pkg/__init__.py", True, []),        # another script's module
    ("lib/src/lib/core.py", True, []),
])
def test_affected_lists_pages_whose_command_reads_a_changed_file(tmp_path, capsys, changed, with_root, listed):
    root = workspace(tmp_path, {"a.md": page(command=["lib:libcli serve --port"]),
                                "b.md": page(command=["nope:libcli"]),    # malformed: check's to report
                                "c.md": page(command=["lib: "])})         # no script: its member's pyproject only
    cli_member(root)
    argv = ["affected", "--config", str(root / "docs" / "docs-drift.yaml"), "--changed", changed]
    assert docs_drift.main(argv + (["--root", str(root)] if with_root else [])) == 0
    assert capsys.readouterr().out.splitlines() == listed


@pytest.mark.parametrize("pyproject", [
    b"[project]\nname = \"\xff\"\n",                                # not UTF-8
    b"[project.scripts]\nlibcli = \".tmp.x:main\"\n",                 # not a module path
])
def test_affected_with_root_reads_a_broken_pyproject_without_crashing(tmp_path, capsys, pyproject):
    root = workspace(tmp_path, {"a.md": page(command=["lib:libcli"])})
    cli_member(root)
    (root / "lib" / "pyproject.toml").write_bytes(pyproject)
    argv = ["affected", "--config", str(root / "docs" / "docs-drift.yaml"), "--root", str(root),
            "--changed", "lib/pyproject.toml"]
    assert docs_drift.main(argv) == 0
    assert capsys.readouterr().out.splitlines() == ["site/a.md"]


# --- this repo's own declarations -------------------------------------------


def test_this_repos_citations_hold_at_the_checked_out_members(capsys):
    code = docs_drift.main(["check", "--config", str(REPO / "docs-drift.yaml"), "--root", str(_ecosystem_root())])
    out = capsys.readouterr().out
    assert (code, out) == (0, "")

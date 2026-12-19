"""Consumers select SLOs by kind without picking up judgment SLOs (opensrm-gsln).

nthlayer-common gives every judgment SLO slo_type "availability", because its
indicator is a rate (opensrm-5r2q, Rob 2026-12-19, option A: keep the typing).
So a consumer that selects SLOs by kind gets judgment SLOs too unless it
leaves them out. opensrm-wdhy found one that did not: generate's simulate read
a 5% reversal limit as 95% uptime. nthlayer-common 5.25.0 added
ReliabilityManifest.get_classical_slos(kind) and refuses a stray slo_type read
in its own source; this is the same check over the consumers, which common's
suite cannot see.

What it scans: every read of an SLO's kind in nthlayer-generate,
nthlayer-workers, nthlayer-core and nthlayer-bench src/. A read is an
``.slo_type`` attribute load, the name ``"slo_type"`` passed to a call or used
as a subscript (``getattr``, ``attrgetter``, ``d.get(...)``, ``d[...]``), or a
call to a consumer's kind function (CLASSIFIERS: generate's ``slo_kind``,
measure's ``_classical_kind``). Each read must be in a function
that leaves judgment SLOs out, which here means its body names one of
JUDGMENT_GUARDS, or be listed in LEDGER with why it is safe. A read the test
cannot place, or a ledger entry with no read left, fails it, so a new
selection by kind needs a decision and a stale entry cannot quietly allow one.

Limits, stated rather than hidden: naming a guard anywhere in a function's
own body (not a nested def's) counts as guarding the whole function, even if
the guard's result goes unused; a read is judged by the function it is in, not
by what reaches it; and the name "slo_type" bound to a variable first
(``K = "slo_type"; getattr(s, K)``) is not followed. The ledger's reasons
carry the rest.

Run from the ecosystem root with CI's command (.github/workflows/slo-kind-seam.yml).
NTHLAYER_ECOSYSTEM_ROOT names the directory holding the consumer checkouts;
the test fails, naming it, when it is unset or a checkout is missing.

    NTHLAYER_ECOSYSTEM_ROOT=$PWD uv run --isolated --no-project --python 3.11 \\
        --with pytest pytest -q nthlayer/test/test_slo_kind_selection_seam.py
"""

from __future__ import annotations

import ast
import os
from pathlib import Path

import pytest

_ROOT_VAR = "NTHLAYER_ECOSYSTEM_ROOT"

CONSUMERS = ("nthlayer-generate", "nthlayer-workers", "nthlayer-core", "nthlayer-bench")

# A function whose body names one of these leaves judgment SLOs out (or
# selects through common's helpers, which do).
JUDGMENT_GUARDS = frozenset({
    "is_judgment_slo",
    "judgment_type",
    "get_classical_slos",
    "get_standard_slos",
    "get_judgment_slos",
})

# Why each unguarded read is safe, keyed (repo, module under src/, qualified
# function name: Class.method, outer.inner, "" at module level).
# Categories: display (prints or serialises the kind, selects nothing);
# not_an_slo (reads slo_type off a dict, a verdict's metadata or an
# evaluation result, not an SLODefinition); never_judgment (compares only to
# a kind a judgment SLO never carries); classifier (the kind function itself:
# its callers are scanned); caller_guarded (every caller leaves judgment SLOs
# out); open (a selection that includes judgment SLOs, tracked by a bead
# whose id starts the reason).
CATEGORIES = frozenset({
    "display", "not_an_slo", "never_judgment", "classifier", "caller_guarded", "open",
})

LEDGER: dict[tuple[str, str, str], tuple[str, str]] = {
    ("nthlayer-generate", "nthlayer_generate/cli/migrate.py", "_legacy_to_srm_v1"):
        ("never_judgment", "compares to latency only, and writes the type through"),
    ("nthlayer-generate", "nthlayer_generate/cli/slo.py", "slo_show_command"):
        ("display", "prints the indicator type"),
    ("nthlayer-generate", "nthlayer_generate/cli/slo.py", "_no_budget_reason"):
        ("display", "a message for an SLO _is_objective already turned away"),
    ("nthlayer-generate", "nthlayer_generate/core/slo_kind.py", "slo_kind"):
        ("classifier", "generate's kind function; every call to it is scanned"),
    ("nthlayer-generate", "nthlayer_generate/generators/backstage.py",
     "_build_backstage_entity_from_manifest"):
        ("display", "serialises sloType into the Backstage entity"),
    ("nthlayer-generate", "nthlayer_generate/generators/docs.py", "_readme_slos_section"):
        ("display", "a column of the README SLO table"),
    ("nthlayer-generate", "nthlayer_generate/generators/sloth.py",
     "_convert_slo_definition_to_sloth"):
        ("caller_guarded", "called only for SLOs sloth_skip_reason passed"),
    ("nthlayer-generate", "nthlayer_generate/generators/sloth.py", "_canned_events"):
        ("caller_guarded", "called only for SLOs sloth_skip_reason passed"),
    ("nthlayer-generate", "nthlayer_generate/recording_rules/manifest_builder.py",
     "budget_skip_reason"):
        ("never_judgment", "compares slo_kind to latency only"),
    ("nthlayer-generate", "nthlayer_generate/recording_rules/manifest_builder.py",
     "ManifestRecordingRuleBuilder._build_standard_slo_rules"):
        ("caller_guarded", "called per SLO of get_standard_slos()"),
    ("nthlayer-generate", "nthlayer_generate/slos/pipeline.py", "AlertPipeline.evaluate_service"):
        ("open", "opensrm-krwu: budgets and alerts judgment SLOs as availability"),
    ("nthlayer-workers", "nthlayer_workers/correlate/prometheus.py", "verdict_to_event"):
        ("not_an_slo", "copies slo_type from a verdict's custom metadata"),
    ("nthlayer-workers", "nthlayer_workers/correlate/worker.py",
     "CorrelateContractModule._query_latency"):
        ("not_an_slo", "a catalogue SLO dict, compared to latency only"),
    ("nthlayer-workers", "nthlayer_workers/learn/recommendations.py",
     "_tighten_slo_recommendations"):
        ("not_an_slo", "evaluation event dicts, slo_type 'judgment'"),
    ("nthlayer-workers", "nthlayer_workers/learn/recommendations.py",
     "_add_deploy_gate_recommendations"):
        ("not_an_slo", "evaluation event dicts, slo_type 'judgment'"),
    ("nthlayer-workers", "nthlayer_workers/learn/retrospective.py", "_generate_recommendations"):
        ("not_an_slo", "verdict custom metadata, slo_type 'judgment'"),
    ("nthlayer-workers", "nthlayer_workers/measure/adapters/prometheus.py", "_classical_kind"):
        ("classifier", "measure's kind function; its caller checks judgment_type first"),
    ("nthlayer-workers", "nthlayer_workers/measure/adapters/prometheus.py",
     "evaluation_custom_metadata"):
        ("not_an_slo", "an evaluation result's slo_type (traditional/judgment)"),
    ("nthlayer-workers", "nthlayer_workers/measure/adapters/prometheus.py", "evaluate_slos"):
        ("not_an_slo", "an evaluation spec's slo_type (traditional/judgment)"),
    ("nthlayer-workers", "nthlayer_workers/measure/cli.py", "cmd_evaluate_once._run"):
        ("not_an_slo", "an evaluation result's slo_type (traditional/judgment)"),
    ("nthlayer-workers", "nthlayer_workers/respond/agents/base.py",
     "AgentBase._build_service_context_prompt"):
        ("display", "an evaluation event's slo_type in the agent prompt"),
    ("nthlayer-workers", "nthlayer_workers/respond/cli.py", "cmd_respond"):
        ("not_an_slo", "copies slo_type from an evaluation's custom metadata"),
}

# The consumers' kind functions. A call to one is a kind read, so each
# classifier's callers are scanned as its LEDGER entry says.
CLASSIFIERS = frozenset({"slo_kind", "_classical_kind"})

assert LEDGER, "empty LEDGER"


def _root() -> Path:
    value = os.environ.get(_ROOT_VAR)
    if not value:
        pytest.fail(f"{_ROOT_VAR} is not set: point it at the directory holding {', '.join(CONSUMERS)}")
    root = Path(value)
    if not root.is_dir():
        pytest.fail(f"{_ROOT_VAR}={value} is not a directory")
    return root


def _names_slo_type(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and node.value == "slo_type"


def _is_kind_read(node: ast.AST, classifiers: frozenset[str]) -> bool:
    if isinstance(node, ast.Attribute) and node.attr == "slo_type":
        return isinstance(node.ctx, ast.Load)
    # A classifier named at all, called or passed as a value (key=slo_kind,
    # map(slo_kind, ...), kind_of = slo_kind), is a kind read.
    if isinstance(node, ast.Name) and node.id in classifiers:
        return isinstance(node.ctx, ast.Load)
    if isinstance(node, ast.Attribute) and node.attr in classifiers:
        return isinstance(node.ctx, ast.Load)
    if isinstance(node, ast.Call):
        return any(_names_slo_type(a) for a in node.args) or any(
            _names_slo_type(k.value) for k in node.keywords
        )
    if isinstance(node, ast.Subscript):
        return _names_slo_type(node.slice)
    if isinstance(node, ast.MatchClass):
        return "slo_type" in node.kwd_attrs
    if isinstance(node, ast.MatchMapping):
        return any(_names_slo_type(k) for k in node.keys)
    return False


def _classifier_names(tree: ast.Module) -> frozenset[str]:
    """CLASSIFIERS plus the local names a module imports one of them as."""
    aliases = {
        alias.asname
        for node in ast.walk(tree)
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in node.names
        if alias.asname and alias.name.rsplit(".", 1)[-1] in CLASSIFIERS
    }
    return CLASSIFIERS | aliases


def _names_a_guard(fn: ast.AST) -> bool:
    """Whether *fn*'s own body names a guard; a nested def's body is its own."""
    pending = list(ast.iter_child_nodes(fn))
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if isinstance(node, ast.Attribute) and node.attr in JUDGMENT_GUARDS:
            return True
        if isinstance(node, ast.Name) and node.id in JUDGMENT_GUARDS:
            return True
        if isinstance(node, ast.Constant) and node.value in JUDGMENT_GUARDS:
            return True
        pending.extend(ast.iter_child_nodes(node))
    return False


def kind_reads(source: str) -> list[tuple[int, str, bool]]:
    """Each read of an SLO's kind in *source*: (line, qualified function name
    or "" at module level, whether that function names a judgment guard)."""
    tree = ast.parse(source)
    classifiers = _classifier_names(tree)
    reads: list[tuple[int, str, bool]] = []

    def visit(node: ast.AST, scope: list[str], fn: ast.AST | None) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            scope = [*scope, node.name]
            if not isinstance(node, ast.ClassDef):
                fn = node
        if _is_kind_read(node, classifiers):
            reads.append((node.lineno, ".".join(scope), fn is not None and _names_a_guard(fn)))
        for child in ast.iter_child_nodes(node):
            visit(child, scope, fn)

    visit(tree, [], None)
    return reads


# The scanner, on the forms it must find and the ones it must leave alone.
PROBES = {
    "attribute": ('def f(s):\n    return s.slo_type == "availability"\n', [(2, "f", False)]),
    "normalised": ('def f(s):\n    return s.slo_type.strip().lower() == "availability"\n',
                   [(2, "f", False)]),
    "getattr": ('def f(s):\n    return getattr(s, "slo_type")\n', [(2, "f", False)]),
    "dict_get": ('def f(d):\n    return d.get("slo_type")\n', [(2, "f", False)]),
    "subscript": ('def f(d):\n    return d["slo_type"]\n', [(2, "f", False)]),
    "classifier": ('def f(s):\n    return slo_kind(s) == "availability"\n', [(2, "f", False)]),
    "measure_classifier": ('def f(s):\n    return _classical_kind(s) == "availability"\n',
                           [(2, "f", False)]),
    "module_classifier": ('def f(s):\n    return slo_kind_mod.slo_kind(s)\n', [(2, "f", False)]),
    "guarded": ('def f(s):\n    return not s.is_judgment_slo() and s.slo_type == "a"\n',
                [(2, "f", True)]),
    "method": ('class C:\n    def f(self, s):\n        return s.slo_type\n', [(3, "C.f", False)]),
    "aliased_classifier": ('from m import slo_kind as kind_of\ndef f(s):\n    return kind_of(s)\n',
                           [(3, "f", False)]),
    "sort_key": ('def f(slos):\n    return sorted(slos, key=lambda s: s.slo_type)\n',
                 [(2, "f", False)]),
    "classifier_as_key": ('def f(slos):\n    return sorted(slos, key=slo_kind)\n',
                          [(2, "f", False)]),
    "classifier_mapped": ('def f(slos):\n    return list(map(slo_kind, slos))\n',
                          [(2, "f", False)]),
    "classifier_rebound": ('kind_of = slo_kind\n', [(1, "", False)]),
    "comprehension": ('def f(m):\n    return [s for s in m.slos if slo_kind(s) == "a"]\n',
                      [(2, "f", False)]),
    "module_level": ('PICKED = [s for s in SLOS if s.slo_type == "a"]\n', [(1, "", False)]),
    "keyword_get": ('def f(d):\n    return d.get(key="slo_type")\n', [(2, "f", False)]),
    "match_class": ('def f(s):\n    match s:\n        case SLODefinition(slo_type="a"):\n'
                    '            pass\n', [(3, "f", False)]),
    "match_mapping": ('def f(d):\n    match d:\n        case {"slo_type": "a"}:\n'
                      '            pass\n', [(3, "f", False)]),
    "bare_name_guard": ('from c import is_judgment_slo\ndef f(s):\n'
                        '    return not is_judgment_slo(s) and s.slo_type == "a"\n',
                        [(3, "f", True)]),
    "guard_in_nested_def": ('def f(s):\n    def g(x):\n        return x.is_judgment_slo()\n'
                            '    return s.slo_type\n', [(4, "f", False)]),
    "write": ('def f(s):\n    s.slo_type = "latency"\n', []),
    "keyword": ('def f():\n    return SLODefinition(slo_type="latency")\n', []),
}

assert sorted(PROBES), "empty parametrize source: sorted(PROBES)"


@pytest.mark.parametrize("name", sorted(PROBES))
def test_the_scanner_on_known_forms(name):
    source, expected = PROBES[name]
    assert kind_reads(source) == expected


def _scan(root: Path) -> dict[tuple[str, str, str], list[tuple[int, bool]]]:
    found: dict[tuple[str, str, str], list[tuple[int, bool]]] = {}
    for repo in CONSUMERS:
        src = root / repo / "src"
        if not src.is_dir():
            pytest.fail(f"missing checkout: {src} ({_ROOT_VAR}={root})")
        files = sorted(src.rglob("*.py"))
        assert files, f"no sources under {src}"
        for path in files:
            for line, qualname, guarded in kind_reads(path.read_text()):
                key = (repo, path.relative_to(src).as_posix(), qualname)
                found.setdefault(key, []).append((line, guarded))
    return found


@pytest.fixture(scope="module")
def found():
    """One scan of the consumers, shared, so the tests judge the same reads."""
    return _scan(_root())


def test_every_kind_read_in_the_consumers_is_guarded_or_ledgered(found):
    assert found, "no kind reads found in any consumer: the scan is not reading them"

    unplaced = sorted(
        f"{repo}/src/{module}:{lines[0][0]} {qualname or '<module>'}"
        for (repo, module, qualname), lines in found.items()
        if not all(guarded for _, guarded in lines) and (repo, module, qualname) not in LEDGER
    )
    assert unplaced == [], (
        "a read of an SLO's kind that leaves judgment SLOs in: select through "
        "ReliabilityManifest.get_classical_slos(kind), exclude is_judgment_slo(), "
        f"or add it to LEDGER with why it is safe: {unplaced}"
    )


def test_every_ledger_entry_still_names_an_unguarded_read(found):
    """A stale entry would quietly allow a new read in a function of the same
    name; one whose function now names a guard no longer needs its entry."""

    stale = sorted(
        key for key in LEDGER
        if key not in found or all(guarded for _, guarded in found[key])
    )
    assert stale == [], f"remove these LEDGER entries: {stale}"


def test_ledger_classifiers_match_CLASSIFIERS():
    """A classifier entry stands for "its callers are scanned", which holds
    only for a function in CLASSIFIERS."""
    ledgered = {qualname.rsplit(".", 1)[-1]
                for (_, _, qualname), (category, _) in LEDGER.items()
                if category == "classifier"}
    assert ledgered == CLASSIFIERS


def test_every_ledger_entry_has_a_known_category_and_a_reason():
    bad = sorted(
        key for key, (category, reason) in LEDGER.items()
        if category not in CATEGORIES or not reason.strip()
    )
    assert bad == []
    opens = [reason for category, reason in LEDGER.values() if category == "open"]
    assert all(reason.startswith("opensrm-") for reason in opens), opens

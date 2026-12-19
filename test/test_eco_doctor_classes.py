"""eco-doctor's finding classes and its summary footer (opensrm-ttcr).

The footer used to say that a path source hides every finding from `uv sync`.
That is true of range findings and false of currency findings (a checkout
behind its remote), so the summary now names each class present and says only
what is true of it. These tests compare against the module's own constants and
the prefixes its source emits, never against hand-copied text.
"""
from __future__ import annotations

import ast
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "scripts" / "eco_doctor.py"
_spec = importlib.util.spec_from_file_location("eco_doctor", SCRIPT)
assert _spec and _spec.loader
eco_doctor = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(eco_doctor)

# The parametrised tests below iterate these: guard them at import, so an
# emptied constant fails collection instead of collecting nothing.
assert len(sorted(eco_doctor.RANGE_PREFIXES)) == 8
assert len(sorted(eco_doctor.CURRENCY_PREFIXES)) == 3

PREFIX_CHARS = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ<>-")

SENTENCES = {
    "range": eco_doctor.FOOTER_RANGE,
    "currency": eco_doctor.FOOTER_CURRENCY,
    "unclassified": eco_doctor.FOOTER_UNCLASSIFIED,
}


def emitted_prefixes() -> set[str]:
    """The first token of every finding f-string in the source.

    A finding is an f-string that starts with an upper-case prefix and a space
    (DUPLICATE-SCRIPT fills its 16-column field, so one space is all it gets),
    the shape every check returns. Read from the code, so a new check
    whose prefix nobody classified fails here.
    """
    tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
    found = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.JoinedStr) or not node.values:
            continue
        head = node.values[0]
        if not (isinstance(head, ast.Constant) and isinstance(head.value, str)):
            continue
        token, space, _ = head.value.partition(" ")
        if space and len(token) > 1 and set(token) <= PREFIX_CHARS:
            found.add(token)
    return found


def docstring_classes() -> dict[str, set[str]]:
    """The FINDING CLASSES table in the module docstring, class -> prefixes."""
    doc = eco_doctor.__doc__ or ""
    table = doc.split("FINDING CLASSES", 1)[1].split("A new prefix", 1)[0]
    classes: dict[str, set[str]] = {}
    current = None
    for raw in table.splitlines()[1:]:
        words = raw.split("->")[0].split()
        if not words:
            continue
        if words[0] in ("range", "currency"):
            current, words = words[0], words[1:]
        if current:
            classes.setdefault(current, set()).update(
                w for w in words if not w.startswith("(") and not w.endswith(")"))
    return classes


def test_every_emitted_prefix_is_classified():
    emitted = emitted_prefixes()
    assert len(emitted) == 11
    assert emitted == eco_doctor.RANGE_PREFIXES | eco_doctor.CURRENCY_PREFIXES


def test_the_two_classes_do_not_overlap():
    assert not eco_doctor.RANGE_PREFIXES & eco_doctor.CURRENCY_PREFIXES


def test_the_docstring_table_matches_the_constants():
    assert docstring_classes() == {
        "range": set(eco_doctor.RANGE_PREFIXES),
        "currency": set(eco_doctor.CURRENCY_PREFIXES),
    }


@pytest.mark.parametrize("prefix", sorted(eco_doctor.RANGE_PREFIXES))
def test_range_prefixes_classify_as_range(prefix):
    assert eco_doctor.finding_class(f"{prefix}   repo   detail") == "range"


@pytest.mark.parametrize("prefix", sorted(eco_doctor.CURRENCY_PREFIXES))
def test_currency_prefixes_classify_as_currency(prefix):
    assert eco_doctor.finding_class(f"{prefix}   repo   detail") == "currency"


@pytest.mark.parametrize("line", ["", "   ", "STALEST  repo  x", "stale  repo  x",
                                  "repo STALE x", "BEHIND-ISH  repo"])
def test_anything_else_is_unclassified(line):
    assert eco_doctor.finding_class(line) == "unclassified"


@pytest.mark.parametrize("classes, counts, count_line", [
    (["range", "range"], {"range": 2, "currency": 0, "unclassified": 0},
     "eco-doctor: 2 finding(s): 2 range."),
    (["currency", "range", "currency"], {"range": 1, "currency": 2, "unclassified": 0},
     "eco-doctor: 3 finding(s): 1 range, 2 currency."),
    (["unclassified", "currency"], {"range": 0, "currency": 1, "unclassified": 1},
     "eco-doctor: 2 finding(s): 1 currency, 1 unclassified."),
])
def test_the_count_line_counts_each_class_present(classes, counts, count_line):
    """The counts are structured (class_counts); the line is footer_lines' own
    return value, a function result, not captured output."""
    sample = {"range": "STALE  r  x", "currency": "BEHIND  r  x", "unclassified": "ODD  r  x"}
    findings = [sample[c] for c in classes]
    assert eco_doctor.class_counts(findings) == counts
    assert eco_doctor.footer_lines(findings)[0] == count_line


def test_a_duplicate_name_finding_ends_with_its_action(tmp_path):
    """Two distinct repositories declaring one name: the finding names both and
    ends with the action clause, and it is still a range finding."""
    repos = []
    for d in ("one", "two"):
        repo = tmp_path / d
        repo.mkdir()
        (repo / "pyproject.toml").write_text('[project]\nname = "shared"\nversion = "1.0.0"\n')
        git = ["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t"]
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        subprocess.run([*git, "add", "-A"], check=True)
        subprocess.run([*git, "commit", "-q", "-m", "init"], check=True)
        repos.append(repo)
    findings = eco_doctor.duplicate_name_findings(repos)
    assert len(findings) == 1
    assert eco_doctor.finding_class(findings[0]) == "range"
    assert findings[0].endswith(eco_doctor.DUPLICATE_NAME_ACTION)
    # The clause opensrm-ttcr asked for, in the bead's own words, so the
    # wording cannot drift while the test compares the constant with itself.
    assert "distinct repositories, not worktrees" in eco_doctor.DUPLICATE_NAME_ACTION
    named = findings[0][:-len(eco_doctor.DUPLICATE_NAME_ACTION)].split(" declared by ", 1)[1]
    assert named.split(", ") == ["one", "two"]


@pytest.mark.parametrize("classes, expected", [
    (["range"], ["range"]),
    (["currency"], ["currency"]),
    (["currency", "range", "currency"], ["range", "currency"]),
    (["unclassified"], ["unclassified"]),
    (["range", "currency", "unclassified"], ["range", "currency", "unclassified"]),
])
def test_the_footer_says_only_what_is_true_of_the_classes_present(classes, expected):
    sample = {"range": "STALE  r  x", "currency": "BEHIND  r  x", "unclassified": "ODD  r  x"}
    lines = eco_doctor.footer_lines([sample[c] for c in classes])
    assert lines[1:] == [SENTENCES[c] for c in expected]
    assert lines[0] not in SENTENCES.values()


def test_a_currency_only_run_prints_no_path_source_sentence(tmp_path):
    """End to end: a repo with no upstream gives NO-UPSTREAM under --fetch and
    nothing else, and the printed summary carries the currency sentence only."""
    repo = tmp_path / "solo"
    repo.mkdir()
    (repo / "pyproject.toml").write_text('[project]\nname = "solo"\nversion = "1.0.0"\n')
    git = ["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t"]
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "init"], check=True)

    run = subprocess.run([sys.executable, str(SCRIPT), "--fetch"], cwd=tmp_path,
                         capture_output=True, text=True, check=False)
    out = run.stdout.splitlines()
    findings = [line for line in out if line and not line.startswith("eco-doctor:")]
    assert run.returncode == eco_doctor.EXIT_FINDINGS
    assert [eco_doctor.finding_class(line) for line in findings] == ["currency"]
    assert eco_doctor.FOOTER_CURRENCY in out
    assert eco_doctor.FOOTER_RANGE not in out
    assert out[-2:] == eco_doctor.footer_lines(findings)

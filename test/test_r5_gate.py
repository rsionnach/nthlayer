"""Tests for scripts/r5_gate.py, the gate's bookkeeping CLI (opensrm-d7ky.5).

Every test drives the CLI's ``main`` the way the supervisor does, against a
real r5_state (the lock check and the append-only check), the real finding
parser and the real round record, over a real git repository. The fixtures
are synthetic. A report's shape follows the parser's section 6 contract (the
``R5-FINDINGS:`` last line, the Finding keys, closures by ``resolves``), and a
state follows the r5-supervise skill's schema.
"""

from __future__ import annotations

import datetime
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import eco_gate  # noqa: E402
import r5_baseline  # noqa: E402
import r5_findings  # noqa: E402
import r5_gate  # noqa: E402
import r5_record  # noqa: E402

REPO = "nthlayer"
BEAD = "opensrm-fx.9"


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True,
                          text=True).stdout.strip()


def commit(cwd: Path, name: str, text: str, message: str) -> str:
    (cwd / name).write_text(text)
    git(cwd, "add", name)
    git(cwd, "commit", "-q", "-m", message)
    return git(cwd, "rev-parse", "HEAD")


def finding(severity: str = "IMPORTANT", claim: str = "the branch never fires",
            resolves: str | None = None, lens: str = "correctness",
            level: str = "script") -> dict:
    """A reviewer's finding in the section 6 Finding shape."""
    return {"lens": lens, "severity": severity, "path": "a.py", "start_line": 1,
            "end_line": 2, "claim": claim, "evidence": "a.py:1 returns early",
            "fix": "drop the early return", "verification_level": level,
            "resolves": resolves, "regression": False}


def report(findings: list) -> str:
    return "Prose about the review.\n\nR5-FINDINGS: " + json.dumps(findings) + "\n"


def round0(head: str) -> dict:
    step = {"name": "suite", "argv": ["pytest", "-q"], "exit": 0, "duration_s": 1.0,
            "output_tail": "3 passed\n", "output_bytes": 9}
    return {"ts": "2026-12-22T10:00:00Z", "event": "round0_completed", "head": head,
            "started": "2026-12-22T09:59:00Z", "steps": [step],
            "checks": {"available": True}, "findings": [], "verdict": "ok"}


@pytest.fixture
def gate(tmp_path: Path):
    """A started gate: a repo with a base and a change commit, the lock held
    for BEAD, and the state file with round 0 logged."""
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "t@example.invalid")
    git(repo, "config", "user.name", "t")
    base = commit(repo, "a.py", "x = 1\n", "base")
    head = commit(repo, "a.py", "x = 2\n", f"feat: change · {BEAD}")
    root = tmp_path / "eco"
    (root / ".claude").mkdir(parents=True)
    (root / ".claude" / f"r5-supervisor-{REPO}--{BEAD}.lock").write_text(json.dumps(
        {"repo": REPO, "target": BEAD, "supervisor": "r5-supervise"}))
    state = {"supervisor": "r5-supervise", "version": 2, "target_bead": BEAD,
             "started_at": "2026-12-22T09:58:00Z",
             "passes": ["correctness", "edge-cases", "provenance"],
             "advisory_passes": ["clarity", "excellence"], "current_pass": None,
             "completed_passes": [], "advisory_results": [], "audit_trail": [round0(head)],
             "status": "in_progress", "dry_run": False, "verification_floor": "script",
             "diff_range": {REPO: {"base": base, "head": head, "worktree": str(repo)}}}
    (root / ".claude" / f"r5-active-{REPO}--{BEAD}.json").write_text(json.dumps(state))
    return root, repo


def run(root: Path, *args: str) -> int:
    cmd, rest = args[0], args[1:]
    return r5_gate.main(["--root", str(root), cmd, "--repo", REPO, "--target", BEAD, *rest])


def state_of(root: Path) -> dict:
    return json.loads((root / ".claude" / f"r5-active-{REPO}--{BEAD}.json").read_text())


def write_report(root: Path, capsys, pass_name: str, findings: list) -> Path:
    capsys.readouterr()
    assert run(root, "report-path", "--pass", pass_name) == 0
    path = Path(capsys.readouterr().out.strip())
    path.write_text(report(findings))
    return path


def brief(tmp_path: Path) -> str:
    path = tmp_path / "brief.md"
    path.write_text("x" * 123)
    return str(path)


def clean_pass(root: Path, tmp_path: Path, capsys, name: str, *done: str) -> None:
    assert run(root, "pass-start", "--pass", name) == 0
    assert run(root, "dispatched", "--pass", name, "--brief", brief(tmp_path)) == 0
    write_report(root, capsys, name, [])
    extra = ["--mutations", "4", "0"] if name == "provenance" else []
    assert run(root, "findings", "--pass", name, *extra) == 0
    assert run(root, "pass-done", "--pass", name, *done) == 0


# ---------------------------------------------------------------- whole gate


def test_a_whole_gate_builds_a_record_that_checks_clean(gate, tmp_path, capsys):
    """Every transition through the CLI, a fix-loop included: the archive
    the trail makes builds, validates and passes the verdict check for the
    fixed tree, and the counts in it are the parser's, not typed."""
    root, repo = gate
    assert run(root, "pass-start", "--pass", "correctness") == 0
    assert run(root, "dispatched", "--pass", "correctness", "--brief", brief(tmp_path)) == 0
    write_report(root, capsys, "correctness", [finding("IMPORTANT"), finding("MINOR", "a nit")])
    assert run(root, "findings", "--pass", "correctness", "--tokens", "900") == 0
    fps = [f["fingerprint"] for f in state_of(root)["audit_trail"][-1]["open_set"]]
    assert run(root, "pass-done", "--pass", "correctness") == 2  # IMPORTANT still open
    commit(repo, "a.py", "x = 3\n", f"r5(correctness): 1 finding · {BEAD}")
    assert run(root, "fixes", "--pass", "correctness", "--status", f"{fps[0]}=fixed",
               f"{fps[1]}=fixed_in_passing", "--files", "a.py") == 0
    assert run(root, "tests") == 0
    assert run(root, "commit", "--checkout", str(repo)) == 0
    assert run(root, "tests", "--suite", "r5_provenance_checks", "--hits", "0") == 0
    assert run(root, "dispatched", "--pass", "correctness", "--brief", brief(tmp_path)) == 0
    path = write_report(root, capsys, "correctness",
                        [finding(resolves=fps[0]), finding("MINOR", "a nit", resolves=fps[1])])
    assert path.name == "correctness-2.md"
    assert run(root, "findings", "--pass", "correctness") == 0
    assert run(root, "pass-done", "--pass", "correctness") == 0
    clean_pass(root, tmp_path, capsys, "edge-cases")
    clean_pass(root, tmp_path, capsys, "provenance", "--provenance", "mutations_run=4",
               "mutations_survived=0")
    for name in ("clarity", "excellence"):
        assert run(root, "dispatched", "--pass", name, "--brief", brief(tmp_path)) == 0
        write_report(root, capsys, name, [finding("MINOR", "rename x", lens=name)])
        assert run(root, "advisory", "--pass", name, "--verdict", "PASS") == 0
    assert run(root, "verdict", "--checkout", str(repo)) == 0
    assert run(root, "close", "--reason", "clean") == 0

    st = state_of(root)
    assert st["status"] == "completed"
    assert [s["name"] for s in st["completed_passes"]] == ["correctness", "edge-cases",
                                                           "provenance"]
    corr = st["completed_passes"][0]
    assert (corr["findings_count_initial"], corr["fix_iterations"]) == (2, 1)
    assert corr["commit_shas"] == [git(repo, "rev-parse", "HEAD")]
    assert st["completed_passes"][2]["provenance"]["mutations_run"] == 4
    assert [r["pass"] for r in st["advisory_results"]] == ["clarity", "excellence"]
    first = next(e for e in st["audit_trail"] if e["event"] == "findings_received")
    assert first["counts"] == {"critical": 0, "important": 1, "minor": 1}
    assert first["tokens_total"] == 900
    fixes = next(e for e in st["audit_trail"] if e["event"] == "fixes_applied")
    assert fixes["statuses"] == {fps[0]: "fixed", fps[1]: "fixed_in_passing"}
    assert fixes["files_changed"] == ["a.py"]
    made = next(e for e in st["audit_trail"] if e["event"] == "commit_made")
    assert made["repo"] == REPO
    checks = [e for e in st["audit_trail"] if e.get("suite") == "r5_provenance_checks"]
    assert [(e["event"], e["hits"]) for e in checks] == [("tests_passed", 0)]
    prov = next(e for e in st["audit_trail"]
                if e["event"] == "findings_received" and e["pass"] == "provenance")
    assert (prov["mutations_run"], prov["mutations_survived"]) == (4, 0)
    record = r5_record.build(st)
    assert r5_record.validate(record)["valid"]
    assert r5_record.check(record, git(repo, "rev-parse", "HEAD^{tree}"))["ok"]


def test_advisory_reads_can_run_before_the_blocking_passes(gate, tmp_path, capsys):
    """The order since opensrm-v72rq: clarity and excellence on the head round
    0 passed, one fold-in commit, then the blocking passes. The record builds,
    every blocking round names the fold-in as its head, and the verdict is for
    the fold-in's tree."""
    root, repo = gate
    before = git(repo, "rev-parse", "HEAD")
    for name in ("clarity", "excellence"):
        assert run(root, "dispatched", "--pass", name, "--brief", brief(tmp_path)) == 0
        write_report(root, capsys, name, [finding("MINOR", "rename x", lens=name)])
        assert run(root, "advisory", "--pass", name, "--verdict", "PASS") == 0
    folded = commit(repo, "a.py", "y = 2\n", f"r5(advisory): 2 notes · {BEAD}")
    assert run(root, "commit", "--checkout", str(repo)) == 0
    assert run(root, "tests") == 0
    for name in ("correctness", "edge-cases"):
        clean_pass(root, tmp_path, capsys, name)
    clean_pass(root, tmp_path, capsys, "provenance", "--provenance", "mutations_run=4",
               "mutations_survived=0")
    assert run(root, "verdict", "--checkout", str(repo)) == 0
    assert run(root, "close", "--reason", "clean") == 0

    st = state_of(root)
    # The fold-in belongs to no blocking pass, and none of them needed a fix.
    assert [(s["name"], s["fix_iterations"], s["commit_shas"]) for s in st["completed_passes"]] == [
        ("correctness", 0, []), ("edge-cases", 0, []), ("provenance", 0, [])]
    record = r5_record.build(st)
    assert r5_record.validate(record)["valid"]
    assert [(r["kind"], list(r["lenses"]), r["head"]) for r in record["rounds"]] == [
        ("preflight", ["provenance"], before),
        ("review", ["clarity"], before), ("review", ["excellence"], before),
        ("fix", [], folded),
        ("review", ["correctness"], folded), ("review", ["edge_cases"], folded),
        ("review", ["provenance"], folded)]
    assert record["verdict"]["head_sha"] == folded
    assert r5_record.check(record, git(repo, "rev-parse", "HEAD^{tree}"))["ok"]
    assert not r5_record.check(record, git(repo, "rev-parse", f"{before}^{{tree}}"))["ok"]
    row = r5_baseline.analyse_record(record)
    assert {k: v["reviews"] for k, v in row["lenses"].items()} == dict.fromkeys(
        ("clarity", "excellence", "correctness", "edge-cases", "provenance"), 1)


def set_state(root: Path, **fields) -> None:
    path = root / ".claude" / f"r5-active-{REPO}--{BEAD}.json"
    path.write_text(json.dumps(dict(state_of(root), **fields)))


def test_a_pass_starts_only_once_the_last_commit_is_tested(gate, capsys):
    """An advisory fold-in is in no pass, so pass-done never looks for its
    tests: a gate interrupted between the two must not go on (opensrm-v72rq).
    A run logged before the commit does not cover it, and a second commit needs
    its own."""
    root, repo = gate
    for text in ("y = 2\n", "y = 3\n"):
        commit(repo, "a.py", text, f"r5(advisory): 1 note · {BEAD}")
        assert run(root, "commit", "--checkout", str(repo)) == 0
        before = state_of(root)
        capsys.readouterr()
        assert run(root, "pass-start", "--pass", "correctness") == 2
        assert git(repo, "rev-parse", "HEAD")[:12] in capsys.readouterr().err
        assert state_of(root) == before
        assert run(root, "tests") == 0
    assert run(root, "pass-start", "--pass", "correctness") == 0


@pytest.mark.parametrize(("verdict", "code"), [("ok", 0), ("PREFLIGHT_FAILED", 2)])
def test_a_green_round0_rerun_tests_the_commit_before_it(gate, verdict, code):
    """A floor bump for a repin is tested by the round 0 run again after it."""
    root, repo = gate
    commit(repo, "a.py", "y = 2\n", f"floor bump · {BEAD}")
    assert run(root, "commit", "--checkout", str(repo)) == 0
    trail = state_of(root)["audit_trail"]
    set_state(root, audit_trail=[*trail, {"ts": "2026-12-22T11:00:00Z", "event": "round0_rerun",
                                          "verdict": verdict}])
    assert run(root, "pass-start", "--pass", "correctness") == code


@pytest.mark.parametrize("last", [
    {"event": "tests_failed", "suite": "r5_provenance_checks"},
    {"event": "tests_passed", "suite": "r5_provenance_checks", "hits": 2}])
def test_a_red_run_is_not_the_commits_test_run(gate, last):
    """What was logged last decides: a red run after a green one, or checks
    that hit, leave the commit untested until a clean run follows."""
    root, repo = gate
    commit(repo, "a.py", "y = 2\n", f"r5(advisory): 1 note · {BEAD}")
    assert run(root, "commit", "--checkout", str(repo)) == 0
    earlier = [] if last["event"] == "tests_passed" else [{"event": "tests_passed"}]
    trail = state_of(root)["audit_trail"]
    set_state(root, audit_trail=[*trail, *({"ts": "2026-12-22T11:00:00Z", **e}
                                           for e in [*earlier, last])])
    assert run(root, "pass-start", "--pass", "correctness") == 2
    assert run(root, "tests") == 0
    assert run(root, "pass-start", "--pass", "correctness") == 0


def test_a_red_run_with_no_commit_logged_does_not_refuse_a_pass(gate):
    root, _ = gate
    trail = state_of(root)["audit_trail"]
    set_state(root, audit_trail=[*trail, {"ts": "2026-12-22T11:00:00Z", "event": "tests_failed"}])
    assert run(root, "pass-start", "--pass", "correctness") == 0


@pytest.mark.parametrize("name", ["correctness", "clarity"])
def test_a_paused_gate_dispatches_no_reviewer(gate, tmp_path, capsys, name):
    """A pause inside a pass is followed by a re-review, not by pass-start, and
    an advisory read has no pass-start at all."""
    root, _ = gate
    if name == "correctness":
        assert run(root, "pass-start", "--pass", name) == 0
    set_state(root, status="awaiting_user_confirmation")
    before = state_of(root)
    assert run(root, "dispatched", "--pass", name, "--brief", brief(tmp_path)) == 2
    assert "awaiting_user_confirmation" in capsys.readouterr().err
    assert state_of(root) == before
    set_state(root, status="in_progress")
    assert run(root, "dispatched", "--pass", name, "--brief", brief(tmp_path)) == 0


def test_a_verdict_needs_the_last_commit_tested(gate, tmp_path, capsys):
    """A commit after the last pass is in no pass either: a gate that ran its
    advisory reads last folds in there."""
    root, repo = gate
    for name in ("correctness", "edge-cases"):
        clean_pass(root, tmp_path, capsys, name)
    clean_pass(root, tmp_path, capsys, "provenance", "--provenance", "mutations_run=4",
               "mutations_survived=0")
    commit(repo, "a.py", "y = 2\n", f"r5(advisory): 1 note · {BEAD}")
    assert run(root, "commit", "--checkout", str(repo)) == 0
    before = state_of(root)
    capsys.readouterr()
    assert run(root, "verdict", "--checkout", str(repo)) == 2
    assert "no tests_passed after the last commit" in capsys.readouterr().err
    assert state_of(root) == before
    assert run(root, "tests") == 0
    assert run(root, "verdict", "--checkout", str(repo)) == 0


@pytest.mark.parametrize("status", ["awaiting_user_confirmation", "failed", "aborted"])
def test_a_stopped_gate_starts_no_pass(gate, capsys, status):
    """While the status is not in_progress the parallel-block hook ignores the
    gate, so a pass started then could have two reviewers at once."""
    root, _ = gate
    set_state(root, status=status)
    before = state_of(root)
    assert run(root, "pass-start", "--pass", "correctness") == 2
    assert status in capsys.readouterr().err
    assert state_of(root) == before
    set_state(root, status="in_progress")
    assert run(root, "pass-start", "--pass", "correctness") == 0


# ---------------------------------------------------------------- refusals


def test_every_write_goes_through_the_lock(gate, tmp_path):
    """A lock held for another bead refuses the transition and leaves the
    state as it was: the CLI cannot bypass r5_state's check."""
    root, _ = gate
    lock = root / ".claude" / f"r5-supervisor-{REPO}--{BEAD}.lock"
    lock.write_text(json.dumps({"repo": REPO, "target": "opensrm-other", "supervisor": "x"}))
    before = state_of(root)
    assert run(root, "pass-start", "--pass", "correctness") == 2
    assert state_of(root) == before


@pytest.mark.parametrize("args", [("pass-start", "--pass", "correctness"),
                                  ("report-path", "--pass", "correctness")])
def test_a_state_for_another_bead_is_refused(gate, args):
    """report-path writes nothing, so r5_state never sees it: the CLI's own check."""
    root, _ = gate
    path = root / ".claude" / f"r5-active-{REPO}--{BEAD}.json"
    st = json.loads(path.read_text())
    path.write_text(json.dumps(dict(st, target_bead="opensrm-other")))
    assert run(root, *args) == 2


def test_an_archived_gate_is_refused(gate):
    root, _ = gate
    (root / ".claude" / f"r5-active-{REPO}--{BEAD}.json").unlink()
    assert run(root, "tests") == 2


@pytest.mark.parametrize("name", ["clarity", "nope"])
def test_pass_start_takes_only_a_blocking_pass(gate, name):
    root, _ = gate
    assert run(root, "pass-start", "--pass", name) == 2


def test_pass_start_refuses_while_another_pass_runs(gate):
    root, _ = gate
    assert run(root, "pass-start", "--pass", "correctness") == 0
    assert run(root, "pass-start", "--pass", "edge-cases") == 2


def test_a_completed_pass_cannot_start_again(gate, tmp_path, capsys):
    root, _ = gate
    clean_pass(root, tmp_path, capsys, "correctness")
    assert run(root, "pass-start", "--pass", "correctness") == 2


def test_dispatched_needs_the_current_pass(gate, tmp_path):
    root, _ = gate
    assert run(root, "dispatched", "--pass", "correctness", "--brief", brief(tmp_path)) == 2


def test_dispatched_records_the_brief_length_and_the_iteration(gate, tmp_path, capsys):
    root, _ = gate
    assert run(root, "pass-start", "--pass", "correctness") == 0
    assert run(root, "dispatched", "--pass", "correctness", "--brief", brief(tmp_path)) == 0
    first = state_of(root)["audit_trail"][-1]
    assert (first["brief_chars"], "iteration" in first) == (123, False)
    write_report(root, capsys, "correctness", [finding()])
    assert run(root, "findings", "--pass", "correctness") == 0
    assert run(root, "dispatched", "--pass", "correctness", "--brief", brief(tmp_path)) == 0
    assert state_of(root)["audit_trail"][-1]["iteration"] == 2


def test_a_missing_brief_is_refused(gate, tmp_path):
    root, _ = gate
    assert run(root, "pass-start", "--pass", "correctness") == 0
    assert run(root, "dispatched", "--pass", "correctness", "--brief",
               str(tmp_path / "none.md")) == 2


def test_an_unparsable_report_is_logged_unavailable_and_retried(gate, tmp_path, capsys):
    """Exit 2, reviewer_unavailable for that iteration, and the next report
    path is the -retry file, not the next iteration's."""
    root, _ = gate
    assert run(root, "pass-start", "--pass", "correctness") == 0
    path = write_report(root, capsys, "correctness", [])
    path.write_text("no findings line\n")
    assert run(root, "findings", "--pass", "correctness") == 2
    last = state_of(root)["audit_trail"][-1]
    assert (last["event"], last["iteration"]) == ("reviewer_unavailable", 1)
    capsys.readouterr()
    assert run(root, "report-path", "--pass", "correctness") == 0
    assert Path(capsys.readouterr().out.strip()).name == "correctness-1-retry.md"


def test_a_missing_report_is_refused_without_an_event(gate):
    root, _ = gate
    assert run(root, "pass-start", "--pass", "correctness") == 0
    n = len(state_of(root)["audit_trail"])
    assert run(root, "findings", "--pass", "correctness") == 2
    assert len(state_of(root)["audit_trail"]) == n


def test_findings_saves_the_parse_beside_the_report(gate, capsys):
    root, _ = gate
    assert run(root, "pass-start", "--pass", "correctness") == 0
    path = write_report(root, capsys, "correctness", [finding()])
    assert run(root, "findings", "--pass", "correctness") == 0
    saved = json.loads(path.with_suffix(".json").read_text())
    want = r5_findings.parse_report(report([finding()]), "correctness")
    assert saved == want
    assert json.loads(path.with_suffix(".open.json").read_text()) == want["open_set"]


def test_the_second_review_is_parsed_against_the_first_open_set(gate, capsys):
    """A closure of a prior fingerprint is valid only with that prior: a
    reviewer closing the finding leaves an empty open set."""
    root, _ = gate
    assert run(root, "pass-start", "--pass", "correctness") == 0
    write_report(root, capsys, "correctness", [finding()])
    assert run(root, "findings", "--pass", "correctness") == 0
    fp = state_of(root)["audit_trail"][-1]["open_set"][0]["fingerprint"]
    write_report(root, capsys, "correctness", [finding(resolves=fp)])
    assert run(root, "findings", "--pass", "correctness") == 0
    last = state_of(root)["audit_trail"][-1]
    assert (last["iteration"], last["closures"], last["open_set"]) == (2, [fp], [])


def test_fixes_refuses_a_fingerprint_not_open(gate, capsys):
    root, _ = gate
    assert run(root, "pass-start", "--pass", "correctness") == 0
    write_report(root, capsys, "correctness", [finding()])
    assert run(root, "findings", "--pass", "correctness") == 0
    assert run(root, "fixes", "--pass", "correctness", "--status", "deadbeef=fixed") == 2


@pytest.mark.parametrize("status,actor", [
    ("{fp}=", None), ("={fp}", None), ("{fp}", None), ("{fp}=nope", None),
    ("{fp}=disputed", "{fp}=robot"), ("{fp}=disputed", "{fp}"),
])
def test_fixes_refuses_a_malformed_status_or_actor(gate, capsys, status, actor):
    """Against a real open set, so the refusal is the value check, not an
    unknown fingerprint."""
    root, _ = gate
    assert run(root, "pass-start", "--pass", "correctness") == 0
    write_report(root, capsys, "correctness", [finding()])
    assert run(root, "findings", "--pass", "correctness") == 0
    fp = state_of(root)["audit_trail"][-1]["open_set"][0]["fingerprint"]
    args = ["--status", status.format(fp=fp)]
    if actor:
        args += ["--actor", actor.format(fp=fp)]
    n = len(state_of(root)["audit_trail"])
    assert run(root, "fixes", "--pass", "correctness", *args) == 2
    assert len(state_of(root)["audit_trail"]) == n
    assert run(root, "fixes", "--pass", "correctness", "--status", f"{fp}=fixed") == 0


def test_a_disputed_finding_needs_its_actor(gate, capsys):
    root, _ = gate
    assert run(root, "pass-start", "--pass", "correctness") == 0
    write_report(root, capsys, "correctness", [finding()])
    assert run(root, "findings", "--pass", "correctness") == 0
    fp = state_of(root)["audit_trail"][-1]["open_set"][0]["fingerprint"]
    assert run(root, "fixes", "--pass", "correctness", "--status", f"{fp}=disputed") == 2
    assert run(root, "fixes", "--pass", "correctness", "--status", f"{fp}=disputed",
               "--actor", f"{fp}=human") == 0
    assert state_of(root)["audit_trail"][-1]["dispute_actors"] == {fp: "human"}


def _log(root: Path, event: dict) -> None:
    """Append a hand-logged event straight to the trail, bypassing the CLI."""
    st = state_of(root)
    st["audit_trail"].append({"ts": "2026-12-30T10:00:00Z", **event})
    (root / ".claude" / f"r5-active-{REPO}--{BEAD}.json").write_text(json.dumps(st))


def _reviewed(root: Path, capsys, *severities: str, name: str = "correctness") -> list:
    """Review 1 of the pass with one finding per severity; their
    fingerprints, in that order."""
    assert run(root, "pass-start", "--pass", name) == 0
    write_report(root, capsys, name, [finding(sev, f"claim {i}", lens=name.replace("-", "_"))
                                      for i, sev in enumerate(severities)])
    extra = ["--mutations", "4", "1"] if name == "provenance" else []
    assert run(root, "findings", "--pass", name, *extra) == 0
    return [f["fingerprint"] for f in state_of(root)["audit_trail"][-1]["open_set"]]


def _flag(repeat: bool, name: str, *values: str) -> list:
    """``name`` once with every value, or repeated with one each."""
    return [x for v in values for x in (name, v)] if repeat else [name, *values]


@pytest.mark.parametrize("repeat", [True, False])
def test_fixes_keeps_every_value_of_a_repeated_flag(gate, capsys, repeat):
    """One flag with several values and the flag repeated are the same call:
    argparse alone would keep only the last repeat (opensrm-1du41)."""
    root, _ = gate
    a, b, c = _reviewed(root, capsys, "IMPORTANT", "CRITICAL", "MINOR")
    assert run(root, "fixes", "--pass", "correctness",
               *_flag(repeat, "--status", f"{a}=disputed", f"{b}=disputed", f"{c}=fixed"),
               *_flag(repeat, "--actor", f"{a}=human", f"{b}=service"),
               *_flag(repeat, "--files", "a.py", "b.py")) == 0
    last = state_of(root)["audit_trail"][-1]
    assert last["statuses"] == {a: "disputed", b: "disputed", c: "fixed"}
    assert last["dispute_actors"] == {a: "human", b: "service"}
    assert last["files_changed"] == ["a.py", "b.py"]


@pytest.mark.parametrize("repeat", [True, False])
def test_pass_done_keeps_every_counter_of_a_repeated_flag(gate, tmp_path, capsys, repeat):
    root, _ = gate
    clean_pass(root, tmp_path, capsys, "correctness")
    clean_pass(root, tmp_path, capsys, "edge-cases")
    counters = {k: i + 1 for i, k in enumerate(r5_gate.PROVENANCE_KEYS)}
    clean_pass(root, tmp_path, capsys, "provenance",
               *_flag(repeat, "--provenance", *(f"{k}={v}" for k, v in counters.items())))
    assert state_of(root)["completed_passes"][-1]["provenance"] == {
        **counters, "checks_runnable": True}


@pytest.mark.parametrize("severity", ["CRITICAL", "IMPORTANT"])
def test_fixes_refuses_an_open_blocking_finding_with_no_status(gate, capsys, severity):
    root, _ = gate
    a, b, c = _reviewed(root, capsys, "IMPORTANT", severity, "MINOR")
    n = len(state_of(root)["audit_trail"])
    capsys.readouterr()
    assert run(root, "fixes", "--pass", "correctness", "--status", f"{a}=fixed", f"{c}=fixed") == 2
    err = capsys.readouterr().err
    assert b in err and a not in err and c not in err
    assert len(state_of(root)["audit_trail"]) == n
    assert run(root, "fixes", "--pass", "correctness", "--status", f"{c}=fixed") == 2
    err = capsys.readouterr().err
    assert a in err and b in err
    # The MINOR may go without one: the skill lets a fixer skip it.
    assert run(root, "fixes", "--pass", "correctness", "--status", f"{a}=fixed",
               f"{b}=could_not_fix") == 0


@pytest.mark.parametrize("name", ["edge-cases", "provenance"])
def test_every_blocking_pass_needs_its_statuses(gate, tmp_path, capsys, name):
    root, _ = gate
    clean_pass(root, tmp_path, capsys, "correctness")
    if name == "provenance":
        clean_pass(root, tmp_path, capsys, "edge-cases")
    a, b = _reviewed(root, capsys, "IMPORTANT", "CRITICAL", name=name)
    capsys.readouterr()
    assert run(root, "fixes", "--pass", name, "--status", f"{a}=fixed") == 2
    assert b in capsys.readouterr().err
    assert run(root, "fixes", "--pass", name, "--status", f"{a}=fixed", f"{b}=fixed") == 0


@pytest.mark.parametrize("status", ["fixed", "could_not_fix", "disputed", "fixed_in_passing"])
def test_any_status_answers_a_blocking_finding(gate, capsys, status):
    """The skill's four Step 5 statuses, in the call itself and for a later
    call of the same round."""
    root, _ = gate
    a, b = _reviewed(root, capsys, "IMPORTANT", "CRITICAL")
    actor = ["--actor", f"{a}=service"] if status == "disputed" else []
    assert run(root, "fixes", "--pass", "correctness", "--status", f"{a}={status}",
               f"{b}=could_not_fix", *actor) == 0
    assert run(root, "fixes", "--pass", "correctness", "--status", f"{b}=fixed") == 0
    assert state_of(root)["audit_trail"][-1]["statuses"] == {b: "fixed"}


def test_a_later_ruling_in_a_round_names_its_finding_alone(gate, tmp_path, capsys):
    """The skill's Step 5: a ruling that arrives later in the same fix round is
    a second fixes_applied with that status and actor, after the round's commit,
    tests and design question as in the archives. The next review starts a round of its own,
    where every blocking finding needs a status again."""
    root, repo = gate
    a, b = _reviewed(root, capsys, "IMPORTANT", "IMPORTANT")
    assert run(root, "fixes", "--pass", "correctness", "--status", f"{a}=fixed",
               f"{b}=could_not_fix") == 0
    assert run(root, "tests") == 0
    commit(repo, "a.py", "x = 3\n", f"r5(correctness): 1 finding · {BEAD}")
    assert run(root, "commit", "--checkout", str(repo)) == 0
    assert run(root, "tests", "--suite", "r5_provenance_checks", "--hits", "0") == 0
    _log(root, {"event": "design_question_raised", "finding": b, "status": "blocked"})
    assert run(root, "fixes", "--pass", "correctness", "--status", f"{b}=disputed",
               "--actor", f"{b}=human") == 0
    assert state_of(root)["audit_trail"][-1]["statuses"] == {b: "disputed"}
    # A third call names b again: a was answered two calls ago.
    assert run(root, "fixes", "--pass", "correctness", "--status", f"{b}=fixed") == 0
    # Review 2 raises only the first again and says nothing of the second: both
    # stay open (an unaccounted finding blocks), so both need a status.
    assert run(root, "dispatched", "--pass", "correctness", "--brief", brief(tmp_path)) == 0
    write_report(root, capsys, "correctness", [finding("IMPORTANT", "claim 0")])
    assert run(root, "findings", "--pass", "correctness") == 0
    last = state_of(root)["audit_trail"][-1]
    assert (last["unaccounted"], {f["fingerprint"] for f in last["open_set"]}) == ([b], {a, b})
    capsys.readouterr()
    for given, left in ((a, b), (b, a)):
        assert run(root, "fixes", "--pass", "correctness", "--status", f"{given}=fixed") == 2
        err = capsys.readouterr().err
        assert left in err and given not in err
    assert run(root, "fixes", "--pass", "correctness", "--status", f"{a}=fixed",
               f"{b}=fixed") == 0


def test_two_later_rulings_may_name_different_findings(gate, capsys):
    """The round's first call answered all three, two calls back."""
    root, _ = gate
    a, b, c = _reviewed(root, capsys, "IMPORTANT", "IMPORTANT", "IMPORTANT")
    assert run(root, "fixes", "--pass", "correctness", "--status", f"{a}=fixed",
               f"{b}=could_not_fix", f"{c}=could_not_fix") == 0
    for late in (b, c):
        assert run(root, "fixes", "--pass", "correctness", "--status", f"{late}=disputed",
                   "--actor", f"{late}=human") == 0


@pytest.mark.parametrize("event", [{}, {"statuses": None}])
def test_an_earlier_fixes_event_without_statuses_answers_nothing(gate, capsys, event):
    """No key is the shape hand-logged trails had before the CLI (archives to
    2026-12-17). `statuses: None` appears in no archive, but r5_state would
    accept it, so this checks that it is refused without a crash."""
    root, _ = gate
    a, b = _reviewed(root, capsys, "IMPORTANT", "IMPORTANT")
    _log(root, {"event": "fixes_applied", "pass": "correctness", "files_changed": ["a.py"],
                **event})
    capsys.readouterr()
    assert run(root, "fixes", "--pass", "correctness", "--status", f"{a}=fixed") == 2
    assert b in capsys.readouterr().err
    assert run(root, "fixes", "--pass", "correctness", "--status", f"{a}=fixed",
               f"{b}=fixed") == 0


@pytest.mark.parametrize("second", ["fixed", "could_not_fix"])
def test_a_finding_given_two_statuses_in_one_call_is_refused(gate, capsys, second):
    root, _ = gate
    (a,) = _reviewed(root, capsys, "IMPORTANT")
    n = len(state_of(root)["audit_trail"])
    capsys.readouterr()
    assert run(root, "fixes", "--pass", "correctness", "--status", f"{a}=fixed",
               "--status", f"{a}={second}") == 2
    assert "twice" in capsys.readouterr().err
    assert len(state_of(root)["audit_trail"]) == n


@pytest.mark.parametrize("second", ["human", "service"])
def test_a_finding_given_two_actors_in_one_call_is_refused(gate, capsys, second):
    root, _ = gate
    (a,) = _reviewed(root, capsys, "IMPORTANT")
    n = len(state_of(root)["audit_trail"])
    capsys.readouterr()
    assert run(root, "fixes", "--pass", "correctness", "--status", f"{a}=disputed",
               "--actor", f"{a}=human", "--actor", f"{a}={second}") == 2
    err = capsys.readouterr().err
    assert "--actor" in err and "twice" in err
    assert len(state_of(root)["audit_trail"]) == n


@pytest.mark.parametrize("first,again", [
    ("mutations_run=4", "mutations_run=5"), ("mutations_run=4", "mutations_run=4"),
    ("mutations_survived=0", "mutations_survived=0"),
    ("untraceable_fixtures=0", "untraceable_fixtures=1"),
])
def test_a_counter_given_twice_is_refused(gate, tmp_path, capsys, first, again):
    root, _ = gate
    clean_pass(root, tmp_path, capsys, "correctness")
    clean_pass(root, tmp_path, capsys, "edge-cases")
    assert run(root, "pass-start", "--pass", "provenance") == 0
    write_report(root, capsys, "provenance", [])
    assert run(root, "findings", "--pass", "provenance", "--mutations", "4", "0") == 0
    capsys.readouterr()
    assert run(root, "pass-done", "--pass", "provenance", "--provenance", first,
               "--provenance", again) == 2
    assert "twice" in capsys.readouterr().err
    assert state_of(root)["current_pass"] == "provenance"


def test_commit_refuses_a_dirty_checkout_and_a_logged_head(gate):
    root, repo = gate
    (repo / "a.py").write_text("dirty\n")
    assert run(root, "commit", "--checkout", str(repo)) == 2
    git(repo, "checkout", "-q", "a.py")
    assert run(root, "commit", "--checkout", str(repo)) == 0
    assert run(root, "commit", "--checkout", str(repo)) == 2


def test_pass_done_without_a_review_is_refused(gate):
    root, _ = gate
    assert run(root, "pass-start", "--pass", "correctness") == 0
    assert run(root, "pass-done", "--pass", "correctness") == 2


@pytest.mark.parametrize("severity", ["CRITICAL", "IMPORTANT"])
def test_pass_done_refuses_a_blocking_open_set(gate, capsys, severity):
    root, _ = gate
    assert run(root, "pass-start", "--pass", "correctness") == 0
    write_report(root, capsys, "correctness", [finding(severity)])
    assert run(root, "findings", "--pass", "correctness") == 0
    assert run(root, "pass-done", "--pass", "correctness") == 2


def test_pass_done_lets_an_open_minor_through(gate, capsys):
    root, _ = gate
    assert run(root, "pass-start", "--pass", "correctness") == 0
    write_report(root, capsys, "correctness", [finding("MINOR")])
    assert run(root, "findings", "--pass", "correctness") == 0
    assert run(root, "pass-done", "--pass", "correctness") == 0
    assert state_of(root)["current_pass"] is None


@pytest.mark.parametrize("counters", [[], ["mutations_run=x"], ["nope=1"], ["mutations_run"]])
def test_provenance_pass_done_needs_good_counters(gate, tmp_path, capsys, counters):
    root, _ = gate
    clean_pass(root, tmp_path, capsys, "correctness")
    clean_pass(root, tmp_path, capsys, "edge-cases")
    assert run(root, "pass-start", "--pass", "provenance") == 0
    write_report(root, capsys, "provenance", [])
    assert run(root, "findings", "--pass", "provenance") == 0
    args = ["--provenance", *counters] if counters else []
    assert run(root, "pass-done", "--pass", "provenance", *args) == 2


def test_advisory_takes_only_an_advisory_pass_once(gate, tmp_path, capsys):
    """A blocking pass is refused even with its report in place."""
    root, _ = gate
    write_report(root, capsys, "correctness", [])
    n = len(state_of(root)["audit_trail"])
    assert run(root, "advisory", "--pass", "correctness", "--verdict", "PASS") == 2
    assert len(state_of(root)["audit_trail"]) == n
    write_report(root, capsys, "clarity", [finding("MINOR", lens="clarity")])
    assert run(root, "advisory", "--pass", "clarity", "--verdict", "PASS") == 0
    st = state_of(root)
    counts = {"critical": 0, "important": 0, "minor": 1}
    assert st["advisory_results"] == [{"pass": "clarity", "verdict": "PASS", "counts": counts}]
    assert st["audit_trail"][-1]["counts"] == counts
    assert run(root, "advisory", "--pass", "clarity", "--verdict", "PASS") == 2


def test_an_unparsable_advisory_report_is_logged_unavailable(gate, capsys):
    root, _ = gate
    write_report(root, capsys, "excellence", []).write_text("no findings line\n")
    assert run(root, "advisory", "--pass", "excellence", "--verdict", "PASS", "--tokens",
               "70") == 2
    last = state_of(root)["audit_trail"][-1]
    assert (last["event"], last["pass"], last["tokens_total"]) == (
        "reviewer_unavailable", "excellence", 70)
    assert state_of(root)["advisory_results"] == []


@pytest.mark.parametrize("verdict,findings,escalates", [
    ("NEEDS WORK", [], True),
    ("PASS", [finding("CRITICAL", lens="excellence")], True),
    ("SHIP IT", [finding("MINOR", lens="excellence")], False),
])
def test_advisory_says_when_to_escalate(gate, capsys, verdict, findings, escalates):
    root, _ = gate
    write_report(root, capsys, "excellence", findings)
    capsys.readouterr()
    assert run(root, "advisory", "--pass", "excellence", "--verdict", verdict) == 0
    assert ("ESCALATE: settle it before pass 1" in capsys.readouterr().out) is escalates


def test_verdict_refuses_a_dirty_tree_and_a_pass_in_flight(gate, tmp_path, capsys):
    root, repo = gate
    for name in ("correctness", "edge-cases"):
        clean_pass(root, tmp_path, capsys, name)
    clean_pass(root, tmp_path, capsys, "provenance", "--provenance", "mutations_run=1")
    (repo / "a.py").write_text("dirty\n")
    assert run(root, "verdict", "--checkout", str(repo)) == 2
    git(repo, "checkout", "-q", "a.py")
    path = root / ".claude" / f"r5-active-{REPO}--{BEAD}.json"
    st = json.loads(path.read_text())
    path.write_text(json.dumps(dict(st, current_pass="correctness")))  # set by hand
    assert run(root, "verdict", "--checkout", str(repo)) == 2
    path.write_text(json.dumps(st))
    assert run(root, "verdict", "--checkout", str(repo)) == 0


def test_verdict_refuses_when_the_record_would_not_build(gate, tmp_path, capsys):
    """The trial build runs before verdict_recorded is written: a gate with a
    blocking pass never completed is refused and logs nothing (lesson rj4p)."""
    root, repo = gate
    assert run(root, "pass-start", "--pass", "correctness") == 0
    write_report(root, capsys, "correctness", [])
    assert run(root, "findings", "--pass", "correctness") == 0
    n = len(state_of(root)["audit_trail"])
    assert run(root, "verdict", "--checkout", str(repo)) == 2
    assert len(state_of(root)["audit_trail"]) == n


def test_verdict_pins_the_gate_folders_inputs(gate, tmp_path, capsys):
    root, repo = gate
    folder = tmp_path / "folder"
    folder.mkdir()
    pins = {"nthlayer-common": "c" * 40}
    (folder / "inputs.json").write_text(json.dumps({"inputs": pins}))
    path = root / ".claude" / f"r5-active-{REPO}--{BEAD}.json"
    st = json.loads(path.read_text())
    st["gate_folder"] = str(folder)
    st["audit_trail"][0]["pinned_inputs"] = pins
    path.write_text(json.dumps(st))
    for name in ("correctness", "edge-cases"):
        clean_pass(root, tmp_path, capsys, name)
    clean_pass(root, tmp_path, capsys, "provenance", "--provenance", "mutations_run=1")
    assert run(root, "verdict", "--checkout", str(repo)) == 0
    assert state_of(root)["audit_trail"][-1]["pinned_inputs"] == pins


def test_close_needs_a_verdict(gate):
    root, _ = gate
    assert run(root, "close", "--reason", "x") == 2


def test_verdict_refuses_until_every_blocking_pass_completes(gate, tmp_path, capsys):
    """Round 0 alone, or two of three passes, is not a CLEAN gate."""
    root, repo = gate
    assert run(root, "verdict", "--checkout", str(repo)) == 2
    for name in ("correctness", "edge-cases"):
        clean_pass(root, tmp_path, capsys, name)
    assert run(root, "verdict", "--checkout", str(repo)) == 2
    assert not any(e["event"] == "verdict_recorded" for e in state_of(root)["audit_trail"])


def test_pass_done_needs_tests_after_the_last_commit(gate, tmp_path, capsys):
    root, repo = gate
    assert run(root, "pass-start", "--pass", "correctness") == 0
    write_report(root, capsys, "correctness", [])
    assert run(root, "findings", "--pass", "correctness") == 0
    assert run(root, "tests") == 0
    commit(repo, "a.py", "x = 4\n", f"r5(correctness): tidy · {BEAD}")
    assert run(root, "commit", "--checkout", str(repo)) == 0
    assert run(root, "pass-done", "--pass", "correctness") == 2
    assert run(root, "tests") == 0
    assert run(root, "pass-done", "--pass", "correctness") == 0


def verdict_gate(root: Path, repo: Path, tmp_path: Path, capsys) -> None:
    for name in ("correctness", "edge-cases"):
        clean_pass(root, tmp_path, capsys, name)
    clean_pass(root, tmp_path, capsys, "provenance", "--provenance", "mutations_run=1")
    assert run(root, "verdict", "--checkout", str(repo)) == 0


@pytest.mark.parametrize("args", [
    ("commit", "--checkout", "{repo}"), ("tests",), ("pass-start", "--pass", "correctness"),
    ("dispatched", "--pass", "clarity", "--brief", "{brief}"),
    ("unavailable", "--pass", "clarity", "--reason", "stall"),
    ("advisory", "--pass", "clarity", "--verdict", "PASS"),
    ("verdict", "--checkout", "{repo}"),
])
def test_nothing_but_close_follows_the_verdict(gate, tmp_path, capsys, args):
    """r5_record refuses any round after the verdict, so a fold-in commit
    logged after it would leave a trail no record builds from (round_after_verdict)."""
    root, repo = gate
    verdict_gate(root, repo, tmp_path, capsys)
    commit(repo, "a.py", "x = 9\n", f"fold-in · {BEAD}")
    write_report(root, capsys, "clarity", [])
    n = len(state_of(root)["audit_trail"])
    argv = [a.format(repo=repo, brief=brief(tmp_path)) for a in args]
    assert run(root, *argv) == 2
    assert len(state_of(root)["audit_trail"]) == n
    assert run(root, "close", "--reason", "clean") == 0
    st = state_of(root)
    assert r5_record.validate(r5_record.build(st))["valid"]


def test_close_runs_once(gate, tmp_path, capsys):
    root, repo = gate
    verdict_gate(root, repo, tmp_path, capsys)
    assert run(root, "close", "--reason", "clean") == 0
    assert run(root, "close", "--reason", "again") == 2


def test_close_refuses_a_trail_whose_record_would_not_build(gate, tmp_path, capsys):
    """A round written after the verdict by hand: close trial-builds and refuses."""
    root, repo = gate
    verdict_gate(root, repo, tmp_path, capsys)
    path = root / ".claude" / f"r5-active-{REPO}--{BEAD}.json"
    st = json.loads(path.read_text())
    st["audit_trail"].append({"ts": "2026-12-22T11:00:00Z", "event": "commit_made",
                              "sha": "d" * 40, "repo": REPO})
    path.write_text(json.dumps(st))
    assert run(root, "close", "--reason", "clean") == 2
    assert state_of(root)["status"] == "in_progress"


def test_each_retry_of_one_review_gets_its_own_report(gate, capsys):
    """A second UNAVAILABLE for one review does not overwrite the first
    retry's report, and says the pass is not clean."""
    root, _ = gate
    assert run(root, "pass-start", "--pass", "correctness") == 0
    names = []
    for _ in range(2):
        path = write_report(root, capsys, "correctness", [])
        path.write_text("no findings line\n")
        names.append(path.name)
        capsys.readouterr()
        assert run(root, "findings", "--pass", "correctness") == 2
    assert names == ["correctness-1.md", "correctness-1-retry.md"]
    assert "NOT clean" in capsys.readouterr().err


def test_a_review_unavailable_twice_takes_no_third_report(gate, tmp_path, capsys):
    """The pass is not clean: no third dispatch, and a valid third report is
    not parsed in place of the two that failed."""
    root, _ = gate
    assert run(root, "pass-start", "--pass", "correctness") == 0
    for _ in range(2):
        path = write_report(root, capsys, "correctness", [])
        path.write_text("no findings line\n")
        assert run(root, "findings", "--pass", "correctness") == 2
    write_report(root, capsys, "correctness", [])
    n = len(state_of(root)["audit_trail"])
    assert run(root, "dispatched", "--pass", "correctness", "--brief", brief(tmp_path)) == 2
    assert run(root, "findings", "--pass", "correctness") == 2
    assert run(root, "pass-done", "--pass", "correctness") == 2
    assert len(state_of(root)["audit_trail"]) == n


def test_pass_done_without_pass_started_is_refused(gate, tmp_path, capsys):
    """A state whose current_pass was set by hand, with no pass_started."""
    root, _ = gate
    path = root / ".claude" / f"r5-active-{REPO}--{BEAD}.json"
    st = json.loads(path.read_text())
    st["current_pass"] = "correctness"
    path.write_text(json.dumps(st))
    write_report(root, capsys, "correctness", [])
    assert run(root, "findings", "--pass", "correctness") == 0
    assert run(root, "pass-done", "--pass", "correctness") == 2


def test_a_report_that_is_not_utf8_is_unavailable(gate, capsys):
    root, _ = gate
    assert run(root, "pass-start", "--pass", "correctness") == 0
    path = write_report(root, capsys, "correctness", [])
    path.write_bytes(b"\xff\xfe bad\nR5-FINDINGS: []\n")
    assert run(root, "findings", "--pass", "correctness") == 2
    assert state_of(root)["audit_trail"][-1]["event"] == "reviewer_unavailable"


def test_a_brief_that_is_not_utf8_is_refused(gate, tmp_path):
    root, _ = gate
    assert run(root, "pass-start", "--pass", "correctness") == 0
    bad = tmp_path / "bad.md"
    bad.write_bytes(b"\xff\xfe")
    assert run(root, "dispatched", "--pass", "correctness", "--brief", str(bad)) == 2


@pytest.mark.parametrize("broken", ["build", "validate", "check"])
def test_verdict_logs_nothing_when_the_trial_record_fails(gate, tmp_path, capsys,
                                                          monkeypatch, broken):
    """Every blocking pass is complete, so only the trial build, validation or
    check stands between the trail and a verdict no record holds (lesson rj4p)."""
    root, repo = gate
    for name in ("correctness", "edge-cases"):
        clean_pass(root, tmp_path, capsys, name)
    clean_pass(root, tmp_path, capsys, "provenance", "--provenance", "mutations_run=1")

    def refuse(*_a, **_k):
        raise r5_record.BuildRefused("round_after_verdict", "synthetic")
    fake = {"build": refuse,
            "validate": lambda record: {"valid": False, "errors": ["synthetic"]},
            "check": lambda record, tree: {"ok": False, "reason": "not_clean", "detail": ""}}
    monkeypatch.setattr(r5_gate.r5_record, broken, fake[broken])
    n = len(state_of(root)["audit_trail"])
    assert run(root, "verdict", "--checkout", str(repo)) == 2
    assert len(state_of(root)["audit_trail"]) == n


@pytest.mark.parametrize("cmd", ["findings", "fixes", "pass-done"])
def test_a_transition_for_a_pass_not_in_flight_is_refused(gate, tmp_path, capsys, cmd):
    """correctness completed with a MINOR still open, and edge-cases is in
    flight: correctness has a report, an open set and a pass_started, so only
    the current-pass guard refuses a late transition for it."""
    root, _ = gate
    assert run(root, "pass-start", "--pass", "correctness") == 0
    write_report(root, capsys, "correctness", [finding("MINOR")])
    assert run(root, "findings", "--pass", "correctness") == 0
    fp = state_of(root)["audit_trail"][-1]["open_set"][0]["fingerprint"]
    assert run(root, "pass-done", "--pass", "correctness") == 0
    assert run(root, "pass-start", "--pass", "edge-cases") == 0
    write_report(root, capsys, "correctness", [finding("MINOR", resolves=fp)])
    extra = {"findings": [], "fixes": ["--status", f"{fp}=fixed"], "pass-done": []}[cmd]
    n = len(state_of(root)["audit_trail"])
    assert run(root, cmd, "--pass", "correctness", *extra) == 2
    assert len(state_of(root)["audit_trail"]) == n


def test_unavailable_is_keyed_to_the_review_in_flight(gate, tmp_path, capsys):
    """A stall logged for review 1 sends its report to -retry; once review 1
    is answered, review 2's path is plain again."""
    root, _ = gate
    assert run(root, "pass-start", "--pass", "correctness") == 0
    assert run(root, "dispatched", "--pass", "correctness", "--brief", brief(tmp_path)) == 0
    assert run(root, "unavailable", "--pass", "correctness", "--reason", "stall") == 0
    last = state_of(root)["audit_trail"][-1]
    assert (last["event"], last["iteration"], last["reason"]) == (
        "reviewer_unavailable", 1, "stall")
    path = write_report(root, capsys, "correctness", [finding()])
    assert path.name == "correctness-1-retry.md"
    assert run(root, "findings", "--pass", "correctness") == 0
    assert state_of(root)["audit_trail"][-1]["iteration"] == 1
    capsys.readouterr()
    assert run(root, "report-path", "--pass", "correctness") == 0
    assert Path(capsys.readouterr().out.strip()).name == "correctness-2.md"


@pytest.mark.parametrize("floor,unproven", [(None, True), ("cited", False)])
def test_findings_judge_proof_against_the_states_floor(gate, capsys, floor, unproven):
    """A cited IMPORTANT is UNPROVEN under the default floor (script) and not
    under a state whose floor is cited."""
    root, _ = gate
    if floor:
        path = root / ".claude" / f"r5-active-{REPO}--{BEAD}.json"
        path.write_text(json.dumps(dict(json.loads(path.read_text()),
                                        verification_floor=floor)))
    assert run(root, "pass-start", "--pass", "correctness") == 0
    write_report(root, capsys, "correctness", [finding(level="cited")])
    assert run(root, "findings", "--pass", "correctness") == 0
    assert bool(state_of(root)["audit_trail"][-1]["unproven"]) is unproven


# ------------------------------------------------- repins (opensrm-d7ky.12)
# gate-folders.md "Recording a repin". inputs.json is written by eco_gate's own
# writer, as `eco-gate.sh repin` does after it moves the worktree.
PINS = {"nthlayer-common": "c" * 40, "opensrm": "d" * 40}
MOVED = dict(PINS, **{"nthlayer-common": "f" * 40})


def results(tmp_path: Path, exit_: int = 0, **changed) -> str:
    """The measured results round0-rerun takes: round 0's fields but the ones
    the tool fills in itself."""
    event = round0("0" * 40)
    out = {k: event[k] for k in ("started", "steps", "checks", "findings")}
    out["started"] = r5_gate.now()
    out["steps"] = [dict(out["steps"][0], exit=exit_)]
    out.update(changed)
    path = tmp_path / "results.json"
    path.write_text(json.dumps(out))
    return str(path)


def pin(folder: Path, inputs) -> None:
    """inputs.json as eco-gate's repin leaves it (_repin_locked): each member
    that moved has its history entry. Malformed inputs are written as given."""
    path = folder / "inputs.json"
    data = json.loads(path.read_text()) if path.exists() else {"inputs": inputs, "history": []}
    if isinstance(inputs, dict):
        data["history"] += [{"at": eco_gate.now(), "member": m, "from": data["inputs"].get(m),
                             "to": inputs[m]}
                            for m in inputs if inputs[m] != data["inputs"].get(m)]
    eco_gate.write_inputs(folder, dict(data, inputs=inputs))


@pytest.fixture
def clock(monkeypatch):
    """The tools stamp whole seconds. Each stamp here is a second after the one
    before, as in a gate, where a review and a round 0 take minutes."""
    last = [datetime.datetime.now(r5_gate.UTC).replace(microsecond=0)]

    def tick() -> str:
        real = datetime.datetime.now(r5_gate.UTC).replace(microsecond=0)
        last[0] = max(real, last[0] + datetime.timedelta(seconds=1))
        return last[0].strftime("%Y-%m-%dT%H:%M:%SZ")

    monkeypatch.setattr(r5_gate, "now", tick)
    monkeypatch.setattr(eco_gate, "now", tick)


@pytest.fixture
def folder_gate(gate, tmp_path, clock):
    """The started gate, run in a folder whose inputs round 0 named."""
    root, repo = gate
    folder = tmp_path / "gates"
    folder.mkdir()
    pin(folder, PINS)
    path = root / ".claude" / f"r5-active-{REPO}--{BEAD}.json"
    st = json.loads(path.read_text())
    st["gate_folder"] = str(folder)
    st["audit_trail"][0]["pinned_inputs"] = PINS
    path.write_text(json.dumps(st))
    return root, repo, folder


def rerun(root: Path, repo: Path, file: str) -> int:
    return run(root, "round0-rerun", "--checkout", str(repo), "--results", file)


def test_a_gate_with_a_repin_ends_clean_on_the_moved_inputs(folder_gate, tmp_path, capsys):
    """The whole flow: a pass, a repin, round 0 again, the other passes, and
    a verdict that names the moved inputs."""
    root, repo, folder = folder_gate
    clean_pass(root, tmp_path, capsys, "correctness")
    pin(folder, MOVED)
    assert run(root, "repinned") == 0
    assert rerun(root, repo, results(tmp_path)) == 0
    moved, again = state_of(root)["audit_trail"][-2:]
    assert {k: v for k, v in moved.items() if k != "ts"} == {
        "event": "input_repinned", "member": "nthlayer-common", "from": "c" * 40, "to": "f" * 40}
    assert (again["event"], again["head"], again["pinned_inputs"], again["verdict"]) == (
        "round0_rerun", git(repo, "rev-parse", "HEAD"), MOVED, "ok")
    clean_pass(root, tmp_path, capsys, "edge-cases")
    clean_pass(root, tmp_path, capsys, "provenance", "--provenance", "mutations_run=4",
               "mutations_survived=0")
    assert run(root, "verdict", "--checkout", str(repo)) == 0
    assert run(root, "close", "--reason", "clean") == 0
    record = r5_record.build(state_of(root))
    assert record["verdict"]["pinned_inputs"] == MOVED
    assert r5_record.validate(record)["valid"], r5_record.validate(record)


def test_two_moved_inputs_are_one_event_each(folder_gate, capsys):
    root, _, folder = folder_gate
    pin(folder, {"nthlayer-common": "1" * 40, "opensrm": "2" * 40})
    capsys.readouterr()
    assert run(root, "repinned") == 0
    said = capsys.readouterr().out.splitlines()
    assert [line.split()[0] for line in said[:-1]] == ["nthlayer-common", "opensrm"], said
    assert [(e["member"], e["to"]) for e in state_of(root)["audit_trail"][-2:]] == [
        ("nthlayer-common", "1" * 40), ("opensrm", "2" * 40)]


def refused(root: Path, *args: str) -> None:
    """The command exits 2 and leaves the state as it was."""
    before = state_of(root)
    assert run(root, *args) == 2
    assert state_of(root) == before


@pytest.mark.parametrize("inputs", [
    PINS, dict(MOVED, nthlayer="a" * 40), {"nthlayer-common": "f" * 40},
    dict(PINS, opensrm="d" * 39), {}, None, ["opensrm"],
])
def test_repinned_logs_only_a_moved_member(folder_gate, inputs):
    root, _, folder = folder_gate
    pin(folder, inputs)
    refused(root, "repinned")


def test_a_folder_with_no_inputs_file_is_refused(folder_gate, tmp_path):
    root, repo, folder = folder_gate
    assert run(root, "pass-start", "--pass", "correctness") == 0
    (folder / "inputs.json").unlink()
    refused(root, "repinned")
    refused(root, "dispatched", "--pass", "correctness", "--brief", brief(tmp_path))
    refused(root, "round0-rerun", "--checkout", str(repo), "--results", results(tmp_path))


def test_repinned_needs_a_gate_folder_and_a_round_0_that_named_its_inputs(gate, tmp_path):
    root, _ = gate
    refused(root, "repinned")
    path = root / ".claude" / f"r5-active-{REPO}--{BEAD}.json"
    pin(tmp_path, MOVED)
    path.write_text(json.dumps(dict(state_of(root), gate_folder=str(tmp_path))))
    refused(root, "repinned")


def test_no_reviewer_is_dispatched_until_the_moved_inputs_pass_round_0(folder_gate, tmp_path):
    root, repo, folder = folder_gate
    assert run(root, "pass-start", "--pass", "correctness") == 0
    dispatch = ("dispatched", "--pass", "correctness", "--brief", brief(tmp_path))
    pin(folder, MOVED)
    refused(root, *dispatch)  # moved, not logged
    assert run(root, "repinned") == 0
    refused(root, *dispatch)  # logged, round 0 not run
    assert rerun(root, repo, results(tmp_path, exit_=1)) == 2
    red = state_of(root)["audit_trail"][-1]
    assert (red["event"], red["verdict"]) == ("round0_rerun", "PREFLIGHT_FAILED")
    refused(root, *dispatch)  # round 0 red
    assert rerun(root, repo, results(tmp_path)) == 0
    assert run(root, *dispatch) == 0


def test_an_input_does_not_move_while_a_reviewer_runs(folder_gate, tmp_path):
    root, _, folder = folder_gate
    assert run(root, "pass-start", "--pass", "correctness") == 0
    assert run(root, "dispatched", "--pass", "correctness", "--brief", brief(tmp_path)) == 0
    pin(folder, MOVED)
    refused(root, "repinned")


def test_round0_rerun_refuses_with_no_repin_logged(folder_gate, tmp_path):
    root, repo, folder = folder_gate
    args = ("round0-rerun", "--checkout", str(repo), "--results", results(tmp_path))
    refused(root, *args)
    pin(folder, MOVED)
    refused(root, *args)


@pytest.mark.parametrize("changed", [
    {"steps": []}, {"checks": None}, {"findings": None}, {"extra": 1}, {"verdict": "ok"},
    {"head": "a" * 40},
])
def test_round0_rerun_refuses_results_it_cannot_read(folder_gate, tmp_path, changed):
    root, repo, folder = folder_gate
    pin(folder, MOVED)
    assert run(root, "repinned") == 0
    refused(root, "round0-rerun", "--checkout", str(repo), "--results",
            results(tmp_path, **changed))


@pytest.mark.parametrize("text", [None, "{", "[]", "{}",
                                  '["started", "steps", "checks", "findings"]'])
def test_round0_rerun_refuses_a_file_that_holds_no_results(folder_gate, tmp_path, text):
    root, repo, folder = folder_gate
    pin(folder, MOVED)
    assert run(root, "repinned") == 0
    file = tmp_path / "other.json"
    if text is not None:
        file.write_text(text)
    refused(root, "round0-rerun", "--checkout", str(repo), "--results", str(file))


@pytest.mark.parametrize("name", ["a.py", "conftest.py"])  # tracked, untracked
def test_round0_rerun_refuses_a_dirty_checkout(folder_gate, tmp_path, name):
    root, repo, folder = folder_gate
    pin(folder, MOVED)
    assert run(root, "repinned") == 0
    (repo / name).write_text("dirty\n")
    refused(root, "round0-rerun", "--checkout", str(repo), "--results", results(tmp_path))


@pytest.mark.parametrize("red_first", [False, True])
def test_a_repin_with_a_commit_before_the_first_review_ends_clean(folder_gate, tmp_path, capsys,
                                                                  red_first):
    """The skill's own order: a floor bump committed first, or a red re-run
    fixed, committed and run again."""
    root, repo, folder = folder_gate
    pin(folder, MOVED)
    if red_first:
        assert run(root, "repinned") == 0
        assert rerun(root, repo, results(tmp_path, exit_=1)) == 2
    commit(repo, "a.py", "x = 3\n", f"fix: raise the floor · {BEAD}")
    if not red_first:
        assert run(root, "repinned") == 0
    refused(root, "round0-rerun", "--checkout", str(repo), "--results", results(tmp_path))
    assert run(root, "commit", "--checkout", str(repo)) == 0
    assert rerun(root, repo, results(tmp_path)) == 0
    clean_pass(root, tmp_path, capsys, "correctness")
    clean_pass(root, tmp_path, capsys, "edge-cases")
    clean_pass(root, tmp_path, capsys, "provenance", "--provenance", "mutations_run=4",
               "mutations_survived=0")
    assert run(root, "verdict", "--checkout", str(repo)) == 0


def test_round0_rerun_refuses_another_repository(folder_gate, tmp_path):
    root, _, folder = folder_gate
    other = tmp_path / "other"
    other.mkdir()
    git(other, "init", "-q")
    git(other, "config", "user.email", "t@example.invalid")
    git(other, "config", "user.name", "t")
    commit(other, "b.py", "y = 1\n", "unrelated")
    pin(folder, MOVED)
    assert run(root, "repinned") == 0
    refused(root, "round0-rerun", "--checkout", str(other), "--results", results(tmp_path))


@pytest.mark.parametrize("name,command", [
    ("correctness", ("findings",)), ("clarity", ("advisory", "--verdict", "PASS"))])
def test_a_report_from_before_an_input_moved_is_not_taken(folder_gate, tmp_path, capsys, name,
                                                          command):
    root, repo, folder = folder_gate
    if name == "correctness":
        assert run(root, "pass-start", "--pass", name) == 0
    dispatch = ("dispatched", "--pass", name, "--brief", brief(tmp_path))
    assert run(root, *dispatch) == 0
    write_report(root, capsys, name, [])
    pin(folder, MOVED)
    take = (command[0], "--pass", name, *command[1:], "--tokens", "70")
    capsys.readouterr()
    assert run(root, *take) == 2
    assert "log it with repinned" in capsys.readouterr().err
    last = state_of(root)["audit_trail"][-1]
    assert (last["event"], last["pass"], last["iteration"], last["tokens_total"]) == (
        "reviewer_unavailable", name, 1, 70)
    assert "moved" in last["reason"]
    assert run(root, "repinned") == 0
    assert rerun(root, repo, results(tmp_path)) == 0
    assert run(root, *dispatch) == 0
    assert write_report(root, capsys, name, []).name == f"{name}-1-retry.md"
    assert run(root, *take) == 0


@pytest.mark.parametrize("name,command", [
    ("correctness", ("findings",)), ("clarity", ("advisory", "--verdict", "PASS"))])
@pytest.mark.parametrize("logged", [False, True])
def test_a_review_whose_dispatch_was_refused_is_not_taken(folder_gate, tmp_path, capsys, name,
                                                          command, logged):
    """`dispatched` runs after the launch, so the refused review still reports."""
    root, repo, folder = folder_gate
    if name == "correctness":
        assert run(root, "pass-start", "--pass", name) == 0
    pin(folder, MOVED)
    if logged:
        assert run(root, "repinned") == 0
    dispatch = ("dispatched", "--pass", name, "--brief", brief(tmp_path))
    take = (command[0], "--pass", name, *command[1:])
    refused(root, *dispatch)
    # Unreadable or not: there is no dispatched review for it to answer.
    write_report(root, capsys, name, []).write_text("no findings line\n")
    refused(root, *take)
    write_report(root, capsys, name, [])
    refused(root, *take)
    if not logged:
        assert run(root, "repinned") == 0
    assert rerun(root, repo, results(tmp_path)) == 0
    refused(root, *take)  # a green re-run does not verify the review before it
    assert run(root, *dispatch) == 0
    assert run(root, *take) == 0


def test_a_second_report_needs_its_own_dispatch_after_a_repin(folder_gate, tmp_path, capsys):
    root, repo, folder = folder_gate
    pin(folder, MOVED)
    assert run(root, "repinned") == 0
    assert rerun(root, repo, results(tmp_path)) == 0
    assert run(root, "pass-start", "--pass", "correctness") == 0
    dispatch = ("dispatched", "--pass", "correctness", "--brief", brief(tmp_path))
    assert run(root, *dispatch) == 0
    write_report(root, capsys, "correctness", []).write_text("no findings line\n")
    assert run(root, "findings", "--pass", "correctness") == 2
    write_report(root, capsys, "correctness", [])
    refused(root, "findings", "--pass", "correctness")
    assert run(root, *dispatch) == 0
    assert run(root, "findings", "--pass", "correctness") == 0
    write_report(root, capsys, "correctness", [])
    refused(root, "findings", "--pass", "correctness")


def test_an_input_moved_under_a_retry_makes_the_pass_not_clean(folder_gate, tmp_path, capsys):
    """The second UNAVAILABLE of one review: surface it, no third dispatch."""
    root, _, folder = folder_gate
    assert run(root, "pass-start", "--pass", "correctness") == 0
    dispatch = ("dispatched", "--pass", "correctness", "--brief", brief(tmp_path))
    assert run(root, *dispatch) == 0
    write_report(root, capsys, "correctness", []).write_text("no findings line\n")
    assert run(root, "findings", "--pass", "correctness") == 2
    assert run(root, *dispatch) == 0
    write_report(root, capsys, "correctness", [])
    pin(folder, MOVED)
    capsys.readouterr()
    assert run(root, "findings", "--pass", "correctness") == 2
    said = capsys.readouterr().err
    assert "surface it" in said and "round0-rerun" not in said
    assert len([e for e in state_of(root)["audit_trail"]
                if e["event"] == "reviewer_unavailable"]) == 2


@pytest.mark.parametrize("events,want", [
    ([], False),
    ([("reviewer_dispatched", "clarity")], True),
    # other events, and other passes' reviews, do not answer it
    ([("reviewer_dispatched", "clarity"), ("tests_passed", None)], True),
    ([("reviewer_dispatched", "clarity"), ("pass_started", "clarity")], True),
    ([("reviewer_dispatched", "clarity"), ("findings_received", "correctness")], True),
    ([("reviewer_dispatched", "correctness")], False),
    ([("reviewer_dispatched", "clarity"), ("reviewer_unavailable", "clarity")], False),
    ([("reviewer_dispatched", "clarity"), ("advisory_pass_completed", "clarity")], False),
    ([("reviewer_dispatched", "clarity"), ("findings_received", "clarity"),
      ("reviewer_dispatched", "clarity")], True),
])
def test_in_flight_reads_only_this_pass_s_reviews(events, want):
    g = r5_gate.Gate.__new__(r5_gate.Gate)
    g.state = {"audit_trail": [dict({"event": e}, **({"pass": p} if p else {}))
                               for e, p in events]}
    assert (g.in_flight("clarity") is not None) is want


def test_round0_rerun_refuses_results_from_before_the_repin(folder_gate, tmp_path):
    """The first round 0's file has the same fields."""
    root, repo, folder = folder_gate
    pin(folder, MOVED)
    assert run(root, "repinned") == 0
    old = results(tmp_path, started=round0("0" * 40)["started"])
    refused(root, "round0-rerun", "--checkout", str(repo), "--results", old)
    assert rerun(root, repo, results(tmp_path)) == 0


@pytest.mark.parametrize("name", ["correctness", "clarity"])
def test_a_commit_is_not_logged_while_a_reviewer_is_out(folder_gate, tmp_path, capsys, name):
    """It would move no head, and a repin after it could never be verified."""
    root, repo, folder = folder_gate
    if name == "correctness":
        assert run(root, "pass-start", "--pass", name) == 0
    assert run(root, "dispatched", "--pass", name, "--brief", brief(tmp_path)) == 0
    commit(repo, "a.py", "x = 3\n", f"fix: raise the floor · {BEAD}")
    refused(root, "commit", "--checkout", str(repo))
    write_report(root, capsys, name, [])
    take = ("findings",) if name == "correctness" else ("advisory", "--verdict", "PASS")
    assert run(root, take[0], "--pass", name, *take[1:]) == 0
    assert run(root, "commit", "--checkout", str(repo)) == 0
    pin(folder, MOVED)
    assert run(root, "repinned") == 0
    assert rerun(root, repo, results(tmp_path)) == 0


@pytest.mark.parametrize("before,after,taken", [
    ([MOVED, PINS], [], True), ([], [MOVED, PINS], False),
    ([MOVED, PINS], [MOVED, PINS], False),
])
def test_an_input_moved_and_moved_back_under_a_reviewer_is_seen(folder_gate, tmp_path, capsys,
                                                                before, after, taken):
    root, _, folder = folder_gate
    assert run(root, "pass-start", "--pass", "correctness") == 0
    dispatch = ("dispatched", "--pass", "correctness", "--brief", brief(tmp_path))
    for inputs in before:
        pin(folder, inputs)
    assert run(root, *dispatch) == 0
    write_report(root, capsys, "correctness", [])
    for inputs in after:
        pin(folder, inputs)
    capsys.readouterr()
    assert run(root, "findings", "--pass", "correctness") == (0 if taken else 2)
    if not taken:
        assert state_of(root)["audit_trail"][-1]["event"] == "reviewer_unavailable"
        # the inputs are round 0's again, so there is no repin to log
        assert "repinned" not in capsys.readouterr().err
        assert run(root, *dispatch) == 0


def test_a_move_in_the_second_of_the_dispatch_counts(folder_gate, tmp_path, capsys):
    root, _, folder = folder_gate
    assert run(root, "pass-start", "--pass", "correctness") == 0
    assert run(root, "dispatched", "--pass", "correctness", "--brief", brief(tmp_path)) == 0
    write_report(root, capsys, "correctness", [])
    entry = {"at": state_of(root)["audit_trail"][-1]["ts"], "member": "nthlayer-common",
             "from": MOVED["nthlayer-common"], "to": PINS["nthlayer-common"]}
    eco_gate.write_inputs(folder, {"inputs": PINS, "history": [entry]})
    assert run(root, "findings", "--pass", "correctness") == 2


@pytest.mark.parametrize("history", [[{"at": "soon"}], [{}], ["x"], 5])
def test_an_unreadable_repin_history_is_refused(folder_gate, tmp_path, capsys, history):
    root, _, folder = folder_gate
    assert run(root, "pass-start", "--pass", "correctness") == 0
    assert run(root, "dispatched", "--pass", "correctness", "--brief", brief(tmp_path)) == 0
    write_report(root, capsys, "correctness", [])
    eco_gate.write_inputs(folder, {"inputs": PINS, "history": history})
    refused(root, "findings", "--pass", "correctness")


@pytest.mark.parametrize("started,taken", [
    ("2098-12-31T23:59:59Z", False), ("2099-01-01T00:00:00Z", True),
    ("2099-01-01T01:00:00+02:00", False),  # 23:00Z the day before
])
def test_round0_rerun_refuses_results_from_before_its_commit(folder_gate, tmp_path, monkeypatch,
                                                             started, taken):
    root, repo, folder = folder_gate
    pin(folder, MOVED)
    assert run(root, "repinned") == 0
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2099-01-01T00:00:00Z")
    commit(repo, "a.py", "x = 3\n", f"fix: raise the floor · {BEAD}")
    assert run(root, "commit", "--checkout", str(repo)) == 0
    command = ("round0-rerun", "--checkout", str(repo), "--results",
               results(tmp_path, started=started))
    if taken:
        assert run(root, *command) == 0
    else:
        refused(root, *command)


def test_a_folder_gate_with_no_repin_takes_a_report_as_before(folder_gate, capsys):
    """Only a repin makes a dispatch a condition of taking the report."""
    root, _, _ = folder_gate
    assert run(root, "pass-start", "--pass", "correctness") == 0
    write_report(root, capsys, "correctness", [])
    assert run(root, "findings", "--pass", "correctness") == 0


@pytest.mark.parametrize("left_out", ["--checkout", "--results"])
def test_round0_rerun_needs_both_its_arguments(folder_gate, tmp_path, capsys, left_out):
    root, repo, _ = folder_gate
    args = {"--checkout": str(repo), "--results": results(tmp_path)}
    del args[left_out]
    with pytest.raises(SystemExit):
        run(root, "round0-rerun", *(x for pair in args.items() for x in pair))
    assert left_out in capsys.readouterr().err


def _to_the_verdict(root: Path, tmp_path: Path, capsys, *passes: str) -> None:
    for name in passes:
        done = ("--provenance", "mutations_run=4", "mutations_survived=0")
        clean_pass(root, tmp_path, capsys, name, *(done if name == "provenance" else ()))


@pytest.mark.parametrize("logged", [False, True])
def test_a_move_after_the_last_pass_holds_the_verdict(folder_gate, tmp_path, capsys, logged):
    root, repo, folder = folder_gate
    _to_the_verdict(root, tmp_path, capsys, "correctness", "edge-cases", "provenance")
    pin(folder, MOVED)
    if logged:
        assert run(root, "repinned") == 0
    refused(root, "verdict", "--checkout", str(repo))
    if not logged:
        assert run(root, "repinned") == 0
    assert rerun(root, repo, results(tmp_path)) == 0
    assert run(root, "verdict", "--checkout", str(repo)) == 0
    assert state_of(root)["audit_trail"][-1]["pinned_inputs"] == MOVED


def test_round0_rerun_names_what_the_folder_pins(folder_gate, tmp_path):
    """Not what the trail says: another move since `repinned` was tested too."""
    root, repo, folder = folder_gate
    pin(folder, MOVED)
    assert run(root, "repinned") == 0
    pin(folder, dict(MOVED, opensrm="2" * 40))
    refused(root, "round0-rerun", "--checkout", str(repo), "--results", results(tmp_path))
    assert run(root, "repinned") == 0
    assert rerun(root, repo, results(tmp_path)) == 0


def test_a_second_repin_moves_from_the_first(folder_gate, tmp_path, capsys):
    root, repo, folder = folder_gate
    commits = [PINS["nthlayer-common"], "f" * 40, "1" * 40, "2" * 40]
    for i, sha in enumerate(commits[1:]):
        pin(folder, dict(PINS, **{"nthlayer-common": sha}))
        assert run(root, "repinned") == 0
        last = state_of(root)["audit_trail"][-1]
        assert (last["from"], last["to"]) == (commits[i], sha)
        if i:  # the first is followed by the second with no round 0 between
            assert rerun(root, repo, results(tmp_path)) == 0
    _to_the_verdict(root, tmp_path, capsys, "correctness", "edge-cases", "provenance")
    assert run(root, "verdict", "--checkout", str(repo)) == 0


def _to_review_2(root: Path, repo: Path, tmp_path: Path, capsys) -> str:
    """Review 1 finds a defect and it is fixed: its fingerprint."""
    assert run(root, "pass-start", "--pass", "correctness") == 0
    assert run(root, "dispatched", "--pass", "correctness", "--brief", brief(tmp_path)) == 0
    write_report(root, capsys, "correctness", [finding()])
    assert run(root, "findings", "--pass", "correctness") == 0
    fp = state_of(root)["audit_trail"][-1]["open_set"][0]["fingerprint"]
    commit(repo, "a.py", "x = 3\n", f"fix: the branch · {BEAD}")
    assert run(root, "fixes", "--pass", "correctness", "--status", f"{fp}=fixed") == 0
    assert run(root, "commit", "--checkout", str(repo)) == 0
    assert run(root, "tests") == 0
    return fp


def test_a_repin_between_two_reviews_of_a_pass(folder_gate, tmp_path, capsys):
    """The move came after review 1 and before review 2, so neither is in doubt."""
    root, repo, folder = folder_gate
    fp = _to_review_2(root, repo, tmp_path, capsys)
    pin(folder, MOVED)
    assert run(root, "repinned") == 0
    assert rerun(root, repo, results(tmp_path)) == 0
    assert run(root, "dispatched", "--pass", "correctness", "--brief", brief(tmp_path)) == 0
    write_report(root, capsys, "correctness", [finding(resolves=fp)])
    assert run(root, "findings", "--pass", "correctness") == 0
    assert run(root, "pass-done", "--pass", "correctness") == 0
    _to_the_verdict(root, tmp_path, capsys, "edge-cases", "provenance")
    assert run(root, "verdict", "--checkout", str(repo)) == 0


def test_an_input_moved_under_a_re_review_is_that_review_s(folder_gate, tmp_path, capsys):
    root, repo, folder = folder_gate
    fp = _to_review_2(root, repo, tmp_path, capsys)
    dispatch = ("dispatched", "--pass", "correctness", "--brief", brief(tmp_path))
    assert run(root, *dispatch) == 0
    write_report(root, capsys, "correctness", [finding(resolves=fp)])
    pin(folder, MOVED)
    assert run(root, "findings", "--pass", "correctness") == 2
    last = state_of(root)["audit_trail"][-1]
    assert (last["event"], last["iteration"]) == ("reviewer_unavailable", 2)
    assert run(root, "repinned") == 0
    assert rerun(root, repo, results(tmp_path)) == 0
    assert run(root, *dispatch) == 0
    path = write_report(root, capsys, "correctness", [finding(resolves=fp)])
    assert path.name == "correctness-2-retry.md"
    assert run(root, "findings", "--pass", "correctness") == 0


def test_a_commit_waits_for_the_reviewer_in_a_gate_with_no_folder_too(gate, tmp_path):
    root, repo = gate
    assert run(root, "pass-start", "--pass", "correctness") == 0
    assert run(root, "dispatched", "--pass", "correctness", "--brief", brief(tmp_path)) == 0
    commit(repo, "a.py", "x = 3\n", f"fix: early · {BEAD}")
    refused(root, "commit", "--checkout", str(repo))


def test_a_repin_s_commit_between_two_passes_is_a_round(folder_gate, tmp_path, capsys):
    """The floor bump changed the tree, so the record says when, and on what
    head each review ran."""
    root, repo, folder = folder_gate
    before = git(repo, "rev-parse", "HEAD")
    _to_the_verdict(root, tmp_path, capsys, "correctness")
    bump = commit(repo, "a.py", "x = 3\n", f"fix: raise the floor · {BEAD}")
    assert run(root, "commit", "--checkout", str(repo)) == 0
    pin(folder, MOVED)
    assert run(root, "repinned") == 0
    assert rerun(root, repo, results(tmp_path)) == 0
    _to_the_verdict(root, tmp_path, capsys, "edge-cases", "provenance")
    assert run(root, "verdict", "--checkout", str(repo)) == 0
    record = r5_record.build(state_of(root))
    assert [(r["kind"], r["head"]) for r in record["rounds"]] == [
        ("preflight", before), ("review", before), ("fix", bump), ("review", bump),
        ("review", bump)]
    assert record["rounds"][2]["fix"]["commit"] == bump

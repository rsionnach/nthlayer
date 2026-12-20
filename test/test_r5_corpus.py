"""Tests for scripts/r5_corpus.py (opensrm-6kqs.2).

Every input is synthetic and built here: a small git repo, archive records in
the v2 audit-trail shape r5_baseline reads (findings_received with counts,
commit_made with sha and repo, pass_started), and a private archive in the
shape the extraction step writes (index.json pairings keyed by record, lens and
findings_received ts; the report; its extraction). Expected values are read off
these inputs, never off the script's output.

Run: uv run --no-project --with pytest pytest -q test/test_r5_corpus.py
"""

from __future__ import annotations

import fnmatch
import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
TAG = "corpus-v1"
sys.path.insert(0, str(HERE.parent / "scripts"))
_spec = importlib.util.spec_from_file_location("r5_corpus", HERE.parent / "scripts" / "r5_corpus.py")
assert _spec and _spec.loader
r5_corpus = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(r5_corpus)

ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
       "GIT_COMMITTER_EMAIL": "t@t"}


def run(repo: Path, *args: str) -> str:
    import os
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                          text=True, env={**os.environ, **ENV}).stdout.strip()


def commit(repo: Path, files: dict[str, str], message: str) -> str:
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
    run(repo, "add", "-A")
    run(repo, "commit", "-q", "-m", message)
    return run(repo, "rev-parse", "HEAD")


@pytest.fixture
def workspace(tmp_path):
    """A workspace with one member repo, "demo": base, head, then a fix."""
    ws = tmp_path / "ws"
    repo = ws / "demo"
    repo.mkdir(parents=True)
    run(repo, "init", "-q")
    base = commit(repo, {"app.py": "a = 1\nb = 2\n", "other.py": "x = 0\n"}, "base")
    head = commit(repo, {"app.py": "a = 1\nb = 3\n"}, "feat: change b")
    fix = commit(repo, {"app.py": "a = 1\nb = 3\nc = 4\n"},
                 "r5(correctness): 1 finding\n\n- IMPORTANT: app.py drops c on the\n  write path\n")
    (ws / ".claude").mkdir()
    return {"ws": ws, "repo": repo, "base": base, "head": head, "fix": fix}


def record(bead: str, ranges: dict, reviews: list[tuple[str, dict, str | None]]) -> dict:
    """A v2 archive record: each review is (lens, counts, fix sha or None)."""
    trail, ts = [], 0

    def event(**kw):
        nonlocal ts
        ts += 1
        trail.append({"ts": f"2000-01-01T00:00:{ts:02d}Z", **kw})
        return trail[-1]["ts"]

    stamps, started, seen = [], set(), {}
    for lens, counts, fix in reviews:
        if lens not in started:
            started.add(lens)
            event(event="pass_started", **{"pass": lens})
        event(event="reviewer_dispatched", **{"pass": lens})
        seen[lens] = seen.get(lens, 0) + 1
        # Real v2 archives log the dispatch's iteration on the event.
        stamps.append(event(event="findings_received", counts=counts, iteration=seen[lens], **{"pass": lens}))
        if fix:
            event(event="commit_made", sha=fix, repo=next(iter(ranges)))
    return {"version": 2, "target_bead": bead, "dry_run": False, "passes": sorted(started),
            "diff_range": ranges, "audit_trail": trail, "completed_passes": [], "_stamps": stamps}


def write_record(ws: Path, stem: str, rec: dict) -> list[str]:
    stamps = rec.pop("_stamps")
    (ws / ".claude" / f"r5-state-{stem}-completed.json").write_text(json.dumps(rec))
    return stamps


REPORT = """## Correctness review

### IMPORTANT
1. `app.py:2` drops c on the write path, so a saved record loses its third field.

### MINOR
2. `other.py` has an unused name.
"""

EXTRACTION = [
    {"severity": "IMPORTANT", "path": "app.py", "start_line": 2, "end_line": 2,
     "claim": "drops c on the write path, so a saved record loses its third field."},
    {"severity": "MINOR", "path": "other.py", "start_line": None, "end_line": None,
     "claim": "has an unused name."},
]


def private_archive(root: Path, record_file: str, lens: str, ts: str,
                    report: str = REPORT, extraction=None) -> Path:
    sha = hashlib.sha256(report.encode()).hexdigest()
    (root / "bead").mkdir(parents=True, exist_ok=True)
    (root / "extractions").mkdir(exist_ok=True)
    (root / "bead" / f"{sha[:16]}.md").write_text(report)
    (root / "extractions" / f"{sha[:16]}.json").write_text(json.dumps(EXTRACTION if extraction is None else extraction))
    (root / "index.json").write_text(json.dumps({"pairings": [{
        "record": record_file, "lens": lens, "findings_received_ts": ts, "sha256": sha,
        "file": f"bead/{sha[:16]}.md"}]}))
    return root


def build(ws: Path, private: Path | None = None) -> dict[str, dict]:
    entries = r5_corpus.build(ws / ".claude", ws, r5_corpus.PrivateArchive(private), use_bd=False)
    return {e["meta"]["entry"]: e for e in entries}


@pytest.fixture(autouse=True)
def _no_known_escapes(monkeypatch):
    monkeypatch.setattr(r5_corpus, "KNOWN_ESCAPES", {})


# --- the section 6 finding --------------------------------------------------

def test_normalised_claim_drops_line_numbers_shas_case_and_spacing():
    assert r5_corpus.normalise_claim("At app.py:12-14 the  Guard\nFAILS since 3f2a9c1") == \
        "at app.py the guard fails since"
    assert r5_corpus.normalise_claim("Line 7 and L9 differ") == "and differ"


def test_a_fingerprint_survives_moved_lines_but_not_another_claim():
    a = r5_corpus.fingerprint("correctness", "app.py", "app.py:2 drops c")
    assert a == r5_corpus.fingerprint("correctness", "app.py", "app.py:40 DROPS  c")
    assert a != r5_corpus.fingerprint("correctness", "app.py", "app.py:2 drops d")
    assert a != r5_corpus.fingerprint("clarity", "app.py", "app.py:2 drops c")
    assert len(a) == 16 and int(a, 16) >= 0


def test_a_finding_carries_the_section_6_fields():
    f = r5_corpus.finding("edge-cases", "IMPORTANT", "a.py", 3, None, "a claim")
    assert set(f) >= {"lens", "severity", "path", "start_line", "end_line", "claim", "evidence",
                      "fix", "fingerprint", "verification_level", "resolves", "regression", "status"}
    assert (f["lens"], f["end_line"], f["verification_level"]) == ("edge_cases", 3, "asserted")


# --- accepting an extraction ------------------------------------------------

def test_a_faithful_extraction_is_accepted():
    assert r5_corpus.check_extraction(REPORT, EXTRACTION) == []


@pytest.mark.parametrize("bad, why", [
    ({"claim": "drops c, and the guard is wrong too, as other.py shows"}, "claim"),
    ({"path": "elsewhere.py"}, "path"),
    ({"start_line": 3, "end_line": 3}, "start_line"),
    ({"path": None}, "start_line"),  # a range needs a path
    ({"severity": "CRITICAL"}, "severity"),
    ({"start_line": 2, "end_line": 1}, "end_line"),
])
def test_an_extraction_that_is_not_the_report_s_own_is_refused(bad, why):
    errors = r5_corpus.check_extraction(REPORT, [dict(EXTRACTION[0], **bad)])
    assert errors, bad
    assert any(why in e for e in errors)


@pytest.mark.parametrize("ref, n", [
    ("scorecard.md:~22", 22), ("Line 35: too long", 35), ("in worker.py (~322-335)", 335),
    ("orchestrator.py:196/226", 226), ("lines 768-774", 774), ("x.py:L12", 12),
])
def test_the_line_reference_forms_reports_use(ref, n):
    assert n in r5_corpus.report_line_refs(ref)


# --- fidelity ---------------------------------------------------------------

def test_a_record_whose_extraction_passes_is_recorded(workspace, tmp_path):
    ws = workspace["ws"]
    rec = record("opensrm-aaa", {"demo": {"base": workspace["base"][:7], "head": workspace["head"][:7]}},
                 [("correctness", {"critical": 0, "important": 1, "minor": 1}, workspace["fix"]),
                  ("correctness", {"critical": 0, "important": 0, "minor": 0}, None)])
    stamps = write_record(ws, "aaa", rec)
    private = private_archive(tmp_path / "p", "r5-state-aaa-completed.json", "correctness", stamps[0])
    e = build(ws, private)["opensrm-aaa"]
    assert e["meta"]["fidelity"] == "recorded"
    first, second = e["recorded"]["rounds"]
    # The corpus carries the gate's blocking findings: the MINOR is not kept.
    assert [f["severity"] for f in first["findings"]] == ["IMPORTANT"]
    assert e["meta"]["blocking_findings"] == 1
    assert first["findings"][0]["fix_commit"] == workspace["fix"]
    assert first["findings"][0]["derived_from"] == "reviewer_transcript"
    assert second["findings"] is None  # a clean re-review: nothing was extracted
    assert (first["iteration"], second["iteration"]) == (1, 2)
    assert e["recorded"]["iterations"] == {"correctness": 2}
    assert e["meta"]["tree_sha"] == run(workspace["repo"], "rev-parse", workspace["head"] + "^{tree}")
    assert e["meta"]["base"] == workspace["base"]  # the archive's short SHA, resolved
    assert e["meta"]["record_head"] is None  # no escape moved the head
    assert e["meta"]["escape"] is False
    assert e["meta"]["archive"] == "r5-state-aaa-completed.json"
    assert (e["meta"]["record"], e["meta"]["part"], e["meta"]["record_repos"]) == ("aaa", None, ["demo"])
    assert e["meta"]["sequential_steps"] == e["meta"]["record_sequential_steps"]


def test_an_extraction_whose_counts_differ_from_the_archive_is_not_recorded(workspace, tmp_path):
    ws = workspace["ws"]
    # The archive counts 2 IMPORTANT; the report (and its extraction) has 1.
    rec = record("opensrm-bbb", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                 [("correctness", {"critical": 0, "important": 2, "minor": 0}, None)])
    stamps = write_record(ws, "bbb", rec)
    private = private_archive(tmp_path / "p", "r5-state-bbb-completed.json", "correctness", stamps[0])
    assert build(ws, private)["opensrm-bbb"]["meta"]["fidelity"] == "counts_only"


def test_an_extraction_failing_its_checks_is_not_recorded(workspace, tmp_path):
    ws = workspace["ws"]
    rec = record("opensrm-ccc", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                 [("correctness", {"critical": 0, "important": 1, "minor": 0}, None)])
    stamps = write_record(ws, "ccc", rec)
    stitched = [dict(EXTRACTION[0], claim="drops c and other.py has an unused name")]
    private = private_archive(tmp_path / "p", "r5-state-ccc-completed.json", "correctness", stamps[0],
                              extraction=stitched)
    assert build(ws, private)["opensrm-ccc"]["meta"]["fidelity"] == "counts_only"


def test_a_report_altered_after_indexing_is_refused(workspace, tmp_path):
    ws = workspace["ws"]
    rec = record("opensrm-ddd", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                 [("correctness", {"critical": 0, "important": 1, "minor": 1}, None)])
    stamps = write_record(ws, "ddd", rec)
    private = private_archive(tmp_path / "p", "r5-state-ddd-completed.json", "correctness", stamps[0])
    report = next((private / "bead").glob("*.md"))
    report.write_text(REPORT + "\nedited\n")
    with pytest.raises(r5_corpus.CorpusError):
        build(ws, private)


def test_a_fix_commit_with_one_bullet_and_one_file_is_derived(workspace):
    ws = workspace["ws"]
    rec = record("opensrm-eee", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                 [("correctness", {"critical": 0, "important": 1, "minor": 0}, workspace["fix"])])
    write_record(ws, "eee", rec)
    e = build(ws)["opensrm-eee"]
    assert e["meta"]["fidelity"] == "derived"
    (f,) = e["recorded"]["rounds"][0]["findings"]
    # The fix added line 3 of app.py; the bullet wraps onto a second line.
    assert (f["path"], f["start_line"], f["end_line"]) == ("app.py", 3, 3)
    assert f["claim"] == "app.py drops c on the write path"
    assert (f["derived_from"], f["fix_commit"]) == ("fix_commit", workspace["fix"])


def test_a_bullet_naming_no_file_of_a_multi_file_fix_is_not_derived(workspace):
    # The fix touches app.py and other.py; the bullet names neither, so its
    # path would be a guess.
    ws, repo = workspace["ws"], workspace["repo"]
    fix = commit(repo, {"app.py": "a = 9\n", "other.py": "x = 9\n"},
                 "r5(correctness): 1 finding\n\n- IMPORTANT: the write path drops a field\n")
    rec = record("opensrm-eef", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                 [("correctness", {"critical": 0, "important": 1, "minor": 0}, fix)])
    write_record(ws, "eef", rec)
    assert build(ws)["opensrm-eef"]["meta"]["fidelity"] == "counts_only"


def test_bullets_that_do_not_match_the_counts_are_not_derived(workspace):
    ws = workspace["ws"]
    rec = record("opensrm-fff", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                 [("correctness", {"critical": 1, "important": 1, "minor": 0}, workspace["fix"])])
    write_record(ws, "fff", rec)
    meta = build(ws)["opensrm-fff"]["meta"]
    # Neither recorded nor derived, but the archive's counts still give the
    # blocking count: 1 CRITICAL + 1 IMPORTANT.
    assert (meta["fidelity"], meta["blocking_findings"]) == ("counts_only", 2)


def test_a_record_with_no_blocking_finding_is_clean_at_counts_only(workspace):
    # blocking_findings 0 marks it clean; with no extraction of its reviews,
    # only the archive says so, so the fidelity is counts_only.
    ws = workspace["ws"]
    rec = record("opensrm-ggg", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                 [("correctness", {"critical": 0, "important": 0, "minor": 3}, None)])
    write_record(ws, "ggg", rec)
    meta = build(ws)["opensrm-ggg"]["meta"]
    assert (meta["fidelity"], meta["blocking_findings"]) == ("counts_only", 0)


def test_a_multi_repo_record_assigns_its_findings_by_path(workspace, tmp_path):
    ws = workspace["ws"]
    rng = {"base": workspace["base"], "head": workspace["head"]}
    rec = record("opensrm-hhh", {"demo": rng, "missing": rng},
                 [("correctness", {"critical": 0, "important": 1, "minor": 1}, workspace["fix"])])
    stamps = write_record(ws, "hhh", rec)
    entries = build(ws)
    assert set(entries) == {"opensrm-hhh-demo", "opensrm-hhh-missing"}
    # No extraction: derived from the fix commit, which the archive logs in
    # demo, so its finding is demo's; steps are the record's only.
    for e in entries.values():
        assert (e["meta"]["fidelity"], e["meta"]["sequential_steps"]) == ("derived", None)
        assert e["meta"]["blocking_findings"] == 1  # the record's, on every sub-entry
        assert e["meta"]["record_sequential_steps"] is not None
        assert e["meta"]["record_repos"] == ["demo", "missing"]
    assert [f["path"] for f in entries["opensrm-hhh-demo"]["recorded"]["rounds"][0]["findings"]] == ["app.py"]
    assert entries["opensrm-hhh-missing"]["recorded"]["rounds"][0]["findings"] == []
    assert entries["opensrm-hhh-missing"]["meta"]["unavailable"]
    # With an accepted extraction: the missing repo has no tree, so a bare
    # app.py cannot be placed by suffix and is listed cross-repo in both...
    private = private_archive(tmp_path / "p", "r5-state-hhh-completed.json", "correctness", stamps[0])
    entries = build(ws, private)
    demo, missing = entries["opensrm-hhh-demo"], entries["opensrm-hhh-missing"]
    assert demo["meta"]["fidelity"] == missing["meta"]["fidelity"] == "recorded"
    assert demo["recorded"]["rounds"][0]["findings"] == missing["recorded"]["rounds"][0]["findings"] == []
    assert [f["path"] for f in demo["recorded"]["cross_repo_findings"]] == ["app.py"]
    # ...while one that names its repo is that repo's.
    named = REPORT.replace("`app.py:2`", "`demo/app.py:2`")
    extraction = [dict(EXTRACTION[0], path="demo/app.py"), EXTRACTION[1]]
    private = private_archive(tmp_path / "p2", "r5-state-hhh-completed.json", "correctness", stamps[0],
                              report=named, extraction=extraction)
    entries = build(ws, private)
    assert [f["path"] for f in entries["opensrm-hhh-demo"]["recorded"]["rounds"][0]["findings"]] == ["app.py"]
    assert entries["opensrm-hhh-missing"]["recorded"]["cross_repo_findings"] == []


def test_a_finding_no_single_repo_holds_is_listed_cross_repo(workspace, tmp_path):
    ws = workspace["ws"]
    rng = {"base": workspace["base"], "head": workspace["head"]}
    rec = record("opensrm-xrp", {"demo": rng, "demo2": rng},
                 [("correctness", {"critical": 0, "important": 1, "minor": 1}, None)])
    stamps = write_record(ws, "xrp", rec)
    # demo2 is a second clone: app.py is in both head trees, so neither is chosen.
    run(ws, "clone", "-q", str(workspace["repo"]), str(ws / "demo2"))
    private = private_archive(tmp_path / "p", "r5-state-xrp-completed.json", "correctness", stamps[0])
    entries = build(ws, private)
    for e in entries.values():
        assert e["recorded"]["rounds"][0]["findings"] == []
        assert [f["claim"] for f in e["recorded"]["cross_repo_findings"]] == [EXTRACTION[0]["claim"]]


# --- escapes, briefs, bundles ----------------------------------------------

def test_a_known_escape_is_flagged_with_its_missed_finding(workspace, monkeypatch):
    ws = workspace["ws"]
    rec = record("opensrm-iii", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                 [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)])
    write_record(ws, "iii", rec)
    monkeypatch.setattr(r5_corpus, "KNOWN_ESCAPES", {("opensrm-iii", "demo"): {
        "lens": "provenance", "severity": "CRITICAL", "path": "app.py", "start_line": 1,
        "end_line": 2, "at_commit": workspace["head"][:7], "claim": "the test never runs"}})
    e = build(ws)["opensrm-iii"]
    assert e["meta"]["escape"] is True
    (missed,) = e["recorded"]["escaped"]
    assert (missed["lens"], missed["path"], missed["derived_from"]) == ("provenance", "app.py", "known_escape")


def test_a_known_escape_matching_no_entry_is_refused(workspace, monkeypatch):
    ws = workspace["ws"]
    write_record(ws, "jjj", record("opensrm-jjj", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                                   [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))
    monkeypatch.setattr(r5_corpus, "KNOWN_ESCAPES", {("opensrm-typo", "demo"): {}})
    with pytest.raises(r5_corpus.CorpusError):
        build(ws)
    assert r5_corpus.main(["--out", str(ws / "out"), "--archive-dir", str(ws / ".claude"),
                           "--workspace", str(ws), "--no-bd"]) == 2


def test_the_brief_prefers_the_reviewer_s_own(workspace, tmp_path):
    ws = workspace["ws"]
    rec = record("opensrm-kkk", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                 [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)])
    write_record(ws, "kkk", rec)
    none = build(ws)["opensrm-kkk"]
    assert (none["meta"]["brief_source"], none["brief"]) == ("none", None)  # no brief.md is written
    private = tmp_path / "p"
    (private / "briefs").mkdir(parents=True)
    (private / "index.json").write_text(json.dumps({"pairings": []}))
    (private / "briefs" / "kkk.md").write_text("Review the diff for correctness.\n")
    (private / "briefs" / "index.json").write_text(json.dumps({"kkk": {"sha256": "x"}}))
    e = build(ws, private)["opensrm-kkk"]
    assert (e["meta"]["brief_source"], e["brief"]) == ("reviewer_prompt", "Review the diff for correctness.\n")


def test_a_bundle_carries_each_entry_s_exact_trees_and_is_reproducible(workspace, tmp_path):
    ws = workspace["ws"]
    write_record(ws, "lll", record("opensrm-lll", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                                   [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))
    entries = list(build(ws).values())
    r5_corpus.write_bundles(entries, ws, tmp_path / "b1", TAG)
    meta = entries[0]["meta"]
    bundle = tmp_path / "b1" / "demo.bundle"
    assert meta["bundle"]["sha256"] == hashlib.sha256(bundle.read_bytes()).hexdigest()
    clone = tmp_path / "clone"
    run(tmp_path, "init", "-q", str(clone))
    run(clone, "fetch", "-q", str(bundle), "refs/r5/*:refs/r5/*")
    assert run(clone, "rev-parse", "refs/r5/opensrm-lll/head^{tree}") == meta["tree_sha"]
    assert run(clone, "rev-parse", "refs/r5/opensrm-lll/base^{tree}") == meta["base_tree"]
    assert run(clone, "rev-parse", "refs/r5/opensrm-lll/head^") == meta["synthetic_base"]
    assert run(clone, "rev-parse", "refs/r5/opensrm-lll/head") == meta["synthetic_head"]
    assert meta["bundle"]["repo"] == "demo"
    manifest = json.loads((tmp_path / "b1" / "bundles.json").read_text())
    (item,) = manifest["bundles"]
    assert (item["repo"], item["sha256"], item["size"]) == ("demo", meta["bundle"]["sha256"], bundle.stat().st_size)
    assert item["url"].endswith(f"/releases/download/{manifest['release_tag']}/demo.bundle")
    # The diff the replay sees is the diff the gate saw.
    assert run(clone, "diff", "refs/r5/opensrm-lll/base", "refs/r5/opensrm-lll/head") == \
        run(workspace["repo"], "diff", workspace["base"], workspace["head"])
    again = list(build(ws).values())
    r5_corpus.write_bundles(again, ws, tmp_path / "b2", TAG)
    assert again[0]["meta"]["synthetic_head"] == meta["synthetic_head"]


def test_main_writes_the_light_files_and_a_summary(workspace, capsys):
    ws = workspace["ws"]
    write_record(ws, "mmm", record("opensrm-mmm", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                                   [("correctness", {"critical": 0, "important": 0, "minor": 1}, None)]))
    out = ws / "out"
    assert r5_corpus.main(["--out", str(out), "--archive-dir", str(ws / ".claude"),
                           "--workspace", str(ws), "--no-bd"]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert (summary["entries"], summary["clean_entries"]) == (1, 1)
    assert summary["fidelity"]["counts_only"] == {"entries": 1, "beads": 1}
    assert summary["brief_source"]["none"] == 1
    # brief_source none: no brief.md.
    assert sorted(p.name for p in (out / "opensrm-mmm").iterdir()) == ["diff.patch", "meta.json", "recorded.json"]


# --- severities, escapes, tree paths, review pairing, rosters, reruns ---------

def test_a_v1_record_that_logged_only_totals_is_counts_only_not_clean(workspace):
    # No findings_received at all; completed_passes says correctness found 3
    # (as v1 records did), so its severities are unknown.
    ws = workspace["ws"]
    rec = {"version": 1, "target_bead": "opensrm-nnn", "dry_run": False, "passes": ["correctness"],
           "diff_range": {"demo": {"base": workspace["base"], "head": workspace["head"]}},
           "audit_trail": [{"ts": "2000-01-01T00:00:01Z", "event": "pass_started", "pass": "correctness"}],
           "completed_passes": [{"name": "correctness", "findings_count_initial": 3, "fix_iterations": 1}]}
    (ws / ".claude" / "r5-state-nnn-completed.json").write_text(json.dumps(rec))
    e = build(ws)["opensrm-nnn"]
    assert e["meta"]["fidelity"] == "counts_only"
    assert e["meta"]["baseline"]["correctness"]["findings_first_review"] == 3
    assert e["meta"]["baseline"]["correctness"]["unattributed"] == 3


def test_an_escape_in_the_gate_s_last_tree_moves_the_entry_head(workspace, monkeypatch):
    # The escaped line exists only from the fix commit on (app.py line 3).
    ws = workspace["ws"]
    write_record(ws, "ooo", record("opensrm-ooo", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                                   [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))
    escape = {"lens": "provenance", "severity": "CRITICAL", "path": "app.py", "start_line": 3,
              "end_line": 3, "at_commit": workspace["fix"][:7], "claim": "c is never read"}
    monkeypatch.setattr(r5_corpus, "KNOWN_ESCAPES", {("opensrm-ooo", "demo"): escape})
    meta = build(ws)["opensrm-ooo"]["meta"]
    assert (meta["head"], meta["record_head"]) == (workspace["fix"], workspace["head"])
    assert meta["tree_sha"] == run(workspace["repo"], "rev-parse", workspace["fix"] + "^{tree}")
    # Lines the carried tree does not have are refused, not published.
    monkeypatch.setattr(r5_corpus, "KNOWN_ESCAPES", {("opensrm-ooo", "demo"): dict(escape, end_line=9)})
    with pytest.raises(r5_corpus.CorpusError):
        build(ws)


def test_a_path_already_in_the_tree_is_kept():
    assert r5_corpus.repo_path("app.py", {"app.py", "src/pkg/app.py"}, "demo") == ("app.py", True)


@pytest.mark.parametrize("reported, expected", [
    ("/Users/someone/ws/demo-worktree/src/pkg/app.py", ("src/pkg/app.py", True)),
    ("demo/src/pkg/app.py", ("src/pkg/app.py", True)),
    ("loader.py", ("src/pkg/loader.py", True)),
    ("util.py", ("util.py", False)),  # two candidates: none is chosen
    ("/Users/someone/ws/demo/nowhere.py", ("nowhere.py", False)),  # no local path leaks
    (None, (None, False)),
])
def test_a_reported_path_becomes_a_tree_path_or_is_flagged(reported, expected):
    files = {"src/pkg/app.py", "src/pkg/loader.py", "a/util.py", "b/util.py"}
    assert r5_corpus.repo_path(reported, files, "demo") == expected


def test_a_commit_after_a_later_review_or_pass_end_is_not_the_earlier_fix(workspace):
    trail = [
        {"ts": "2000-01-01T00:00:01Z", "event": "pass_started", "pass": "correctness"},
        {"ts": "2000-01-01T00:00:02Z", "event": "findings_received", "pass": "correctness",
         "counts": {"critical": 0, "important": 1, "minor": 0}},
        {"ts": "2000-01-01T00:00:03Z", "event": "pass_completed", "pass": "correctness", "fix_iterations": 0},
        {"ts": "2000-01-01T00:00:04Z", "event": "commit_made", "sha": workspace["fix"], "repo": "demo"},
    ]
    (r,) = r5_corpus.reviews({"version": 2, "audit_trail": trail})
    assert r["fix_commit"] is None


def test_a_one_off_pass_naming_a_blocking_lens_blocks_and_v1_excellence_blocks():
    v2 = {"version": 2, "passes": ["correctness"]}
    v1 = {"version": 1, "passes": ["correctness", "clarity", "edge-cases", "excellence"]}
    assert r5_corpus.lens_blocks("clarity+edge-cases", r5_corpus.blocking_lenses(v2))
    assert r5_corpus.lens_blocks("delta-clarity", r5_corpus.blocking_lenses(v2))
    assert not r5_corpus.lens_blocks("excellence", r5_corpus.blocking_lenses(v2))
    assert r5_corpus.lens_blocks("excellence", r5_corpus.blocking_lenses(v1))


def test_a_rerun_removes_entries_the_archive_no_longer_yields(workspace, tmp_path):
    out = tmp_path / "out"
    (out / "opensrm-stale").mkdir(parents=True)
    (out / "opensrm-stale" / "meta.json").write_text(json.dumps({"schema_version": 1, "entry": "opensrm-stale"}))
    (out / "README.md").write_text("kept\n")
    r5_corpus.write_entries([], out)
    assert sorted(p.name for p in out.iterdir()) == ["README.md"]


def test_an_out_holding_a_directory_it_did_not_write_is_refused_untouched(tmp_path):
    # The private archive keeps raw reports in opensrm-<bead>/ directories.
    out = tmp_path / "r5-handbacks"
    (out / "opensrm-0i5h").mkdir(parents=True)
    (out / "opensrm-0i5h" / "report.md").write_text("raw\n")
    with pytest.raises(r5_corpus.CorpusError):
        r5_corpus.write_entries([], out)
    assert (out / "opensrm-0i5h" / "report.md").read_text() == "raw\n"


# --- no local path is published --------------------------------------------

def test_no_local_path_is_published_in_a_finding_or_a_brief(workspace, tmp_path):
    ws = workspace["ws"]
    local = f"{ws}/demo-wt/app.py"
    report = REPORT.replace("`app.py:2`", f"`{local}:2`")
    extraction = [dict(EXTRACTION[0], path=local), EXTRACTION[1]]
    rec = record("opensrm-ppp", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                 [("correctness", {"critical": 0, "important": 1, "minor": 1}, None)])
    stamps = write_record(ws, "ppp", rec)
    private = private_archive(tmp_path / "p", "r5-state-ppp-completed.json", "correctness", stamps[0],
                              report=report, extraction=extraction)
    (private / "briefs").mkdir()
    (private / "briefs" / "ppp.md").write_text(f"Review {ws}/demo for correctness.\n")
    (private / "briefs" / "index.json").write_text(json.dumps({"ppp": {}}))
    e = build(ws, private)["opensrm-ppp"]
    assert e["meta"]["fidelity"] == "recorded"
    published = json.dumps(e["recorded"]) + json.dumps(e["meta"]) + e["brief"]
    assert str(ws) not in published and str(ws.resolve()) not in published
    f = e["recorded"]["rounds"][0]["findings"][0]
    assert (f["path"], f["path_in_tree"], f["reported_path"]) == ("app.py", True, "<workspace>/demo-wt/app.py")


def test_a_dot_slash_prefix_is_removed_but_not_a_leading_dot():
    files = {".github/workflows/ci.yml"}
    assert r5_corpus.repo_path("./.github/workflows/ci.yml", files, "demo") == (".github/workflows/ci.yml", True)


def test_a_passless_review_is_placed_as_the_baseline_places_it(monkeypatch):
    trail = [{"ts": "2000-01-01T00:00:02Z", "event": "findings_received",
              "counts": {"critical": 1, "important": 0, "minor": 0}}]
    monkeypatch.setattr(r5_corpus.r5_baseline, "PASSLESS_EVENTS",
                        {("opensrm-qqq", "findings_received", "2000-01-01T00:00:02Z"): "correctness"})
    (r,) = r5_corpus.reviews({"version": 2, "target_bead": "opensrm-qqq", "audit_trail": trail})
    assert (r["lens"], r5_corpus.raised_blocking_finding(r)) == ("correctness", True)


# --- masking the workspace and home ----------------------------------------

def test_masking_a_relative_workspace_touches_only_its_absolute_path(tmp_path, monkeypatch):
    ws = tmp_path / "eco"
    ws.mkdir()
    monkeypatch.chdir(ws / "..")
    text = f"range f42ce8d..28d7add, ../x.py and a.b, file {ws}/demo/app.py"
    masked = r5_corpus.mask_workspace(text, Path("eco"))
    assert masked == "range f42ce8d..28d7add, ../x.py and a.b, file <workspace>/demo/app.py"
    monkeypatch.chdir(ws)
    assert r5_corpus.mask_workspace("a..b a.b", Path(".")) == "a..b a.b"


def test_masking_home_respects_the_path_boundary(monkeypatch):
    monkeypatch.setattr(r5_corpus.Path, "home", classmethod(lambda cls: Path("/Users/rob")))
    assert r5_corpus.mask_workspace("/Users/rob/x and /Users/robert/y", Path("/nowhere")) == \
        "~/x and /Users/robert/y"


# The shapes Claude Code gives a session's scratchpad and task output: the
# temp root, a project slug spelling the home path, then the session id.
@pytest.mark.parametrize("path,masked", [
    ("/private/tmp/claude-501/-Users-rob-Documents-GitHub-eco/6fd1c2a0-1b2c-4d5e-8f90-0123456789ab/scratchpad/b.md",
     "<claude-tmp>/scratchpad/b.md"),
    ("/tmp/claude-501/-Users-rob-Documents-GitHub-eco/6fd1c2a0-1b2c-4d5e-8f90-0123456789ab/tasks/x.output",
     "<claude-tmp>/tasks/x.output"),
    # Without a session id, the slug alone is masked.
    ("/private/tmp/claude-501/-Users-rob-Documents-GitHub-eco/x.py", "<claude-tmp>/x.py"),
    # No slug: nothing that names the user, so nothing to mask.
    ("/private/tmp/claude-501/", "/private/tmp/claude-501/"),
    # Punctuation after a path that ends at the slug stays.
    ("/tmp/claude-501/-Users-rob-eco, then", "<claude-tmp>, then"),
    ("/tmp/claude-501/-Users-rob-eco: x", "<claude-tmp>: x"),
    ("/tmp/claude-501/-Users-rob-eco.", "<claude-tmp>."),
    ("/tmp/claude-501/-Users-rob-eco>x", "<claude-tmp>>x"),
    # Only a temp root, not a tmp/claude-N inside another path.
    ("/var/tmp/claude-1/s/a", "/var/tmp/claude-1/s/a"),
    ("./tmp/claude-1/s/a", "./tmp/claude-1/s/a"),
    # A session id is lowercase hex, and ends where its path component does.
    ("/tmp/claude-1/s/6fd1c2a0-1b2c-4d5e-8f90-0123456789ab-x/y", "<claude-tmp>/6fd1c2a0-1b2c-4d5e-8f90-0123456789ab-x/y"),
    ("/tmp/claude-1/s/6fd1c2a0-1b2c-4d5e-8f90-0123456789zz/y", "<claude-tmp>/6fd1c2a0-1b2c-4d5e-8f90-0123456789zz/y"),
    # A session id ending a sentence is still a session id.
    ("/tmp/claude-1/s/6fd1c2a0-1b2c-4d5e-8f90-0123456789ab.", "<claude-tmp>."),
    ("/tmp/claude-1/s/6fd1c2a0-1b2c-4d5e-8f90-0123456789ab...", "<claude-tmp>..."),
    # A session id only when it is a whole path component.
    ("/tmp/claude-1/s/6fd1c2a0-1b2c-4d5e-8f90-0123456789abx/y", "<claude-tmp>/6fd1c2a0-1b2c-4d5e-8f90-0123456789abx/y"),
])
def test_masking_claude_temp_directories(path, masked):
    assert r5_corpus.mask_workspace(f"read `{path}` and go", Path("/nowhere")) == f"read `{masked}` and go"


def test_masking_stops_at_a_sibling_that_shares_the_workspace_name_prefix(tmp_path):
    ws = tmp_path / "nthlayer"
    ws.mkdir()
    text = f"{ws}/scripts/x.py and {tmp_path}/nthlayer-common/y.py"
    assert r5_corpus.mask_workspace(text, ws) == f"<workspace>/scripts/x.py and {tmp_path}/nthlayer-common/y.py"


# --- malformed inputs, reproducible bundles -----------------------------------

def test_two_builds_give_byte_identical_bundles(workspace, tmp_path):
    ws, repo = workspace["ws"], workspace["repo"]
    # Enough distinct objects for a delta search to have choices to make.
    for i in range(30):
        commit(repo, {f"m{i}.py": "\n".join(f"line {j} {i}" for j in range(200))}, f"more {i}")
    head = run(repo, "rev-parse", "HEAD")
    write_record(ws, "rrr", record("opensrm-rrr", {"demo": {"base": workspace["base"], "head": head}},
                                   [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))
    digests = []
    for n in (1, 2):
        entries = list(build(ws).values())
        r5_corpus.write_bundles(entries, ws, tmp_path / f"b{n}", TAG)
        digests.append(hashlib.sha256((tmp_path / f"b{n}" / "demo.bundle").read_bytes()).hexdigest())
    assert digests[0] == digests[1]


@pytest.mark.parametrize("index", [
    "{not json",
    json.dumps({"pairings": [{"record": "r", "lens": "correctness"}]}),  # keys missing
    json.dumps({"pairings": "nope"}),
])
def test_an_unreadable_private_index_is_refused(tmp_path, index):
    (tmp_path / "index.json").write_text(index)
    with pytest.raises(r5_corpus.CorpusError):
        r5_corpus.PrivateArchive(tmp_path)


def test_the_report_hash_covers_its_bytes(workspace, tmp_path):
    # A CRLF report whose bytes match the index is accepted, not refused.
    ws = workspace["ws"]
    rec = record("opensrm-sss", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                 [("correctness", {"critical": 0, "important": 1, "minor": 1}, None)])
    stamps = write_record(ws, "sss", rec)
    crlf = REPORT.replace("\n", "\r\n")
    private = tmp_path / "p"
    sha = hashlib.sha256(crlf.encode()).hexdigest()
    (private / "bead").mkdir(parents=True)
    (private / "extractions").mkdir()
    (private / "bead" / f"{sha[:16]}.md").write_bytes(crlf.encode())
    (private / "extractions" / f"{sha[:16]}.json").write_text(json.dumps(EXTRACTION))
    (private / "index.json").write_text(json.dumps({"pairings": [{
        "record": "r5-state-sss-completed.json", "lens": "correctness",
        "findings_received_ts": stamps[0], "sha256": sha, "file": f"bead/{sha[:16]}.md"}]}))
    assert build(ws, private)["opensrm-sss"]["meta"]["fidelity"] == "recorded"


def test_a_hung_bd_is_refused_not_a_silently_lesser_brief(tmp_path, monkeypatch):
    (tmp_path / "opensrm").mkdir()
    monkeypatch.setattr(r5_corpus.shutil, "which", lambda name: "/usr/bin/bd")

    def hang(*args, **kwargs):
        assert kwargs.get("timeout")  # bounded, never open-ended
        raise subprocess.TimeoutExpired(args[0], kwargs["timeout"])
    monkeypatch.setattr(r5_corpus.subprocess, "run", hang)
    with pytest.raises(r5_corpus.CorpusError):
        r5_corpus.bead_description("opensrm-x", tmp_path / "opensrm")


def test_a_record_without_a_bead_is_refused(workspace):
    ws = workspace["ws"]
    # A second record, so the baseline's per-bead sort has keys to compare.
    write_record(ws, "tt2", record("opensrm-tt2", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                                   [("correctness", {"critical": 0, "important": 0, "minor": 1}, None)]))
    rec = record("opensrm-ttt", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                 [("correctness", {"critical": 0, "important": 0, "minor": 1}, None)])
    rec.pop("_stamps")
    del rec["target_bead"]
    (ws / ".claude" / "r5-state-ttt-completed.json").write_text(json.dumps(rec))
    with pytest.raises(r5_corpus.CorpusError):
        build(ws)
    assert r5_corpus.r5_baseline.main(["--archive-dir", str(ws / ".claude"), "--json"]) == 2


def test_the_bundle_is_packed_single_threaded(workspace, tmp_path, monkeypatch):
    # A threaded delta search reorders objects run to run on a real repo (the
    # synthetic one above is too small to show it), so the published sha256
    # rests on this setting: assert it is passed.
    ws = workspace["ws"]
    write_record(ws, "uuu", record("opensrm-uuu", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                                   [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))
    entries = list(build(ws).values())
    calls, real = [], r5_corpus.git
    monkeypatch.setattr(r5_corpus, "git", lambda repo, *a, **k: (calls.append(a), real(repo, *a, **k))[1])
    r5_corpus.write_bundles(entries, ws, tmp_path / "b", TAG)
    (bundle,) = [a for a in calls if "bundle" in a]
    assert bundle[:2] == ("-c", "pack.threads=1")
    assert set(r5_corpus.PACK_CONFIG) <= set(bundle)


def test_the_caller_s_git_config_does_not_change_the_bundle(workspace, tmp_path, monkeypatch):
    ws, repo = workspace["ws"], workspace["repo"]
    # A large file that changes slightly, so the pack has a delta for an
    # inherited setting to change.
    big = "\n".join(f"line {i} of a long module" for i in range(5000))
    base = commit(repo, {"big.py": big}, "big")
    head = commit(repo, {"big.py": big.replace("line 2500 ", "line 2500 changed ")}, "big change")
    write_record(ws, "vvv", record("opensrm-vvv", {"demo": {"base": base, "head": head}},
                                   [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))
    entries = list(build(ws).values())
    r5_corpus.write_bundles(entries, ws, tmp_path / "plain", TAG)
    # A key PACK_CONFIG does not pin, so only the isolation keeps it out.
    for key, value in {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.bigFileThreshold",
                       "GIT_CONFIG_VALUE_0": "1"}.items():
        monkeypatch.setenv(key, value)
    again = list(build(ws).values())
    r5_corpus.write_bundles(again, ws, tmp_path / "configured", TAG)
    assert (tmp_path / "plain" / "demo.bundle").read_bytes() == (tmp_path / "configured" / "demo.bundle").read_bytes()
    manifest = json.loads((tmp_path / "configured" / "bundles.json").read_text())
    assert manifest["bundles"][0]["git_version"].startswith("git version")


def test_a_foreign_out_is_refused_before_any_bundle_is_written(workspace, tmp_path):
    ws = workspace["ws"]
    write_record(ws, "www", record("opensrm-www", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                                   [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))
    out, bundles = tmp_path / "out", tmp_path / "bundles"
    out.mkdir()
    (out / "opensrm-www").write_text("a file, not an entry\n")
    assert r5_corpus.main(["--out", str(out), "--bundles", str(bundles), "--release-tag", TAG, "--archive-dir",
                           str(ws / ".claude"), "--workspace", str(ws), "--no-bd"]) == 2
    assert not bundles.exists()
    assert (out / "opensrm-www").read_text() == "a file, not an entry\n"


def test_a_symlink_named_like_an_entry_is_refused(tmp_path):
    real = tmp_path / "elsewhere" / "opensrm-xxx"
    real.mkdir(parents=True)
    (real / "meta.json").write_text(json.dumps({"schema_version": 1, "entry": "opensrm-xxx"}))
    out = tmp_path / "out"
    out.mkdir()
    (out / "opensrm-xxx").symlink_to(real)
    with pytest.raises(r5_corpus.CorpusError):
        r5_corpus.write_entries([], out)
    assert (real / "meta.json").exists()



def _fake_bd(monkeypatch, returncode: int, stdout: str = "", stderr: str = ""):
    monkeypatch.setattr(r5_corpus.shutil, "which", lambda name: "/usr/bin/bd")
    monkeypatch.setattr(r5_corpus.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(
        a[0], returncode, stdout=stdout, stderr=stderr))


def test_a_failing_bd_is_refused_but_a_missing_bead_is_not(tmp_path, monkeypatch):
    (tmp_path / "opensrm").mkdir()
    _fake_bd(monkeypatch, 1, stderr="Error: database is locked")
    with pytest.raises(r5_corpus.CorpusError):
        r5_corpus.bead_description("opensrm-x", tmp_path / "opensrm")
    _fake_bd(monkeypatch, 0, stdout="not json")
    with pytest.raises(r5_corpus.CorpusError):
        r5_corpus.bead_description("opensrm-x", tmp_path / "opensrm")
    _fake_bd(monkeypatch, 1, stderr="Error: no issue found matching \"opensrm-x\"")
    assert r5_corpus.bead_description("opensrm-x", tmp_path / "opensrm") is None


def test_bd_absent_without_no_bd_is_refused(tmp_path, monkeypatch):
    (tmp_path / "opensrm").mkdir()
    monkeypatch.setattr(r5_corpus.shutil, "which", lambda name: None)
    with pytest.raises(r5_corpus.CorpusError):
        r5_corpus.bead_description("opensrm-x", tmp_path / "opensrm")


def test_a_config_reaching_commit_tree_does_not_change_the_bundle(workspace, tmp_path, monkeypatch):
    ws = workspace["ws"]
    write_record(ws, "yyy", record("opensrm-yyy", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                                   [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))
    entries = list(build(ws).values())
    r5_corpus.write_bundles(entries, ws, tmp_path / "plain", TAG)
    for key, value in {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "i18n.commitEncoding",
                       "GIT_CONFIG_VALUE_0": "ISO-8859-1", "GIT_DIR": str(workspace["repo"] / ".git")}.items():
        monkeypatch.setenv(key, value)
    again = list(build(ws).values())
    r5_corpus.write_bundles(again, ws, tmp_path / "configured", TAG)
    assert again[0]["meta"]["synthetic_head"] == entries[0]["meta"]["synthetic_head"]
    assert (tmp_path / "plain" / "demo.bundle").read_bytes() == (tmp_path / "configured" / "demo.bundle").read_bytes()
    assert not run(workspace["repo"], "for-each-ref", "refs/r5")  # nothing written to the caller's repo


def test_an_out_that_is_a_file_is_refused_before_bundles(workspace, tmp_path):
    ws = workspace["ws"]
    write_record(ws, "zzz", record("opensrm-zzz", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                                   [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))
    out, bundles = tmp_path / "out", tmp_path / "bundles"
    out.write_text("a file\n")
    assert r5_corpus.main(["--out", str(out), "--bundles", str(bundles), "--release-tag", TAG, "--archive-dir",
                           str(ws / ".claude"), "--workspace", str(ws), "--no-bd"]) == 2
    assert not bundles.exists()



@pytest.mark.parametrize("stdout", ["[]", json.dumps({"error": "x"}), json.dumps([{"id": "opensrm-x"}])])
def test_bd_answering_with_no_bead_is_refused(tmp_path, monkeypatch, stdout):
    (tmp_path / "opensrm").mkdir()
    _fake_bd(monkeypatch, 0, stdout=stdout)
    with pytest.raises(r5_corpus.CorpusError):
        r5_corpus.bead_description("opensrm-x", tmp_path / "opensrm")


def test_an_inherited_git_dir_does_not_redirect_source_repo_calls(workspace, monkeypatch, tmp_path):
    other = tmp_path / "other"
    run(tmp_path, "init", "-q", str(other))
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    assert r5_corpus.resolve(workspace["repo"], workspace["head"]) == workspace["head"]


def test_bundles_that_is_a_file_is_refused(workspace, tmp_path):
    ws = workspace["ws"]
    write_record(ws, "abc", record("opensrm-abc", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                                   [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))
    (tmp_path / "bundles").write_text("a file\n")
    assert r5_corpus.main(["--out", str(tmp_path / "out"), "--bundles", str(tmp_path / "bundles"), "--release-tag", TAG,
                           "--archive-dir", str(ws / ".claude"), "--workspace", str(ws), "--no-bd"]) == 2
    assert not (tmp_path / "out").exists()



# --- review numbering, pairing, counted records, refusals ---------------------

def test_rounds_are_numbered_per_lens_and_keep_the_archive_s_iteration():
    trail = [
        {"ts": "t1", "event": "findings_received", "pass": "correctness", "iteration": 1,
         "counts": {"critical": 0, "important": 1, "minor": 0}},
        {"ts": "t2", "event": "findings_received", "pass": "clarity", "iteration": 1,
         "counts": {"critical": 0, "important": 0, "minor": 0}},
        {"ts": "t3", "event": "findings_received", "pass": "correctness", "iteration": 1,  # a re-run restarts
         "counts": {"critical": 0, "important": 0, "minor": 0}},
    ]
    revs = r5_corpus.reviews({"version": 2, "target_bead": "b", "audit_trail": trail})
    assert [(r["lens"], r["iteration"], r["recorded_iteration"]) for r in revs] == [
        ("correctness", 1, 1), ("clarity", 1, 1), ("correctness", 2, 1)]


def test_the_first_commit_after_a_review_is_its_fix_not_a_later_one(workspace):
    trail = [
        {"ts": "t1", "event": "findings_received", "pass": "correctness",
         "counts": {"critical": 0, "important": 1, "minor": 0}},
        {"ts": "t2", "event": "commit_made", "sha": workspace["fix"], "repo": "demo"},
        {"ts": "t3", "event": "commit_made", "sha": workspace["head"], "repo": "demo"},
    ]
    (r,) = r5_corpus.reviews({"version": 2, "target_bead": "b", "audit_trail": trail})
    assert r["fix_commit"] == workspace["fix"]


def test_a_dry_run_record_yields_no_entry(workspace):
    ws = workspace["ws"]
    rec = record("opensrm-dry", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                 [("correctness", {"critical": 0, "important": 1, "minor": 0}, None)])
    rec["dry_run"] = True
    write_record(ws, "dry", rec)
    write_record(ws, "live", record("opensrm-live", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                                    [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))
    assert set(build(ws)) == {"opensrm-live"}


def test_a_record_with_no_diff_range_is_refused(workspace):
    ws = workspace["ws"]
    rec = record("opensrm-nod", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                 [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)])
    rec["diff_range"] = {}
    write_record(ws, "nod", rec)
    with pytest.raises(r5_corpus.CorpusError):
        build(ws)


def test_a_v2_excellence_finding_never_makes_an_entry_blocking(workspace):
    # Excellence is advisory from the 2026-08-28 roster on, so a v2 record
    # whose only IMPORTANT is excellence's is clean.
    ws = workspace["ws"]
    write_record(ws, "exc", record("opensrm-exc", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                                   [("correctness", {"critical": 0, "important": 0, "minor": 1}, None),
                                    ("excellence", {"critical": 0, "important": 1, "minor": 0}, None)]))
    assert build(ws)["opensrm-exc"]["meta"]["blocking_findings"] == 0



def test_clarity_under_advisory_passes_does_not_block(workspace):
    # The roster from 2026-11-12 (opensrm-6kqs.11, r5-supervise's state
    # schema): passes are correctness, edge-cases and provenance; clarity and
    # excellence are advisory_passes. A record whose only IMPORTANT is
    # clarity's is clean, as one whose only IMPORTANT is excellence's is.
    ws = workspace["ws"]
    rec = record("opensrm-cla", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                 [("correctness", {"critical": 0, "important": 0, "minor": 1}, None),
                  ("clarity", {"critical": 0, "important": 2, "minor": 0}, None)])
    rec.update(passes=["correctness", "edge-cases", "provenance"], advisory_passes=["clarity", "excellence"])
    write_record(ws, "cla", rec)
    assert build(ws)["opensrm-cla"]["meta"]["blocking_findings"] == 0
    # The same reviews under the 2026-08-28 roster, clarity blocking, count.
    assert r5_corpus.blocking_lenses({"version": 2, "advisory_passes": ["excellence"]}) >= {"clarity"}
    advisory = r5_corpus.blocking_lenses({"version": 2, "advisory_passes": ["clarity", "excellence"]})
    assert advisory == {"correctness", "edge-cases", "provenance"}
    assert not r5_corpus.lens_blocks("delta-clarity", advisory)
    assert r5_corpus.lens_blocks("clarity+edge-cases", advisory)


def test_a_built_round_keeps_the_archive_s_iteration_where_it_differs(workspace):
    # A re-run pass restarts the archive's count: the second correctness
    # review logs iteration 1 again, as 41 real reviews do.
    ws = workspace["ws"]
    rec = record("opensrm-rit", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                 [("correctness", {"critical": 0, "important": 0, "minor": 1}, None),
                  ("correctness", {"critical": 0, "important": 0, "minor": 0}, None)])
    reviews = [e for e in rec["audit_trail"] if e["event"] == "findings_received"]
    reviews[1]["iteration"] = 1
    write_record(ws, "rit", rec)
    rounds = build(ws)["opensrm-rit"]["recorded"]["rounds"]
    assert [(r["iteration"], r["recorded_iteration"]) for r in rounds] == [(1, 1), (2, 1)]


def test_a_commit_with_no_sha_names_no_fix_and_ends_the_window(workspace):
    trail = [
        {"ts": "t1", "event": "findings_received", "pass": "correctness",
         "counts": {"critical": 0, "important": 1, "minor": 0}},
        {"ts": "t2", "event": "commit_made"},  # as one real archive logs it
        {"ts": "t3", "event": "commit_made", "sha": workspace["fix"], "repo": "demo"},
    ]
    (r,) = r5_corpus.reviews({"version": 2, "target_bead": "b", "audit_trail": trail})
    assert r["fix_commit"] is None


def test_the_caller_s_global_git_config_does_not_change_the_bundle(workspace, tmp_path, monkeypatch):
    ws, repo = workspace["ws"], workspace["repo"]
    big = "\n".join(f"line {i} of a long module" for i in range(5000))
    base = commit(repo, {"big.py": big}, "big")
    head = commit(repo, {"big.py": big.replace("line 2500 ", "line 2500 changed ")}, "big change")
    write_record(ws, "gcf", record("opensrm-gcf", {"demo": {"base": base, "head": head}},
                                   [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))
    r5_corpus.write_bundles(list(build(ws).values()), ws, tmp_path / "plain", TAG)
    home = tmp_path / "home"
    (home / ".config" / "git").mkdir(parents=True)
    hostile = "[core]\n\tbigFileThreshold = 1\n"
    (home / ".gitconfig").write_text(hostile)
    (home / ".config" / "git" / "config").write_text(hostile)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    r5_corpus.write_bundles(list(build(ws).values()), ws, tmp_path / "configured", TAG)
    assert (tmp_path / "plain" / "demo.bundle").read_bytes() == (tmp_path / "configured" / "demo.bundle").read_bytes()


def test_a_bullet_naming_two_changed_files_is_not_derived(workspace):
    # The one-to-one rule: a bullet naming both files of a two-file fix
    # gives no single path, so nothing is chosen.
    ws, repo = workspace["ws"], workspace["repo"]
    fix = commit(repo, {"app.py": "a = 7\n", "other.py": "x = 7\n"},
                 "r5(correctness): 1 finding\n\n- IMPORTANT: app.py and other.py disagree on x\n")
    write_record(ws, "two", record("opensrm-two", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                                   [("correctness", {"critical": 0, "important": 1, "minor": 0}, fix)]))
    assert build(ws)["opensrm-two"]["meta"]["fidelity"] == "counts_only"


def test_a_deletion_only_hunk_gives_no_changed_line(workspace):
    repo = workspace["repo"]
    sha = commit(repo, {"app.py": "a = 1\n"}, "drop b")  # app.py loses its other lines
    assert r5_corpus.changed_span(repo, sha, "app.py") is None


def test_a_blank_line_ends_a_severity_bullet():
    assert r5_corpus.severity_bullets("- IMPORTANT: one\n\nnot part of it\n") == [("IMPORTANT", "one")]


def test_a_one_off_pass_naming_a_lens_by_its_first_word_blocks():
    assert r5_corpus.lens_blocks("scoped(correctness+edge)", {"edge-cases"})


def test_an_absolute_path_is_cut_after_the_last_part_naming_the_repo():
    # A worktree "demo-wt" inside a workspace that also holds "demo".
    assert r5_corpus.repo_path("/ws/demo/../demo-wt/src/x.py", set(), "demo") == ("src/x.py", False)



def test_the_part_is_the_stem_s_suffix_after_the_bead():
    assert r5_corpus.record_part("zo0o-workers", "opensrm-zo0o") == "workers"
    assert r5_corpus.record_part("wo62-1-checkpointA-floors", "opensrm-wo62.1") == "checkpointA-floors"
    assert r5_corpus.record_part("jmy.7", "opensrm-jmy.7") is None
    with pytest.raises(r5_corpus.CorpusError):
        r5_corpus.record_part("other-x", "opensrm-zo0o")


def test_a_record_whose_severities_are_unknown_has_no_blocking_count(workspace):
    ws = workspace["ws"]
    rec = {"version": 1, "target_bead": "opensrm-unk", "dry_run": False, "passes": ["correctness"],
           "diff_range": {"demo": {"base": workspace["base"], "head": workspace["head"]}},
           "audit_trail": [{"ts": "2000-01-01T00:00:01Z", "event": "pass_started", "pass": "correctness"}],
           "completed_passes": [{"name": "correctness", "findings_count_initial": 2, "fix_iterations": 0}]}
    (ws / ".claude" / "r5-state-unk-completed.json").write_text(json.dumps(rec))
    meta = build(ws)["opensrm-unk"]["meta"]
    assert (meta["fidelity"], meta["blocking_findings"]) == ("counts_only", None)



@pytest.mark.parametrize("path, expected", [
    ("demo2/app.py", ("demo2", "app.py", True)),  # names its repo: not ambiguous
    ("./demo2/app.py", ("demo2", "app.py", True)),
    # Absolute, with no workspace to say where its root is: not placed
    # (with the workspace given, it is; see the member tests below).
    ("/Users/x/eco/demo2/app.py", (None, "app.py", False)),  # a local absolute path is cut
    ("../demo2/app.py", ("demo2", "app.py", True)),
    ("demo/../demo2/app.py", ("demo2", "app.py", True)),  # x/../y is y
    # A worktree of demo2 is known only from the workspace (tested with a
    # real one below); without it, "demo2-wt" names no record repo.
    ("demo2-wt/app.py", (None, "demo2-wt/app.py", False)),
    ("docs/only-demo.md", ("demo", "docs/only-demo.md", True)),  # exactly in one tree first
    ("examples/demo2/only-demo.md", ("demo", "examples/demo2/only-demo.md", True)),  # a dir named like a sibling
    ("demo2-other/x.py", (None, "demo2-other/x.py", False)),  # starts with a name, not in its tree
    ("", (None, None, False)),
    ("./", (None, None, False)),
    ("demo2", ("demo2", None, False)),  # the bare repo name: that repo, no file
    ("app.py", (None, "app.py", False)),  # in both trees: no single repo
])
def test_a_path_naming_one_of_the_record_s_repos_is_that_repo_s(path, expected):
    repos = {"demo": {"head": "h1"}, "demo2": {"head": "h2"}}
    files = {"demo": {"app.py", "docs/only-demo.md", "examples/demo2/only-demo.md", "notes.md"},
             "demo2": {"app.py"}}
    assert r5_corpus.assign(path, repos, files) == expected


def test_the_summary_does_not_count_a_pathless_finding_as_outside_the_tree():
    # repo_path(None) says path_in_tree=False: the summary must not read that
    # as a path outside the tree.
    f = r5_corpus.finding("correctness", "IMPORTANT", None, None, None, "a claim", path_in_tree=False)
    g = r5_corpus.finding("correctness", "IMPORTANT", "x.py", 1, 1, "b claim", path_in_tree=False)
    entry = {"meta": {"bead": "b", "fidelity": "recorded", "blocking_findings": 2, "brief_source": "none",
                      "unavailable": None, "entry": "e", "archive": "a"},
             "recorded": {"rounds": [{"findings": [f, g]}], "cross_repo_findings": []}}
    summary = r5_corpus.summary([entry])
    counts = summary["located_findings"]
    assert (counts["no_path"], counts["path_not_in_tree"]) == (1, 1)
    assert counts["no_range"] == 1  # f has no start line; g has one
    # The other summary test pins each of these at another value.
    assert (counts["total"], counts["cross_repo"], summary["blocking_findings_unknown"]) == (2, 0, 0)



def test_two_records_yielding_one_entry_name_are_refused(workspace):
    ws = workspace["ws"]
    rng = {"base": workspace["base"], "head": workspace["head"]}
    # A multi-repo record "kk" spanning demo makes opensrm-kk-demo, as does a
    # single-repo record whose stem is kk-demo.
    write_record(ws, "kk", record("opensrm-kk", {"demo": rng, "other": rng},
                                  [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))
    write_record(ws, "kk-demo", record("opensrm-kk", {"demo": rng},
                                       [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))
    with pytest.raises(r5_corpus.CorpusError):
        build(ws)


def test_a_fix_repo_outside_the_record_is_found_by_its_commit(workspace):
    repos = {"demo": {"path": workspace["repo"], "head": workspace["head"]}}
    review = {"fix_repo": "elsewhere", "fix_commit": workspace["fix"]}
    assert r5_corpus._fix_repo(review, repos) == "demo"
    assert r5_corpus._fix_repo(dict(review, fix_commit="0" * 40), repos) is None


def test_no_suffix_match_when_a_record_repo_has_no_tree():
    repos = {"demo": {"head": "h"}, "gone": {"head": None}}
    files = {"demo": {"app.py"}, "gone": set()}
    assert r5_corpus.assign("app.py", repos, files) == (None, "app.py", False)


def test_an_empty_part_is_no_part():
    assert r5_corpus.record_part("a-", "opensrm-a") is None


def test_a_stale_bundle_is_removed_with_its_repo(workspace, tmp_path):
    ws = workspace["ws"]
    write_record(ws, "stb", record("opensrm-stb", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                                   [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))
    out = tmp_path / "b"
    out.mkdir()
    (out / "old-repo.bundle").write_bytes(b"stale")
    (out / "bundles.json").write_text(json.dumps({"release_tag": TAG, "bundles": [{"asset": "old-repo.bundle"}]}))
    r5_corpus.write_bundles(list(build(ws).values()), ws, out, "corpus-v2")
    assert sorted(p.name for p in out.iterdir()) == ["bundles.json", "demo.bundle"]


def test_a_bundle_this_script_did_not_list_is_refused_untouched(workspace, tmp_path):
    ws = workspace["ws"]
    write_record(ws, "stc", record("opensrm-stc", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                                   [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))
    out = tmp_path / "b"
    out.mkdir()
    (out / "my-backup.bundle").write_bytes(b"mine")
    with pytest.raises(r5_corpus.CorpusError):
        r5_corpus.write_bundles(list(build(ws).values()), ws, out, TAG)
    assert (out / "my-backup.bundle").read_bytes() == b"mine"
    assert r5_corpus.main(["--out", str(tmp_path / "out"), "--bundles", str(out), "--release-tag", TAG, "--archive-dir",
                           str(ws / ".claude"), "--workspace", str(ws), "--no-bd"]) == 2
    assert not (tmp_path / "out").exists()



def _member(ws: Path, name: str, files: dict[str, str]) -> Path:
    repo = ws / name
    repo.mkdir(parents=True)
    run(repo, "init", "-q")
    commit(repo, files, "init")
    return repo


def test_a_path_naming_a_member_outside_the_record_is_cross_repo(tmp_path):
    # Record repos nthlayer and nthlayer-workers; nthlayer-common is another
    # member. Its CLAUDE.md must not land in nthlayer, whose tree also has one.
    ws = tmp_path / "eco"
    for name in ("nthlayer", "nthlayer-workers", "nthlayer-common"):
        _member(ws, name, {"CLAUDE.md": f"{name}\n", "pyproject.toml": "x\n"})
    repos = {n: {"path": ws / n, "head": run(ws / n, "rev-parse", "HEAD")} for n in ("nthlayer", "nthlayer-workers")}
    files = {n: r5_corpus.tree_paths(st["path"], st["head"]) for n, st in repos.items()}
    w = r5_corpus.Workspace(ws)
    assert r5_corpus.assign("nthlayer-common/CLAUDE.md", repos, files, w)[0] is None
    assert r5_corpus.assign("nthlayer-common/pyproject.toml", repos, files, w)[0] is None
    # An absolute path into a record repo, file not (yet) in its tree, is that repo's.
    assert r5_corpus.assign(f"{ws}/nthlayer-workers/src/new.py", repos, files, w) == \
        ("nthlayer-workers", "src/new.py", False)
    # The bare repo after the workspace path: that repo, no file.
    assert r5_corpus.assign(f"{ws}/nthlayer-workers", repos, files, w) == ("nthlayer-workers", None, False)
    # The workspace's own top-level file names no record repo: cross-repo.
    assert r5_corpus.assign(f"{ws}/CLAUDE.md", repos, files, w)[0] is None


def test_a_worktree_of_a_record_repo_is_that_repo(tmp_path):
    ws = tmp_path / "eco"
    a = _member(ws, "alpha", {"a.py": "1\n", "shared.md": "a\n"})
    _member(ws, "beta", {"b.py": "1\n", "shared.md": "b\n"})
    run(a, "worktree", "add", "-q", str(ws / "alpha-fix"))
    repos = {n: {"path": ws / n, "head": run(ws / n, "rev-parse", "HEAD")} for n in ("alpha", "beta")}
    files = {n: r5_corpus.tree_paths(st["path"], st["head"]) for n, st in repos.items()}
    assert r5_corpus.assign("alpha-fix/shared.md", repos, files, r5_corpus.Workspace(ws)) == \
        ("alpha", "shared.md", True)


@pytest.mark.parametrize("assets", [["../outside.bundle"], ["/abs/x.bundle"], [3]])
def test_a_manifest_listing_a_non_plain_asset_is_refused(tmp_path, assets):
    (tmp_path / "bundles.json").write_text(json.dumps({"bundles": [{"asset": a} for a in assets]}))
    with pytest.raises(r5_corpus.CorpusError):
        r5_corpus.previous_assets(tmp_path)



def test_the_first_workspace_directory_in_a_path_decides_not_an_inner_one(tmp_path):
    # generate holds examples/opensrm/ and .claude/, both named like
    # workspace directories; a path through them stays generate's.
    ws = tmp_path / "eco"
    _member(ws, "opensrm", {"spec.md": "s\n"})
    _member(ws, "nthlayer-common", {"lib.py": "l\n"})
    _member(ws, "nthlayer-generate", {"examples/opensrm/batch.yaml": "b\n", ".claude/settings.json": "{}\n",
                                      "x.py": "x\n"})
    (ws / ".claude").mkdir()
    w = r5_corpus.Workspace(ws)
    for names in (("nthlayer-generate", "opensrm"), ("nthlayer-generate", "nthlayer-common")):
        repos = {n: {"path": ws / n, "head": run(ws / n, "rev-parse", "HEAD")} for n in names}
        files = {n: r5_corpus.tree_paths(st["path"], st["head"]) for n, st in repos.items()}
        assert r5_corpus.assign("nthlayer-generate/examples/opensrm/batch.yaml", repos, files, w) == \
            ("nthlayer-generate", "examples/opensrm/batch.yaml", True)
        assert r5_corpus.assign(f"{ws}/nthlayer-generate/.claude/settings.json", repos, files, w) == \
            ("nthlayer-generate", ".claude/settings.json", True)
        # Exactly in one tree wins before the workspace-directory rule, which
        # would read the workspace's own .claude/ and give cross-repo.
        assert r5_corpus.assign(".claude/settings.json", repos, files, w) == \
            ("nthlayer-generate", ".claude/settings.json", True)



# --- blocking counts, parts, summary fields -----------------------------------

def test_a_critical_only_record_counts_its_critical(workspace):
    ws = workspace["ws"]
    write_record(ws, "crit", record("opensrm-crit", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                                    [("correctness", {"critical": 1, "important": 0, "minor": 0}, None)]))
    assert build(ws)["opensrm-crit"]["meta"]["blocking_findings"] == 1


def test_a_record_stem_s_suffix_is_its_part(workspace):
    ws = workspace["ws"]
    write_record(ws, "aaa-ckptA", record("opensrm-aaa", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                                         [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))
    meta = build(ws)["opensrm-aaa-ckptA"]["meta"]
    assert (meta["record"], meta["part"]) == ("aaa-ckptA", "ckptA")


def test_the_summary_counts_unknown_blocking_counts_cross_repo_once_and_derived(workspace, tmp_path, capsys):
    ws = workspace["ws"]
    rng = {"base": workspace["base"], "head": workspace["head"]}
    # A v1 record with totals only: blocking count unknown.
    (ws / ".claude" / "r5-state-unk-completed.json").write_text(json.dumps(
        {"version": 1, "target_bead": "opensrm-unk", "dry_run": False, "passes": ["correctness"],
         "diff_range": {"demo": rng},
         "audit_trail": [{"ts": "2000-01-01T00:00:01Z", "event": "pass_started", "pass": "correctness"}],
         "completed_passes": [{"name": "correctness", "findings_count_initial": 2, "fix_iterations": 0}]}))
    # A derived entry (opensrm-eee's shape): its finding is located.
    write_record(ws, "eee", record("opensrm-eee", {"demo": rng},
                                   [("correctness", {"critical": 0, "important": 1, "minor": 0}, workspace["fix"])]))
    # A two-repo record whose finding no single repo holds: listed in both
    # sub-entries, counted once.
    run(ws, "clone", "-q", str(workspace["repo"]), str(ws / "demo2"))
    stamps = write_record(ws, "xrp", record("opensrm-xrp", {"demo": rng, "demo2": rng},
                                            [("correctness", {"critical": 0, "important": 1, "minor": 1}, None)]))
    private = private_archive(tmp_path / "p", "r5-state-xrp-completed.json", "correctness", stamps[0])
    (private / "briefs").mkdir()
    (private / "briefs" / "xrp.md").write_text("Review the diff.\n")
    (private / "briefs" / "index.json").write_text(json.dumps({"xrp": {}}))
    assert r5_corpus.main(["--out", str(tmp_path / "out"), "--bundles", str(tmp_path / "b"), "--release-tag", TAG,
                           "--archive-dir", str(ws / ".claude"),
                           "--workspace", str(ws), "--private-dir", str(tmp_path / "p"), "--no-bd"]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["blocking_findings_unknown"] == 1
    assert summary["located_findings"]["cross_repo"] == 1
    # Four entries over three beads; xrp's two sub-entries share one bead.
    assert (summary["entries"], summary["beads"]) == (4, 3)
    assert summary["fidelity"] == {"recorded": {"entries": 2, "beads": 1},
                                   "derived": {"entries": 1, "beads": 1},
                                   "counts_only": {"entries": 1, "beads": 1}}
    assert summary["located_findings"]["total"] == 1  # eee's derived finding; xrp's is cross-repo
    # eee's derived finding has a path, in its tree.
    assert summary["located_findings"]["path_not_in_tree"] == 0
    assert summary["located_findings"]["no_path"] == 0  # eee's finding has a path
    # Blocking counts None (unk), 1 (eee), 2 and 2 (xrp's two sub-entries):
    # an unknown count is not clean.
    assert summary["clean_entries"] == 0
    assert summary["located_findings"]["no_range"] == 0  # eee's finding has its hunk's lines
    # xrp's brief came from the reviewer's prompt, in both sub-entries.
    assert summary["reviewer_prompts"] == ["opensrm-xrp-demo", "opensrm-xrp-demo2"]
    assert summary["bundles"] == {name: (tmp_path / "b" / f"{name}.bundle").stat().st_size
                                  for name in ("demo", "demo2")}
    assert summary["unavailable"] == []


def test_a_fix_commit_two_record_repos_hold_names_no_repo(workspace, tmp_path):
    clone = tmp_path / "clone"
    run(tmp_path, "clone", "-q", str(workspace["repo"]), str(clone))
    repos = {"demo": {"path": workspace["repo"], "head": workspace["head"]},
             "clone": {"path": clone, "head": workspace["head"]}}
    assert r5_corpus._fix_repo({"fix_repo": None, "fix_commit": workspace["fix"]}, repos) is None
    # A logged record repo decides, where the commit alone cannot.
    assert r5_corpus._fix_repo({"fix_repo": "demo", "fix_commit": workspace["fix"]}, repos) == "demo"


def test_each_manifest_item_carries_the_release_tag(workspace, tmp_path):
    ws = workspace["ws"]
    write_record(ws, "tag", record("opensrm-tag", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                                   [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))
    r5_corpus.write_bundles(list(build(ws).values()), ws, tmp_path / "b", TAG)
    manifest = json.loads((tmp_path / "b" / "bundles.json").read_text())
    assert [i["release_tag"] for i in manifest["bundles"]] == [manifest["release_tag"]] == [TAG]
    assert manifest["repository"] == "rsionnach/nthlayer"  # spec v1.3: front-door release assets



def test_the_summary_lists_unavailable_entries(workspace, capsys):
    ws = workspace["ws"]
    rng = {"base": workspace["base"], "head": workspace["head"]}
    write_record(ws, "una", record("opensrm-una", {"demo": rng, "missing": rng},
                                   [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))
    assert r5_corpus.main(["--out", str(ws / "out"), "--archive-dir", str(ws / ".claude"),
                           "--workspace", str(ws), "--no-bd"]) == 0
    assert json.loads(capsys.readouterr().out)["unavailable"] == ["opensrm-una-missing"]


def test_a_worktree_two_record_repos_share_names_neither(tmp_path):
    # alpha and its worktree alpha-wt are both record repos (one git common
    # dir); a path through a third worktree cannot say which one it is.
    ws = tmp_path / "eco"
    a = _member(ws, "alpha", {"a.py": "1\n"})
    _member(ws, "beta", {"b.py": "1\n"})
    run(a, "worktree", "add", "-q", str(ws / "alpha-wt"))
    run(a, "worktree", "add", "-q", "-b", "third", str(ws / "alpha-third"))
    w = r5_corpus.Workspace(ws)
    assert w.repo_of("alpha-third", {"alpha": {}, "alpha-wt": {}}) is None
    assert w.repo_of("alpha-third", {"alpha": {}, "beta": {}}) == "alpha"



def test_the_manifest_goes_beside_the_entries_and_only_with_bundles(workspace, tmp_path):
    ws = workspace["ws"]
    write_record(ws, "mfs", record("opensrm-mfs", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                                   [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))
    out, bundles = tmp_path / "out", tmp_path / "b"
    args = ["--out", str(out), "--archive-dir", str(ws / ".claude"), "--workspace", str(ws), "--no-bd"]
    assert r5_corpus.main(args + ["--bundles", str(bundles), "--release-tag", TAG]) == 0
    assert (out / "bundles.json").read_bytes() == (bundles / "bundles.json").read_bytes()
    # A later run without --bundles would drop the committed record of a
    # published release, which a fresh --bundles is checked against: refused.
    kept = (out / "bundles.json").read_bytes()
    assert r5_corpus.main(args) == 2
    assert (out / "bundles.json").read_bytes() == kept
    # One directory for both is refused before anything is written.
    before = {f.name: f.read_bytes() for f in bundles.iterdir()}
    assert r5_corpus.main(["--out", str(bundles)] + args[2:] + ["--bundles", str(bundles), "--release-tag", TAG]) == 2
    assert {f.name: f.read_bytes() for f in bundles.iterdir()} == before


def _workflow_triggers(text):
    """The `on:` triggers of a workflow, as {event: {key: [values]}}, read with
    the standard library: flow (`[a, b]`) and block (`- a`) lists alike, and the
    scalar and list forms of `on:` itself."""
    lines = [_strip_comment(line) for line in text.splitlines()]
    i = next(n for n, line in enumerate(lines) if line.startswith(("on:", '"on":', "'on':")))
    inline = lines[i].split(":", 1)[1].strip()
    if inline:
        assert not inline.startswith("{"), "a flow-mapping on: is not read here; write it as a block"
        return {e: {} for e in _flow(inline)}
    events, event_indent, event, key = {}, {}, None, None
    for body in lines[i + 1:]:
        if not body.strip():
            continue
        indent = len(body) - len(body.lstrip())
        if indent == 0 and not body.startswith("- "):
            break  # the next top-level key; a column-0 "- " is still an on: item
        item = body.strip()
        if event is None or indent <= event_indent[event]:
            event = item[2:] if item.startswith("- ") else item  # a block-sequence on:
            event = event.split(":", 1)[0].strip()
            events[event], event_indent[event] = {}, indent
            key = None
            continue
        if item.startswith("- ") and key is not None:
            events[event][key].append(item[2:].strip().strip("'\""))
        else:
            assert ":" in item, f"unread on: line {item!r}"
            key, value = (part.strip() for part in item.split(":", 1))
            key = key.strip("'\"")
            events[event][key] = _flow(value) if value else []
    # An unrecognised shape must fail the guard, not pass it with odd names.
    assert events and all(e.replace("_", "").isalpha() and e.islower() for e in events), sorted(events)
    return events


def _strip_comment(line):
    # A comment is a whole-line `#` or a ` #` after a value; a `#` with no space
    # before it is part of the value, as in YAML.
    if line.lstrip().startswith("#"):
        return ""
    return line.split(" #")[0].rstrip()


def _flow(value):
    return [v.strip().strip("'\"") for v in value.strip("[]").split(",") if v.strip()]


def test_workflow_trigger_parse_reads_every_list_form():
    assert _workflow_triggers("on: release\n") == {"release": {}}
    assert _workflow_triggers("on: [push, pull_request]\n") == {"push": {}, "pull_request": {}}
    assert _workflow_triggers("on:\n  - push\n  - release\njobs:\n") == {"push": {}, "release": {}}
    assert _workflow_triggers("on:\n- push\n- release\njobs:\n") == {"push": {}, "release": {}}
    with pytest.raises(AssertionError):
        _workflow_triggers("on:\njobs:\n")
    assert _workflow_triggers("on:\n  push:\n    'tags': [a]\n") == {"push": {"tags": ["a"]}}
    with pytest.raises(AssertionError):
        _workflow_triggers("on:\n  push:\n    tags:\n      [a]\n")
    assert _workflow_triggers("on:\n  push:\n# note\n    branches: [main]\n  release:\njobs:\n") == {
        "push": {"branches": ["main"]}, "release": {}}
    with pytest.raises(AssertionError):
        _workflow_triggers("on: {push: {tags: [x]}}\n")
    assert _workflow_triggers("on:\n  push:\n    tags: ['corpus-v*', \"x\"]\njobs:\n") == {
        "push": {"tags": ["corpus-v*", "x"]}}
    assert _workflow_triggers("on:\n  push:\n    tags:\n      - 'meta-v*'  # c\n  workflow_dispatch:\n") == {
        "push": {"tags": ["meta-v*"]}, "workflow_dispatch": {}}


CORPUS_TAGS = ("corpus-v1", "corpus-v2", "corpus-v10", "corpus-v123")


def _corpus_tag_firings(text):
    """The triggers in a workflow that a corpus-v<N> release would start. A
    `release` trigger fires on any release, a `create` on any new tag, an
    unfiltered push on any tag, and a tag filter on a matching one."""
    fires = []
    for event, keys in _workflow_triggers(text).items():
        if event in ("release", "create"):
            fires.append(event)
        if event != "push":
            continue
        patterns = keys.get("tags", []) + keys.get("tags-ignore", [])
        assert not [p for p in patterns if "+" in p]  # fnmatch has no `+` quantifier; GitHub's filters do
        assert not [p for p in patterns if p.startswith("!")]  # nor does it model a `!` negation
        for tag in CORPUS_TAGS:
            if "tags" in keys and any(fnmatch.fnmatch(tag, p) for p in keys["tags"]):
                fires.append("push.tags")
            if "tags-ignore" in keys and not any(fnmatch.fnmatch(tag, p) for p in keys["tags-ignore"]):
                fires.append("push.tags-ignore")
        if not {"branches", "branches-ignore", "tags", "tags-ignore"} & set(keys):
            fires.append("push")  # unfiltered: runs on every tag
    return sorted(set(fires))


# GitHub Actions `on:` shapes (the workflow syntax reference), each with what a
# corpus-v<N> release would start.
@pytest.mark.parametrize("text,fires", [
    ("on:\n  release:\n    types: [published]\n", ["release"]),
    ("on: create\n", ["create"]),
    ("on: push\n", ["push"]),
    ("on:\n  push:\n    paths: ['docs/**']\n", ["push"]),  # path filters are not applied to tags
    ("on:\n  push:\n    tags: [corpus-v*]\n", ["push.tags"]),
    ("on:\n  push:\n    tags:\n      - '*-v*'\n", ["push.tags"]),
    ("on:\n  push:\n    tags: ['**']\n", ["push.tags"]),
    ("on:\n  push:\n    tags-ignore: [meta-v*]\n", ["push.tags-ignore"]),
    ("on:\n  push:\n    tags-ignore: [corpus-v*]\n", []),
    ("on:\n  push:\n    tags: [meta-v*]\n", []),
    ("on:\n  push:\n    branches: [main]\n  pull_request:\n", []),
])
def test_corpus_tag_firings_read_each_trigger(text, fires):
    assert _corpus_tag_firings(text) == fires


@pytest.mark.parametrize("pattern", ["'!corpus-v1'", "'[a-z]+-v*'"])
def test_corpus_tag_firings_refuse_a_pattern_fnmatch_cannot_model(pattern):
    with pytest.raises(AssertionError):
        _corpus_tag_firings(f"on:\n  push:\n    tags: [{pattern}]\n")


def test_no_workflow_runs_on_a_corpus_tag():
    # corpus-v* releases carry assets only (CLAUDE.md rule 4).
    workflows = sorted((HERE.parent / ".github" / "workflows").glob("*.y*ml"))
    assert workflows
    assert {wf.name: _corpus_tag_firings(wf.read_text()) for wf in workflows} == {wf.name: [] for wf in workflows}
    release = _workflow_triggers((HERE.parent / ".github" / "workflows" / "release.yml").read_text())
    assert release["push"]["tags"] == ["meta-v*"]  # the parse sees release.yml's filter


@pytest.mark.parametrize("tag", ["corpus-v0", "corpus-v01", "corpus-v", "corpus-v1a", "meta-v1", "release-12", "corpus-x12", "corpus-v١", 1, None])
def test_a_release_tag_outside_corpus_v_n_is_refused(tag):
    with pytest.raises(r5_corpus.CorpusError):
        r5_corpus.check_release_tag(tag)


def test_bundles_need_a_release_tag(workspace, tmp_path):
    ws = workspace["ws"]
    write_record(ws, "rt", record("opensrm-rt", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                                  [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))
    args = ["--out", str(tmp_path / "out"), "--archive-dir", str(ws / ".claude"), "--workspace", str(ws), "--no-bd",
            "--bundles", str(tmp_path / "b")]
    assert r5_corpus.main(args) == 2
    assert r5_corpus.main(args + ["--release-tag", "corpus-v01"]) == 2
    assert not (tmp_path / "b").exists() and not (tmp_path / "out").exists()
    assert r5_corpus.main(args + ["--release-tag", "corpus-v2"]) == 0
    manifest = json.loads((tmp_path / "out" / "bundles.json").read_text())
    assert manifest["release_tag"] == "corpus-v2"
    assert {b["url"].split("/")[-2] for b in manifest["bundles"]} == {"corpus-v2"}


def test_a_built_release_is_never_rebuilt_with_other_bundles(workspace, tmp_path):
    ws = workspace["ws"]
    rng = {"demo": {"base": workspace["base"], "head": workspace["head"]}}
    write_record(ws, "v1", record("opensrm-v1", rng, [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))
    out = tmp_path / "b"
    r5_corpus.write_bundles(list(build(ws).values()), ws, out, TAG)
    before = {f.name: f.read_bytes() for f in out.iterdir()}
    # The same corpus under the same tag rebuilds byte for byte, so it passes.
    r5_corpus.write_bundles(list(build(ws).values()), ws, out, TAG)
    assert {f.name: f.read_bytes() for f in out.iterdir()} == before
    # A changed corpus under that tag is refused, and leaves the built one as it was.
    write_record(ws, "v2", record("opensrm-v2", {"demo": {"base": workspace["fix"], "head": workspace["head"]}},
                                  [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))
    with pytest.raises(r5_corpus.CorpusError):
        r5_corpus.write_bundles(list(build(ws).values()), ws, out, TAG)
    assert {f.name: f.read_bytes() for f in out.iterdir()} == before
    # Under a new tag it builds.
    r5_corpus.write_bundles(list(build(ws).values()), ws, out, "corpus-v2")
    assert json.loads((out / "bundles.json").read_text())["release_tag"] == "corpus-v2"


@pytest.mark.parametrize("content", [
    # Each is a manifest write_bundles writes ({schema_version, repository,
    # release_tag, bundles}) with one thing wrong.
    '{"repository": "someone/else", "release_tag": "corpus-v1", "bundles": []}',
    '{"repository": "rsionnach/nthlayer", "release_tag": "corpus-v1", "bundles": {}}',
    '{"repository": "rsionnach/nthlayer", "release_tag": "corpus-v1"}',
    '{"repository": "rsionnach/nthlayer", "release_tag": "v1", "bundles": []}',
    '{"repository": "rsionnach/nthlayer", "bundles": []}',
    "not json", "[]"])
def test_a_foreign_manifest_in_out_is_refused(workspace, tmp_path, content):
    ws = workspace["ws"]
    write_record(ws, "fm", record("opensrm-fm", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                                  [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))
    out = tmp_path / "out"
    out.mkdir()
    (out / "bundles.json").write_text(content)
    assert r5_corpus.main(["--out", str(out), "--archive-dir", str(ws / ".claude"), "--workspace", str(ws),
                           "--no-bd", "--bundles", str(tmp_path / "b"), "--release-tag", TAG]) == 2
    assert (out / "bundles.json").read_text() == content and not list(out.glob("opensrm-*"))
    assert not (tmp_path / "b").exists()  # refused before anything is written


def test_two_spellings_of_one_existing_directory_are_refused(workspace, tmp_path):
    ws = workspace["ws"]
    write_record(ws, "sd", record("opensrm-sd", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                                  [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))
    real = tmp_path / "real"
    real.mkdir()
    (tmp_path / "link").symlink_to(real)
    assert r5_corpus.main(["--out", str(real), "--bundles", str(tmp_path / "link"), "--release-tag", TAG,
                           "--archive-dir", str(ws / ".claude"), "--workspace", str(ws), "--no-bd"]) == 2
    assert list(real.iterdir()) == []


def test_a_same_file_manifest_copy_is_refused_before_entries_go(workspace, tmp_path, monkeypatch):
    out = tmp_path / "out"
    entry = out / "opensrm-old"
    entry.mkdir(parents=True)
    monkeypatch.setattr(r5_corpus, "previous_entries", lambda _: [entry])
    def same(*_):
        raise r5_corpus.shutil.SameFileError("same")
    monkeypatch.setattr(r5_corpus.shutil, "copyfile", same)
    with pytest.raises(r5_corpus.CorpusError):
        r5_corpus.write_entries([], out, tmp_path / "b")
    assert entry.is_dir()


def test_a_fresh_build_cannot_republish_the_tag_the_entries_name(workspace, tmp_path):
    # --bundles is never committed, so the manifest beside the entries is what
    # remembers a published tag.
    ws = workspace["ws"]
    write_record(ws, "pub", record("opensrm-pub", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                                   [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))
    out = tmp_path / "out"
    base = ["--out", str(out), "--archive-dir", str(ws / ".claude"), "--workspace", str(ws), "--no-bd"]
    assert r5_corpus.main(base + ["--bundles", str(tmp_path / "b1"), "--release-tag", TAG]) == 0
    # The same corpus into a fresh --bundles reproduces the published bundles.
    assert r5_corpus.main(base + ["--bundles", str(tmp_path / "b2"), "--release-tag", TAG]) == 0
    published = (out / "bundles.json").read_bytes()
    write_record(ws, "pub2", record("opensrm-pub2", {"demo": {"base": workspace["fix"], "head": workspace["head"]}},
                                    [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))
    assert r5_corpus.main(base + ["--bundles", str(tmp_path / "b3"), "--release-tag", TAG]) == 2
    assert (out / "bundles.json").read_bytes() == published
    assert not list((tmp_path / "b3").glob("*.bundle"))
    assert r5_corpus.main(base + ["--bundles", str(tmp_path / "b4"), "--release-tag", "corpus-v2"]) == 0


def test_a_release_tag_without_bundles_is_refused(workspace, tmp_path):
    ws = workspace["ws"]
    write_record(ws, "nb", record("opensrm-nb", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                                  [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))
    assert r5_corpus.main(["--out", str(tmp_path / "out"), "--archive-dir", str(ws / ".claude"),
                           "--workspace", str(ws), "--no-bd", "--release-tag", TAG]) == 2
    assert not (tmp_path / "out").exists()


def test_a_killed_runs_staging_directory_is_cleared(workspace, tmp_path):
    ws = workspace["ws"]
    write_record(ws, "st", record("opensrm-st", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                                  [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))
    out = tmp_path / "b"
    (out / ".staging-killed").mkdir(parents=True)
    (out / ".staging-killed" / "demo.bundle").write_bytes(b"partial")
    r5_corpus.write_bundles(list(build(ws).values()), ws, out, TAG)
    assert not list(out.glob(".staging-*"))


def test_an_older_tag_than_a_known_manifest_is_refused(workspace, tmp_path):
    ws = workspace["ws"]
    write_record(ws, "old", record("opensrm-old", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                                   [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))
    out = tmp_path / "out"
    base = ["--out", str(out), "--archive-dir", str(ws / ".claude"), "--workspace", str(ws), "--no-bd"]
    assert r5_corpus.main(base + ["--bundles", str(tmp_path / "b1"), "--release-tag", "corpus-v2"]) == 0
    committed = (out / "bundles.json").read_bytes()
    # An old command replayed into a fresh --bundles, against the committed v2.
    assert r5_corpus.main(base + ["--bundles", str(tmp_path / "b2"), "--release-tag", "corpus-v1"]) == 2
    assert (out / "bundles.json").read_bytes() == committed
    assert not list((tmp_path / "b2").glob("*.bundle"))
    # And against a --bundles manifest at a later N.
    with pytest.raises(r5_corpus.CorpusError):
        r5_corpus.write_bundles(list(build(ws).values()), ws, tmp_path / "b1", "corpus-v1")


@pytest.mark.parametrize("manifest", [
    {"repository": "rsionnach/nthlayer", "release_tag": "corpus-v1", "bundles": ["x"]},
    {"repository": "rsionnach/nthlayer", "release_tag": "v1", "bundles": []},
    {"repository": "rsionnach/nthlayer", "release_tag": 1, "bundles": []},
])
def test_a_malformed_out_manifest_is_refused_not_a_traceback(workspace, tmp_path, manifest):
    ws = workspace["ws"]
    write_record(ws, "mal", record("opensrm-mal", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                                   [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))
    out = tmp_path / "out"
    out.mkdir()
    (out / "bundles.json").write_text(json.dumps(manifest))
    assert r5_corpus.main(["--out", str(out), "--archive-dir", str(ws / ".claude"), "--workspace", str(ws),
                           "--no-bd", "--bundles", str(tmp_path / "b"), "--release-tag", TAG]) == 2


@pytest.mark.parametrize("kind", ["symlink", "directory"])
def test_a_manifest_that_is_not_a_plain_file_is_refused(workspace, tmp_path, kind):
    ws = workspace["ws"]
    write_record(ws, "nf", record("opensrm-nf", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                                  [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))
    out, target = tmp_path / "out", tmp_path / "elsewhere.json"
    out.mkdir()
    good = json.dumps({"repository": "rsionnach/nthlayer", "release_tag": TAG, "bundles": []})
    target.write_text(good)
    if kind == "symlink":
        (out / "bundles.json").symlink_to(target)
    else:
        (out / "bundles.json").mkdir()
    assert r5_corpus.main(["--out", str(out), "--archive-dir", str(ws / ".claude"), "--workspace", str(ws),
                           "--no-bd", "--bundles", str(tmp_path / "b"), "--release-tag", TAG]) == 2
    assert target.read_text() == good and not (tmp_path / "b").exists()


def test_two_case_spellings_of_one_directory_are_refused(workspace, tmp_path, monkeypatch):
    """./real and ./REAL on a case-insensitive disk: resolve() keeps the two
    spellings apart and only os.path.samefile says they are one directory.
    A case-sensitive disk cannot make that pair, so the pair here is two real
    directories that os.path.samefile, by its contract (the same device and
    inode), reports as one (opensrm-6kqs.9: this test used to skip on Linux).
    Their names are not case variants, so the test runs on either kind of
    disk: on a case-insensitive one ./REAL would already be ./real."""
    real, upper = tmp_path / "real", tmp_path / "spelled-otherwise"
    real.mkdir()
    upper.mkdir()
    assert real.resolve() != upper.resolve()  # the resolve() comparison alone misses it
    pair = {str(real), str(upper)}
    samefile = r5_corpus.os.path.samefile
    monkeypatch.setattr(r5_corpus.os.path, "samefile",
                        lambda a, b: {str(a), str(b)} == pair or samefile(a, b))
    ws = workspace["ws"]
    write_record(ws, "cs", record("opensrm-cs", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                                  [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))
    assert r5_corpus.main(["--out", str(real), "--bundles", str(upper), "--release-tag", TAG,
                           "--archive-dir", str(ws / ".claude"), "--workspace", str(ws), "--no-bd"]) == 2
    assert list(real.iterdir()) == [] and list(upper.iterdir()) == []


def test_one_new_directory_for_both_is_refused_before_it_is_created(workspace, tmp_path):
    # samefile needs both to exist; a directory neither run had made is caught
    # by comparing resolved paths, before write_bundles creates it.
    ws = workspace["ws"]
    write_record(ws, "nd", record("opensrm-nd", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                                  [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))
    d = tmp_path / "d"
    assert r5_corpus.main(["--out", str(d), "--bundles", str(d), "--release-tag", TAG,
                           "--archive-dir", str(ws / ".claude"), "--workspace", str(ws), "--no-bd"]) == 2
    assert not d.exists()


def test_a_recorded_claim_is_masked(workspace, tmp_path):
    ws = workspace["ws"]
    rec = record("opensrm-cl", {"demo": {"base": workspace["base"][:7], "head": workspace["head"][:7]}},
                 [("correctness", {"critical": 0, "important": 1, "minor": 1}, workspace["fix"])])
    stamps = write_record(ws, "cl", rec)
    scratch = "/private/tmp/claude-501/-Users-rob-eco/6fd1c2a0-1b2c-4d5e-8f90-0123456789ab/scratchpad/p.txt"
    report = REPORT.replace("third field.", f"third field (probe in {scratch}).")
    extraction = [dict(EXTRACTION[0], claim=f"drops c on the write path, so a saved record loses its third"
                                            f" field (probe in {scratch})."), EXTRACTION[1]]
    private = private_archive(tmp_path / "p", "r5-state-cl-completed.json", "correctness", stamps[0],
                              report=report, extraction=extraction)
    e = build(ws, private)["opensrm-cl"]
    assert e["meta"]["fidelity"] == "recorded"
    (f,) = e["recorded"]["rounds"][0]["findings"]
    assert f["claim"].endswith("(probe in <claude-tmp>/scratchpad/p.txt).")


@pytest.mark.parametrize("brief", [
    "see /Users/rob/notes.txt",                       # a path ~ masking would have caught
    "under /private/var/folders/x/T/claude-501/-Users-rob-eco/s",  # a temp root it does not know
    "probe in /private/tmp/claude-501/-Users-rob-\neco/s",       # a slug split by a line wrap
])
def test_an_entry_still_naming_home_is_refused(monkeypatch, brief):
    monkeypatch.setattr(r5_corpus.Path, "home", classmethod(lambda cls: Path("/Users/rob")))
    entry = {"meta": {"entry": "opensrm-x"}, "brief": brief, "recorded": {"rounds": []}}
    clean = {"meta": {"entry": "opensrm-y"}, "brief": "see ~/notes.txt", "recorded": {"rounds": []}}
    assert r5_corpus.local_path_leaks([entry, clean]) == ["opensrm-x"]
    claim = {"meta": {"entry": "opensrm-z"}, "brief": None,
             "recorded": {"rounds": [{"findings": [{"claim": "in /Users/rob/x"}]}]}}
    assert r5_corpus.local_path_leaks([claim]) == ["opensrm-z"]


def test_a_non_ascii_home_in_a_claim_is_refused(monkeypatch):
    monkeypatch.setattr(r5_corpus.Path, "home", classmethod(lambda cls: Path("/Users/josé")))
    claim = {"meta": {"entry": "opensrm-z"}, "brief": None,
             "recorded": {"rounds": [{"findings": [{"claim": "in /Users/josé/x"}]}]}}
    assert r5_corpus.local_path_leaks([claim]) == ["opensrm-z"]


def test_main_refuses_to_publish_a_leaking_entry(workspace, tmp_path, monkeypatch):
    ws = workspace["ws"]
    write_record(ws, "lk", record("opensrm-lk", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                                  [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))
    monkeypatch.setattr(r5_corpus, "local_path_leak_forms", lambda entries: {"opensrm-lk": [("brief.md", "home_path")]})
    out = tmp_path / "out"
    assert r5_corpus.main(["--out", str(out), "--archive-dir", str(ws / ".claude"), "--workspace", str(ws),
                           "--no-bd"]) == 2
    assert not out.exists()


def test_a_home_of_root_names_nobody(monkeypatch):
    monkeypatch.setattr(r5_corpus.Path, "home", classmethod(lambda cls: Path("/")))
    entry = {"meta": {"entry": "opensrm-x"}, "brief": "/x-y and a-b", "recorded": {"rounds": []}}
    assert r5_corpus.local_path_leaks([entry]) == []


# --- mutation coverage (opensrm-6kqs.9) ---------------------------------------
# Each test below kills a mutant of r5_corpus.py that the suite above let
# through; the expected values are read off the inputs (spec section 6's
# entry fields, the archive's audit-trail shape), not off the script.

def _clean_record(ws: Path, workspace: dict, stem: str, bead: str) -> None:
    write_record(ws, stem, record(bead, {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                                  [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))


def test_a_failing_git_command_is_refused_or_gives_no_output(workspace):
    repo = workspace["repo"]
    # "rev-parse <name>" echoes the name on stdout even as it fails.
    with pytest.raises(r5_corpus.CorpusError):
        r5_corpus.git(repo, "rev-parse", "no-such-rev")
    assert r5_corpus.git(repo, "rev-parse", "no-such-rev", check=False) == ""


def test_an_inherited_git_variable_does_not_reach_the_bundle(workspace, tmp_path, monkeypatch):
    # GIT_DEFAULT_HASH is no repo-locating variable and nothing pins it, so
    # only isolation keeps the scratch repository a SHA-1 one.
    ws = workspace["ws"]
    _clean_record(ws, workspace, "ghv", "opensrm-ghv")
    r5_corpus.write_bundles(list(build(ws).values()), ws, tmp_path / "plain", TAG)
    monkeypatch.setenv("GIT_DEFAULT_HASH", "sha256")
    r5_corpus.write_bundles(list(build(ws).values()), ws, tmp_path / "inherited", TAG)
    assert (tmp_path / "plain" / "demo.bundle").read_bytes() == (tmp_path / "inherited" / "demo.bundle").read_bytes()


def test_a_finding_s_defaults_and_fingerprint_use_the_schema_lens():
    # Section 6: an archived finding is asserted, no regression, no
    # closure, no status; the fingerprint is over the schema's lens name.
    f = r5_corpus.finding("edge-cases", "IMPORTANT", "a.py", 3, 4, "a claim")
    assert (f["evidence"], f["fix"], f["resolves"], f["regression"], f["status"]) == (None, None, None, False, None)
    assert f["fingerprint"] == r5_corpus.r5_findings.fingerprint("edge_cases", "a.py", "a claim")


def test_an_extraction_ending_before_it_starts_is_refused():
    backwards = [dict(EXTRACTION[0], start_line=2, end_line=1)]
    report = REPORT.replace("`app.py:2`", "`app.py:1-2`")
    assert r5_corpus.check_extraction(report, [dict(EXTRACTION[0], start_line=1, end_line=2)]) == []
    assert r5_corpus.check_extraction(report, backwards) == ["0: end_line before start_line"]


def test_a_recorded_finding_carries_its_handback_and_tree_flag_and_no_repo_tag(workspace, tmp_path):
    ws = workspace["ws"]
    rec = record("opensrm-hbk", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                 [("correctness", {"critical": 0, "important": 1, "minor": 1}, None)])
    stamps = write_record(ws, "hbk", rec)
    private = private_archive(tmp_path / "p", "r5-state-hbk-completed.json", "correctness", stamps[0])
    (f,) = build(ws, private)["opensrm-hbk"]["recorded"]["rounds"][0]["findings"]
    assert f["handback_sha256"] == hashlib.sha256(REPORT.encode()).hexdigest()
    assert (f["path"], f["path_in_tree"], f["reported_path"]) == ("app.py", True, "app.py")
    assert "_repo" not in f
    # A path the head tree does not hold is kept, and flagged.
    gone = REPORT.replace("`app.py:2`", "`gone.py:2`")
    private = private_archive(tmp_path / "p2", "r5-state-hbk-completed.json", "correctness", stamps[0],
                              report=gone, extraction=[dict(EXTRACTION[0], path="gone.py"), EXTRACTION[1]])
    (f,) = build(ws, private)["opensrm-hbk"]["recorded"]["rounds"][0]["findings"]
    assert (f["path"], f["path_in_tree"]) == ("gone.py", False)


def test_a_brief_file_its_index_does_not_list_is_not_the_reviewer_s(tmp_path):
    private = tmp_path / "p"
    (private / "briefs").mkdir(parents=True)
    (private / "index.json").write_text(json.dumps({"pairings": []}))
    (private / "briefs" / "kkk.md").write_text("an unindexed brief\n")
    (private / "briefs" / "index.json").write_text(json.dumps({"other": {"sha256": "x"}}))
    assert r5_corpus.PrivateArchive(private).brief("kkk") is None


def test_the_archive_s_logged_fix_repo_is_kept():
    trail = [{"ts": "t1", "event": "findings_received", "pass": "correctness",
              "counts": {"critical": 0, "important": 1, "minor": 0}},
             {"ts": "t2", "event": "commit_made", "sha": "abc1234", "repo": "nthlayer-common"}]
    (r,) = r5_corpus.reviews({"version": 2, "target_bead": "b", "audit_trail": trail})
    assert (r["fix_commit"], r["fix_repo"]) == ("abc1234", "nthlayer-common")


def test_an_advisory_finding_needs_no_extraction_or_derivation(workspace):
    # Correctness's IMPORTANT derives from its fix; excellence's, advisory
    # in a v2 record, has no fix and must not pull the record to counts_only.
    ws = workspace["ws"]
    write_record(ws, "adv", record("opensrm-adv", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                                   [("correctness", {"critical": 0, "important": 1, "minor": 0}, workspace["fix"]),
                                    ("excellence", {"critical": 0, "important": 1, "minor": 0}, None)]))
    e = build(ws)["opensrm-adv"]
    assert (e["meta"]["fidelity"], e["meta"]["blocking_findings"]) == ("derived", 1)
    assert [r["findings"] is None for r in e["recorded"]["rounds"]] == [False, True]


def test_another_bullet_ends_a_severity_bullet_and_spacing_is_one_space():
    assert r5_corpus.severity_bullets("- IMPORTANT: one\n- a note\n") == [("IMPORTANT", "one")]
    assert r5_corpus.severity_bullets("- IMPORTANT: drops c  \n  on write\n") == [("IMPORTANT", "drops c on write")]


def _fix_in(workspace: dict, files: dict, message: str, stem: str) -> dict:
    ws = workspace["ws"]
    fix = commit(workspace["repo"], files, message)
    write_record(ws, stem, record(f"opensrm-{stem}", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                                  [("correctness", {"critical": 0, "important": 1, "minor": 0}, fix)]))
    return build(ws)[f"opensrm-{stem}"]


def test_a_bullet_naming_a_changed_file_by_its_base_name_gets_that_path(workspace):
    e = _fix_in(workspace, {"src/pkg/loader.py": "x = 1\n", "other.py": "x = 2\n"},
                "r5(correctness): 1 finding\n\n- IMPORTANT: loader.py skips the last row\n", "bsn")
    assert e["meta"]["fidelity"] == "derived"
    assert [f["path"] for f in e["recorded"]["rounds"][0]["findings"]] == ["src/pkg/loader.py"]


def test_a_bullet_naming_no_file_of_a_one_file_fix_gets_that_file(workspace):
    e = _fix_in(workspace, {"app.py": "a = 1\nb = 3\nc = 4\nd = 5\n"},
                "r5(correctness): 1 finding\n\n- IMPORTANT: the write path drops d\n", "one")
    assert e["meta"]["fidelity"] == "derived"
    (f,) = e["recorded"]["rounds"][0]["findings"]
    assert (f["path"], f["start_line"], f["end_line"]) == ("app.py", 4, 4)


def test_an_empty_bullet_is_not_derived(workspace):
    e = _fix_in(workspace, {"app.py": "a = 1\nb = 3\nc = 5\n"}, "r5(correctness): 1 finding\n\n- IMPORTANT:\n", "emp")
    assert e["meta"]["fidelity"] == "counts_only"


def test_a_hunk_s_span_runs_to_its_last_line(workspace):
    repo = workspace["repo"]
    # The workspace's last commit ends app.py at line 3; lines 4 and 5 are new.
    sha = commit(repo, {"app.py": "a = 1\nb = 3\nc = 4\nd = 5\ne = 6\n"}, "two lines")
    assert r5_corpus.changed_span(repo, sha, "app.py") == (4, 5)


def test_bead_steps_sum_the_bead_s_records(workspace):
    # A bead gated at two checkpoints: each entry carries its record's steps
    # and the bead's, which is their sum (r5_baseline.bead_steps).
    ws = workspace["ws"]
    rng = {"demo": {"base": workspace["base"], "head": workspace["head"]}}
    small = record("opensrm-stp", rng, [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)])
    large = record("opensrm-stp", rng, [("correctness", {"critical": 0, "important": 1, "minor": 0}, None),
                                        ("correctness", {"critical": 0, "important": 0, "minor": 0}, None),
                                        ("edge-cases", {"critical": 0, "important": 0, "minor": 0}, None)])
    steps = {}
    for stem, rec in (("stp-checkpointA", small), ("stp-checkpointB", large)):
        write_record(ws, stem, rec)
        steps[stem] = r5_corpus.r5_baseline.analyse_record(rec)["sequential_steps"]
    assert steps["stp-checkpointA"] != steps["stp-checkpointB"]
    entries = build(ws)
    for stem in steps:
        meta = entries[f"opensrm-{stem}"]["meta"]
        assert meta["record_sequential_steps"] == meta["sequential_steps"] == steps[stem]
        assert meta["bead_sequential_steps"] == sum(steps.values())


def test_the_entry_carries_the_record_s_roster_and_baseline_steps(workspace):
    ws = workspace["ws"]
    rec = record("opensrm-ros", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                 [("correctness", {"critical": 0, "important": 0, "minor": 0}, None),
                  ("edge-cases", {"critical": 0, "important": 0, "minor": 0}, None)])
    write_record(ws, "ros", rec)
    row = r5_corpus.r5_baseline.analyse_record(rec)
    meta = build(ws)["opensrm-ros"]["meta"]
    assert meta["roster"] == {"record_version": 2, "passes": ["correctness", "edge-cases"]}
    assert {lens: v["steps"] for lens, v in meta["baseline"].items()} == \
        {lens: v["steps"] for lens, v in row["lenses"].items()}


def test_an_escaped_finding_names_the_commit_it_was_missed_at(workspace, monkeypatch):
    ws = workspace["ws"]
    _clean_record(ws, workspace, "esc", "opensrm-esc")
    monkeypatch.setattr(r5_corpus, "KNOWN_ESCAPES", {("opensrm-esc", "demo"): {
        "lens": "edge-cases", "severity": "CRITICAL", "path": "app.py", "start_line": 1,
        "end_line": 2, "at_commit": workspace["head"][:7], "claim": "b is never checked"}})
    (missed,) = build(ws)["opensrm-esc"]["recorded"]["escaped"]
    assert (missed["lens"], missed["at_commit"]) == ("edge_cases", workspace["head"][:7])


def test_a_round_names_its_lens_as_the_schema_does(workspace):
    ws = workspace["ws"]
    write_record(ws, "rnd", record("opensrm-rnd", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                                   [("edge-cases", {"critical": 0, "important": 0, "minor": 0}, None)]))
    assert [r["lens"] for r in build(ws)["opensrm-rnd"]["recorded"]["rounds"]] == ["edge_cases"]


@pytest.mark.parametrize("reported, expected", [
    (" loader.py\n", ("src/pkg/loader.py", True)),  # padded, as an extraction may carry it
    ("  ", (None, False)),                          # only whitespace: no path
    ("/pkg/loader.py", ("src/pkg/loader.py", True)),  # a leading "/" is removed like "./"
    ("/elsewhere/tmp/notes.py", ("notes.py", False)),  # a local path naming no repo: its name only
])
def test_a_reported_path_is_stripped_and_never_local(reported, expected):
    assert r5_corpus.repo_path(reported, {"src/pkg/loader.py", "notes.md"}, "demo") == expected


def test_a_longer_workspace_spelling_under_home_is_masked_whole(tmp_path, monkeypatch):
    # The workspace path is not published (6kqs.2's masking). Two spellings
    # of it, one a prefix of the other, both under home: unless the longer is
    # masked whole first, a tail of it ("self", "eco") is left behind.
    real = tmp_path / "home" / "eco"
    real.mkdir(parents=True)
    (real / "self").symlink_to(real)  # a spelling of the workspace one part longer than its resolved one
    monkeypatch.setattr(r5_corpus.Path, "home", classmethod(lambda cls: tmp_path / "home"))
    text = f"{real}/self/x.py and {real}/y.py and {tmp_path}/home/z.py"
    masked = r5_corpus.mask_workspace(text, real / "self")
    assert [part for part in (str(tmp_path), "eco", "self") if part in masked] == []
    assert [name for name in ("/x.py", "/y.py", "/z.py") if name in masked] == ["/x.py", "/y.py", "/z.py"]


def test_a_brief_from_a_plan_doc_is_the_first_that_names_the_bead(workspace):
    repo = workspace["repo"]
    plans = repo / "docs" / "superpowers" / "plans"
    plans.mkdir(parents=True)
    (plans / "2026-01-01-other.md").write_text("# plan for opensrm-zzz\n")
    (plans / "2026-02-01-pln.md").write_text("# plan for opensrm-pln\n")
    (plans / "2026-03-01-pln-more.md").write_text("# more for opensrm-pln\n")
    private = r5_corpus.PrivateArchive(None)
    assert r5_corpus.choose_brief("pln", "opensrm-pln", repo, private, use_bd=False) == \
        ("# plan for opensrm-pln\n", "plan_doc")


def test_a_bead_brief_carries_its_acceptance(tmp_path, monkeypatch):
    (tmp_path / "opensrm").mkdir()
    item = {"id": "opensrm-x", "title": "T", "description": "D", "acceptance_criteria": "A"}
    _fake_bd(monkeypatch, 0, stdout=json.dumps([item]))
    assert r5_corpus.bead_description("opensrm-x", tmp_path / "opensrm") == "# opensrm-x: T\n\nD\n\n## Acceptance\n\nA\n"


def test_an_entry_whose_base_is_gone_has_no_bundle(workspace, tmp_path):
    # A squash-merged branch's base can be garbage-collected: the entry is
    # unavailable and the bundle leaves it out rather than guess a tree.
    ws = workspace["ws"]
    write_record(ws, "gon", record("opensrm-gon", {"demo": {"base": "0" * 40, "head": workspace["head"]}},
                                   [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))
    _clean_record(ws, workspace, "hav", "opensrm-hav")
    entries = list(build(ws).values())
    r5_corpus.write_bundles(entries, ws, tmp_path / "b", TAG)
    metas = {e["meta"]["entry"]: e["meta"] for e in entries}
    assert metas["opensrm-gon"]["unavailable"] and metas["opensrm-gon"]["bundle"] is None
    assert metas["opensrm-gon"]["synthetic_head"] is None
    assert metas["opensrm-hav"]["bundle"]["repo"] == "demo"


def test_an_entry_whose_meta_names_another_entry_is_not_ours(tmp_path):
    out = tmp_path / "out"
    (out / "opensrm-a").mkdir(parents=True)
    (out / "opensrm-a" / "meta.json").write_text(json.dumps({"schema_version": 1, "entry": "opensrm-b"}))
    with pytest.raises(r5_corpus.CorpusError):
        r5_corpus.write_entries([], out)
    assert (out / "opensrm-a" / "meta.json").exists()


def test_main_reads_the_private_archive_under_the_archive_dir(workspace, tmp_path):
    ws = workspace["ws"]
    _clean_record(ws, workspace, "pvd", "opensrm-pvd")
    private = ws / ".claude" / "r5-handbacks"
    (private / "briefs").mkdir(parents=True)
    (private / "index.json").write_text(json.dumps({"pairings": []}))
    (private / "briefs" / "pvd.md").write_text("Review the diff.\n")
    (private / "briefs" / "index.json").write_text(json.dumps({"pvd": {"sha256": "x"}}))
    out = tmp_path / "out"
    assert r5_corpus.main(["--out", str(out), "--archive-dir", str(ws / ".claude"), "--workspace", str(ws),
                           "--no-bd"]) == 0
    assert json.loads((out / "opensrm-pvd" / "meta.json").read_text())["brief_source"] == "reviewer_prompt"


# --- the store and mask gates' excellence minors (opensrm-6kqs.9) ------------

def test_a_conflicting_manifest_refusal_names_its_file(workspace, tmp_path):
    ws = workspace["ws"]
    _clean_record(ws, workspace, "mpa", "opensrm-mpa")
    entries = list(build(ws).values())
    b1 = tmp_path / "b1"
    r5_corpus.write_bundles(entries, ws, b1, TAG)
    published = json.loads((b1 / "bundles.json").read_text())
    committed = tmp_path / "out" / "bundles.json"
    # The --bundles manifest at a later N...
    r5_corpus.write_bundles(entries, ws, tmp_path / "b2", "corpus-v2")
    with pytest.raises(r5_corpus.CorpusError) as exc:
        r5_corpus.write_bundles(entries, ws, tmp_path / "b2", TAG)
    assert exc.value.path == tmp_path / "b2" / "bundles.json"
    # ...the one beside the entries, with other bundles under the same tag...
    changed = dict(published, bundles=[dict(b, sha256="0" * 64) for b in published["bundles"]])
    with pytest.raises(r5_corpus.CorpusError) as exc:
        r5_corpus.write_bundles(entries, ws, tmp_path / "b3", TAG, changed, committed)
    assert exc.value.path == committed
    # ...or naming no corpus-v<N> tag.
    with pytest.raises(r5_corpus.CorpusError) as exc:
        r5_corpus.write_bundles(entries, ws, tmp_path / "b4", TAG, dict(published, release_tag="v1"), committed)
    assert exc.value.path == committed


@pytest.mark.parametrize("pairing", [
    ["--release-tag", TAG],                        # a tag with no --bundles
    ["--bundles", "B"],                            # --bundles with no tag
    ["--bundles", "B", "--release-tag", "corpus-v01"],  # a tag outside corpus-v<N>
])
def test_a_bad_bundles_and_tag_pairing_is_refused_before_the_build(workspace, tmp_path, monkeypatch, pairing):
    ws = workspace["ws"]
    _clean_record(ws, workspace, "prb", "opensrm-prb")
    built = []
    monkeypatch.setattr(r5_corpus, "build", lambda *a, **k: built.append(a) or [])
    args = [str(tmp_path / "b") if a == "B" else a for a in pairing]
    assert r5_corpus.main(["--out", str(tmp_path / "out"), "--archive-dir", str(ws / ".claude"),
                           "--workspace", str(ws), "--no-bd", *args]) == 2
    assert built == []
    assert not (tmp_path / "out").exists() and not (tmp_path / "b").exists()


def test_a_leak_names_its_form_and_file(monkeypatch):
    monkeypatch.setattr(r5_corpus.Path, "home", classmethod(lambda cls: Path("/Users/rob")))
    entries = [
        {"meta": {"entry": "opensrm-p"}, "brief": "see /Users/rob/x", "recorded": {"rounds": []}},
        {"meta": {"entry": "opensrm-s"}, "brief": None,
         "recorded": {"rounds": [{"findings": [{"claim": "under /var/folders/T/claude-501/-Users-rob-eco/s"}]}]}},
        {"meta": {"entry": "opensrm-c"}, "brief": "see ~/x", "recorded": {"rounds": []}},
    ]
    assert r5_corpus.local_path_leak_forms(entries) == {
        "opensrm-p": [("brief.md", "home_path")],
        "opensrm-s": [("recorded.json", "home_slug")],
    }
    assert r5_corpus.local_path_leaks(entries) == ["opensrm-p", "opensrm-s"]
    assert set(r5_corpus.LEAK_FORMS) == {"home_path", "home_slug"}


def test_main_s_leak_refusal_does_not_print_the_home_path(workspace, tmp_path, monkeypatch, capsys):
    # The refusal exists to keep the home path out of what is published, its
    # own stderr included: the home path is absent from it.
    ws = workspace["ws"]
    _clean_record(ws, workspace, "lkf", "opensrm-lkf")
    home = str(Path.home())
    real_build = r5_corpus.build

    def leaking_build(*a, **k):
        entries = real_build(*a, **k)
        entries[0]["brief"] = f"read {home}/notes.md"
        return entries
    monkeypatch.setattr(r5_corpus, "build", leaking_build)
    # main builds its refusal with leak_refusal from local_path_leak_forms'
    # (file, form) pairs: the leak written into the brief above is named as
    # the home path in brief.md (opensrm-6kqs.9 provenance, iteration 2).
    # The entry is the record's stem as spec section 6 names directories
    # (one repo: no suffix), and what main reports is the very error
    # leak_refusal made from those pairs (iteration 4).
    refused, made, printed = [], [], []
    real_refusal = r5_corpus.leak_refusal

    def spy(leaking):
        refused.append(leaking)
        made.append(real_refusal(leaking))
        return made[-1]
    monkeypatch.setattr(r5_corpus, "leak_refusal", spy)
    monkeypatch.setattr(r5_corpus, "print", lambda *a, **k: printed.append(a), raising=False)
    assert r5_corpus.main(["--out", str(tmp_path / "out"), "--archive-dir", str(ws / ".claude"),
                           "--workspace", str(ws), "--no-bd"]) == 2
    assert refused == [{"opensrm-lkf": [("brief.md", "home_path")]}]
    assert len(made) == 1 and printed == [(f"r5-corpus: {made[0]}",)]
    assert home not in capsys.readouterr().err and all(home not in str(a) for a in printed)


def test_a_manifest_refusal_names_its_manifest_s_path():
    committed = Path("/somewhere/out/bundles.json")
    assert r5_corpus._manifest_name(committed) == str(committed)
    assert r5_corpus._manifest_name(None) == "the manifest in --out"


def test_main_checks_bundles_against_the_manifest_beside_the_entries(workspace, tmp_path, monkeypatch):
    ws = workspace["ws"]
    _clean_record(ws, workspace, "mpp", "opensrm-mpp")
    calls = []
    monkeypatch.setattr(r5_corpus, "write_bundles", lambda *a, **k: calls.append((a, k)))
    monkeypatch.setattr(r5_corpus, "write_entries", lambda *a, **k: None)
    out = tmp_path / "out"
    assert r5_corpus.main(["--out", str(out), "--bundles", str(tmp_path / "b"), "--release-tag", TAG,
                           "--archive-dir", str(ws / ".claude"), "--workspace", str(ws), "--no-bd"]) == 0
    ((args, _),) = calls
    assert args[5] == out / "bundles.json"  # write_bundles' published_path


def test_a_leak_refusal_names_each_form_and_file_for_three_entries():
    leaking = {
        "opensrm-a": [("brief.md", "home_path"), ("recorded.json", "home_slug")],
        "opensrm-b": [("recorded.json", "home_path")],
        "opensrm-c": [("brief.md", "home_slug")],
        "opensrm-d": [("brief.md", "home_path")],
    }
    message = str(r5_corpus.leak_refusal(leaking))
    for entry in ("opensrm-a", "opensrm-b", "opensrm-c"):
        assert all(f"{form} in {file}" in message for file, form in leaking[entry]), entry
    assert "opensrm-d" not in message
    assert message.startswith("4 entries")


# --- round 0's tool output never reaches the corpus (opensrm-6kqs.20) -------

def test_round_0_step_output_is_not_published(workspace, capsys):
    """Spec section 6, publication rule: "preflight tool output never enter[s]
    the corpus or any fixture". The round0_completed event is the shape
    r5_record's docstring gives r5-supervise to log, each step cúramóir's
    PREFLIGHT_STEP_KEYS; its tail carries a marker that must appear in no
    written file."""
    ws = workspace["ws"]
    marker = "ROUND0-TAIL-MARKER-7f3a"
    rec = record("opensrm-rrr", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                 [("correctness", {"critical": 0, "important": 0, "minor": 1}, None)])
    rec["audit_trail"].insert(0, {
        "ts": "2000-01-01T00:00:00Z", "event": "round0_completed", "head": workspace["head"],
        "steps": [{"name": "suite", "argv": ["pytest", "-q", marker], "exit": 0, "duration_s": 0.5,
                   "output_tail": f"{marker}\n3 passed\n", "output_bytes": 4096}],
        "checks": {"available": True}, "findings": [], "verdict": "ok"})
    write_record(ws, "rrr", rec)
    out = ws / "out"
    assert r5_corpus.main(["--out", str(out), "--archive-dir", str(ws / ".claude"),
                           "--workspace", str(ws), "--no-bd"]) == 0
    capsys.readouterr()
    written = [p for p in out.rglob("*") if p.is_file()]
    assert any(p.parent.name == "opensrm-rrr" for p in written), "the entry must be written"
    assert not [p for p in written if marker in p.read_text(errors="replace")]


# ------------------------------------------------------------ grouped gates
# opensrm-thm6.7. A grouped record's shape comes from the spec, section 6
# v1.20: target_bead is the batch bead, members the member bead ids,
# batch_size {"members", "changed_lines", "excluded_paths"} and dropped
# [{bead, reason, reverted_shas}], with the batch_declared event the record
# derives them from (grouped-gate.md item 5). "A corpus entry carries none of
# the three; a reader takes them from the entry's record."

GROUPED_MEMBERS = ["opensrm-ggg.1", "opensrm-ggg.2"]
GROUPED_SIZE = {"members": 2, "changed_lines": 312, "excluded_paths": ["uv.lock"]}


def grouped_record(workspace) -> dict:
    rec = record("opensrm-ggg", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                 [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)])
    declared = {"ts": "2000-01-01T00:00:00Z", "event": "batch_declared",
                "members": GROUPED_MEMBERS, "batch_size": GROUPED_SIZE}
    return dict(rec, audit_trail=[declared, *rec["audit_trail"]], members=GROUPED_MEMBERS,
                batch_size=GROUPED_SIZE, dropped=[])


def _escape(workspace, claim="the test never runs") -> dict:
    return {"lens": "provenance", "severity": "CRITICAL", "path": "app.py", "start_line": 1,
            "end_line": 2, "at_commit": workspace["head"][:7], "claim": claim}


def test_an_escape_traced_to_a_member_is_found_in_its_batch_s_entry(workspace, monkeypatch):
    ws = workspace["ws"]
    write_record(ws, "ggg", grouped_record(workspace))
    monkeypatch.setattr(r5_corpus, "KNOWN_ESCAPES", {("opensrm-ggg.2", "demo"): _escape(workspace)})
    e = build(ws)["opensrm-ggg"]
    assert (e["meta"]["bead"], e["meta"]["escape"]) == ("opensrm-ggg", True)
    (missed,) = e["recorded"]["escaped"]
    assert (missed["path"], missed["derived_from"]) == ("app.py", "known_escape")


def test_an_escape_keyed_to_the_batch_bead_is_found_too(workspace, monkeypatch):
    ws = workspace["ws"]
    write_record(ws, "ggg", grouped_record(workspace))
    monkeypatch.setattr(r5_corpus, "KNOWN_ESCAPES", {("opensrm-ggg", "demo"): _escape(workspace)})
    assert build(ws)["opensrm-ggg"]["meta"]["escape"] is True


def test_a_member_s_escape_in_another_repo_matches_nothing_and_is_refused(workspace, monkeypatch):
    ws = workspace["ws"]
    write_record(ws, "ggg", grouped_record(workspace))
    monkeypatch.setattr(r5_corpus, "KNOWN_ESCAPES", {("opensrm-ggg.1", "elsewhere"): _escape(workspace)})
    with pytest.raises(r5_corpus.CorpusError):
        build(ws)


# Two KNOWN_ESCAPES keys for one grouped entry: an entry carries one escape.
TWO_ESCAPE_KEYS = [
    ("member and batch", ("opensrm-ggg.1", "opensrm-ggg")),
    ("two members", ("opensrm-ggg.1", "opensrm-ggg.2")),
]


@pytest.mark.parametrize(("why", "beads"), TWO_ESCAPE_KEYS, ids=[t[0] for t in TWO_ESCAPE_KEYS])
def test_two_escapes_for_one_grouped_entry_are_refused(workspace, monkeypatch, why, beads):
    assert len(TWO_ESCAPE_KEYS) == 2
    ws = workspace["ws"]
    write_record(ws, "ggg", grouped_record(workspace))
    monkeypatch.setattr(r5_corpus, "KNOWN_ESCAPES", {
        (bead, "demo"): _escape(workspace, f"missed in {bead}") for bead in beads})
    # The lookup itself refuses: picking one would leave the other unmatched,
    # which build() refuses too, for a reason that would hide this one.
    with pytest.raises(r5_corpus.CorpusError):
        r5_corpus.escape_for(grouped_record(workspace), "demo")
    with pytest.raises(r5_corpus.CorpusError):
        build(ws)


def test_a_grouped_entry_carries_none_of_the_grouped_fields(workspace, capsys):
    ws = workspace["ws"]
    write_record(ws, "ggg", grouped_record(workspace))
    out = ws / "out"
    assert r5_corpus.main(["--out", str(out), "--archive-dir", str(ws / ".claude"),
                           "--workspace", str(ws), "--no-bd"]) == 0
    meta = json.loads((out / "opensrm-ggg" / "meta.json").read_text())
    recorded = json.loads((out / "opensrm-ggg" / "recorded.json").read_text())
    assert not {"members", "batch_size", "dropped", "grouped"} & (set(meta) | set(recorded))
    # The reader's route to them: the entry names its archive record.
    archive = json.loads((ws / ".claude" / meta["archive"]).read_text())
    assert archive["members"] == GROUPED_MEMBERS


def test_corpus_v1_is_frozen_against_grouped_gates(workspace, tmp_path, capsys):
    """corpus-v1 was published before any grouped gate ran; a grouped record
    enters corpus-v2 or later only (grouped-gate.md, "What's routed to
    no-ops"). The refusal comes before any bundle is written."""
    ws = workspace["ws"]
    write_record(ws, "ggg", grouped_record(workspace))
    base = ["--archive-dir", str(ws / ".claude"), "--workspace", str(ws), "--no-bd"]
    v1 = base + ["--out", str(tmp_path / "o1"), "--bundles", str(tmp_path / "b1"), "--release-tag", "corpus-v1"]
    assert r5_corpus.main(v1) == 2
    assert not (tmp_path / "b1").exists() and not (tmp_path / "o1").exists()
    v2 = base + ["--out", str(tmp_path / "o2"), "--bundles", str(tmp_path / "b2"), "--release-tag", "corpus-v2"]
    assert r5_corpus.main(v2) == 0
    assert (tmp_path / "o2" / "opensrm-ggg" / "meta.json").is_file()


def test_corpus_v1_still_builds_without_a_grouped_gate(workspace, tmp_path):
    ws = workspace["ws"]
    write_record(ws, "hhh", record("opensrm-hhh", {"demo": {"base": workspace["base"], "head": workspace["head"]}},
                                   [("correctness", {"critical": 0, "important": 0, "minor": 0}, None)]))
    assert r5_corpus.main(["--archive-dir", str(ws / ".claude"), "--workspace", str(ws), "--no-bd",
                           "--out", str(tmp_path / "o"), "--bundles", str(tmp_path / "b"),
                           "--release-tag", "corpus-v1"]) == 0

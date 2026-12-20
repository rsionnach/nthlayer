"""A front-door round 0 passes cúramóir's own validator unchanged
(opensrm-6kqs.20; Rob's ruling of 2026-11-30).

cúramóir owns the round-record shape (spec section 6), and its
``curamoir.gate.record`` is the authority: ``start`` writes a record,
``append_round`` checks a round (``_round``, ``_preflight``, ``_lens_entry``)
and stores it, keeping only the keys section 6 gives a round, a lens entry
and a finding. Each round below is built by ``scripts/r5_record.py`` from a
``round0_completed`` event and handed to that real public API; the stored
round must equal the built one, so cúramóir neither refused it nor dropped a
key. An old-style preflight object (``results``, ``findings``, ``verdict``:
the shape before 6kqs.20) is refused, so this test can fail.

The events are the shape r5_record's docstring gives r5-supervise to log;
each step is cúramóir's PREFLIGHT_STEP_KEYS (gate/record.py), and the hit is
built by r5_provenance_checks' own ``to_finding``, as round 0 logs it.

cúramóir is imported from the checkout named by ``CURAMOIR_SRC`` (its
repository root; ``<root>/src`` goes on sys.path). CI checks it out at a
pinned commit (.github/workflows/r5-record-curamoir.yml). Unset or wrong, every
test here FAILS: a skip would be a provenance finding (R5-R33).

cúramóir requires Python 3.12 (its pyproject's requires-python), so CI runs
this on 3.12. (It passed on 3.9 locally on 2026-11-30 too, but cúramóir does
not promise that, so no CI leg relies on it.)

Run: CURAMOIR_SRC=<curamoir checkout> uv run --no-project --python 3.12 \\
     --with pytest --with pyyaml pytest -q test/test_curamoir_record_seam.py
"""

from __future__ import annotations

import copy
import importlib
import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
_spec = importlib.util.spec_from_file_location("r5_record", SCRIPTS / "r5_record.py")
assert _spec and _spec.loader
r5_record = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(r5_record)
import r5_provenance_checks  # noqa: E402  (sibling script)

BEAD = "opensrm-fx.20"
BASE, HEAD = "1" * 40, "2" * 40


@pytest.fixture(scope="module")
def curamoir_record():
    """cúramóir's gate.record module, from CURAMOIR_SRC; a failure, never a
    skip, when it cannot be imported from there."""
    root = os.environ.get("CURAMOIR_SRC")
    if not root:
        pytest.fail("CURAMOIR_SRC is not set: point it at a curamoir checkout "
                    "(its repository root)", pytrace=False)
    src = Path(root).resolve() / "src"
    if not (src / "curamoir" / "gate" / "record.py").is_file():
        pytest.fail(f"CURAMOIR_SRC={root} holds no src/curamoir/gate/record.py", pytrace=False)
    sys.path.insert(0, str(src))
    try:
        module = importlib.import_module("curamoir.gate.record")
    finally:
        sys.path.remove(str(src))
    if Path(module.__file__).resolve() != (src / "curamoir" / "gate" / "record.py"):
        pytest.fail(f"curamoir.gate.record came from {module.__file__}, not CURAMOIR_SRC",
                    pytrace=False)
    return module


def _step(name: str, argv: list, exit_, tail: str) -> dict:
    return {"name": name, "argv": argv, "exit": exit_, "duration_s": 1.25,
            "output_tail": tail, "output_bytes": len(tail.encode())}


def _hit() -> dict:
    return r5_provenance_checks.to_finding({
        "check": "module_level_skip", "path": "tests/test_x.py", "start_line": 3,
        "end_line": 3, "claim": "pytestmark applies skipif to the whole module",
        "evidence": "line 3: pytestmark = pytest.mark.skipif(...)",
        "fix": "skip the test, not the module"}, 0)


def _steps_event(suite_exit=0, available=True, findings=(), verdict="ok") -> dict:
    return {"ts": "2026-11-30T10:00:05+00:00", "event": "round0_completed", "head": HEAD,
            "started": "2026-11-30T10:00:01+00:00",
            "steps": [_step("lint", ["uvx", "ruff@0.15.15", "check", "test/"], 0,
                            "All checks passed!\n"),
                      _step("suite", ["uv", "run", "pytest", "-q"], suite_exit,
                            "x" * 4000 if suite_exit else "3 passed\n")],
            "checks": {"available": available}, "findings": list(findings), "verdict": verdict}


def _results_event(suite_ok=True, findings=(), verdict="ok") -> dict:
    return {"ts": "2026-11-30T10:00:05+00:00", "event": "round0_completed", "head": HEAD,
            "started": "2026-11-30T10:00:01+00:00",
            "results": {
                "lint": {"ok": True, "command": "uvx ruff check src/ tests/",
                         "output_tail": "All checks passed!"},
                "suite": {"ok": suite_ok, "command": "uv run pytest -q",
                          "output_tail": "3 passed" if suite_ok else "1 failed, 2 passed"},
                "provenance_checks": {"ok": not findings, "command": "r5_provenance_checks.py check",
                                      "output_tail": "exit 2" if findings else "exit 0"}},
            "findings": list(findings), "verdict": verdict}


def _built_round0(event: dict) -> dict:
    """Round 0 as r5_record.build derives it from a gate that logged only it."""
    record = {"supervisor": "r5-supervise", "version": 2, "target_bead": BEAD,
              "started_at": "2026-11-30T10:00:00+00:00", "completed_passes": [],
              "audit_trail": [{"ts": "2026-11-30T10:00:00+00:00", "event": "supervisor_started"},
                              event]}
    built = r5_record.build(record)
    assert r5_record.validate(built)["valid"] is True
    assert [r["kind"] for r in built["rounds"]] == ["preflight"]
    return built["rounds"][0]


ROUNDS = [
    ("steps-clean", lambda: _steps_event()),
    ("steps-suite-failed", lambda: _steps_event(suite_exit=1, verdict="PREFLIGHT_FAILED")),
    ("steps-suite-no-exit", lambda: _steps_event(suite_exit=None, verdict="PREFLIGHT_FAILED")),
    ("steps-hit-unavailable", lambda: _steps_event(available=False, findings=[_hit()],
                                                   verdict="PREFLIGHT_FAILED")),
    ("results-clean", lambda: _results_event()),
    ("results-hit", lambda: _results_event(findings=[_hit()], verdict="PREFLIGHT_FAILED")),
    ("results-suite-failed", lambda: _results_event(suite_ok=False, verdict="PREFLIGHT_FAILED")),
]


# Guards on the computed parametrize list below, at import (R5-R33).
assert len(ROUNDS) >= 7
assert {name.split("-")[0] for name, _ in ROUNDS} == {"steps", "results"}


def _store(record_api, repo: Path, round_: dict) -> dict:
    record_api.start(repo, BEAD, repo_name="nthlayer", branch="6kqs20-preflight-steps",
                     base=BASE, head=HEAD)
    returned = record_api.append_round(repo, BEAD, copy.deepcopy(round_))["rounds"][-1]
    on_disk = record_api.load(repo, BEAD)["rounds"][-1]
    assert returned == on_disk
    return on_disk


@pytest.mark.parametrize("make_event", [m for _, m in ROUNDS], ids=[n for n, _ in ROUNDS])
def test_a_built_round_0_is_stored_by_curamoir_unchanged(curamoir_record, tmp_path, make_event):
    built = _built_round0(make_event())
    stored = _store(curamoir_record, tmp_path, built)
    # Through JSON on both sides: what cúramóir wrote is what r5_record built.
    assert json.loads(json.dumps(built)) == stored
    assert stored["lenses"]["provenance"]["model"] is None


def test_a_hit_s_extra_key_is_what_curamoir_would_drop(curamoir_record, tmp_path):
    """Why r5_record cuts round 0's findings to section 6's keys: a round
    carrying the checks' raw hit, ``check`` included, is not stored as built."""
    built = _built_round0(_steps_event(findings=[_hit()], verdict="PREFLIGHT_FAILED"))
    raw = copy.deepcopy(built)
    raw["lenses"]["provenance"]["findings"] = [_hit()]
    assert "check" in raw["lenses"]["provenance"]["findings"][0]
    assert _store(curamoir_record, tmp_path, raw) != raw


def test_an_old_style_preflight_object_is_refused_by_curamoir(curamoir_record, tmp_path):
    """The round-level object before 6kqs.20 (spec v1.12): results, findings,
    verdict. cúramóir's _preflight takes exactly {"steps": [...]}."""
    built = _built_round0(_steps_event())
    old = dict(built, preflight={"results": _results_event()["results"], "findings": [],
                                 "verdict": "ok"})
    with pytest.raises(curamoir_record.RecordError):
        _store(curamoir_record, tmp_path, old)
    both = dict(built, preflight=dict(built["preflight"], results=_results_event()["results"]))
    with pytest.raises(curamoir_record.RecordError):
        _store(curamoir_record, tmp_path / "both", both)


# Steps r5_record refuses, each by one of cúramóir's step rules; cúramóir must
# refuse each too, or the two disagree on the shape.
BAD_STEPS = [
    ("extra-key", lambda s: s.update(command="ruff")),
    ("missing-key", lambda s: s.pop("output_bytes")),
    ("name-blank", lambda s: s.update(name=" ")),
    ("argv-empty", lambda s: s.update(argv=[])),
    ("exit-a-string", lambda s: s.update(exit="0")),
    ("duration-negative", lambda s: s.update(duration_s=-1)),
    ("duration-infinite", lambda s: s.update(duration_s=float("inf"))),
    ("tail-over-4000", lambda s: s.update(output_tail="x" * 4001)),
    ("bytes-negative", lambda s: s.update(output_bytes=-1)),
]


# A guard on the computed parametrize list below, at import (R5-R33).
assert len(BAD_STEPS) >= 9


@pytest.mark.parametrize("breaks", [b for _, b in BAD_STEPS], ids=[n for n, _ in BAD_STEPS])
def test_a_step_r5_record_refuses_curamoir_refuses_too(curamoir_record, tmp_path, breaks):
    event = _steps_event()
    breaks(event["steps"][0])
    with pytest.raises(r5_record.BuildRefused) as caught:
        _built_round0(event)
    assert caught.value.reason == "bad_preflight_event"
    round_ = _built_round0(_steps_event())
    breaks(round_["preflight"]["steps"][0])
    with pytest.raises(curamoir_record.RecordError):
        _store(curamoir_record, tmp_path, round_)


# opensrm-thm6.3: a grouped gate's three top-level fields (spec section 6
# v1.20; cúramóir section 11) are optional, and cúramóir has no writer for
# them. Its record operations load the whole stored record and write it back,
# so they must keep keys they do not know: shown here through cúramóir's own
# append_round and set_verdict, never assumed.
GROUPED_MEMBERS = ["opensrm-fx.21", "opensrm-fx.22", "opensrm-fx.23"]
GROUPED_SIZE = {"members": 3, "changed_lines": 312, "excluded_paths": ["uv.lock"]}


def _built_grouped() -> dict:
    """A grouped gate's record as r5_record.build derives it: batch_declared,
    then round 0, then one member reverted out."""
    trail = [{"ts": "2026-12-17T10:00:00+00:00", "event": "batch_declared",
              "members": GROUPED_MEMBERS, "batch_size": GROUPED_SIZE},
             _steps_event(),
             {"ts": "2026-12-17T10:05:00+00:00", "event": "member_dropped",
              "bead": "opensrm-fx.23", "reason": "held the batch back",
              "reverted_shas": ["3" * 40]}]
    record = {"supervisor": "r5-supervise", "version": 2, "target_bead": BEAD,
              "started_at": "2026-12-17T10:00:00+00:00", "completed_passes": [],
              "diff_range": {"nthlayer": {"base": BASE, "head": HEAD, "worktree": None}},
              "audit_trail": trail}
    built = r5_record.build(record)
    assert r5_record.validate(built)["valid"] is True
    assert built["members"] == GROUPED_MEMBERS[:2]
    return built


def test_curamoir_keeps_a_grouped_gate_s_fields(curamoir_record, tmp_path):
    built = _built_grouped()
    grouped = {k: built[k] for k in r5_record.GROUPED_KEYS}
    curamoir_record.start(tmp_path, BEAD, repo_name="nthlayer", branch="thm6-batch",
                          base=BASE, head=HEAD)
    path = curamoir_record.record_path(tmp_path, BEAD)
    stored = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**stored, **grouped}), encoding="utf-8")
    curamoir_record.append_round(tmp_path, BEAD, copy.deepcopy(built["rounds"][0]))
    curamoir_record.set_verdict(tmp_path, BEAD, "CLEAN", tree_sha="4" * 40, head_sha=HEAD,
                                at="2026-12-17T10:30:00+00:00")
    after = curamoir_record.load(tmp_path, BEAD)
    assert {k: after.get(k) for k in r5_record.GROUPED_KEYS} == grouped
    assert after["verdict"]["state"] == "CLEAN" and len(after["rounds"]) == 1

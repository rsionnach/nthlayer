"""Tests for scripts/r5_state.py (opensrm-flni).

Sources for every input and expected value, never the script:

- the lock's shape, from the header of the workspace's
  ``.claude/hooks/r5-lock.sh``: ``{"supervisor", "target", "repo",
  "session_id", "acquired_at", "refreshed_at"}``, stored per gate at
  ``<root>/.claude/r5-supervisor-<repo>--<target>.lock``, the state beside it
  at ``<root>/.claude/r5-active-<repo>--<bead>.json`` (opensrm-d7ky.6,
  decision ``docs/superpowers/decisions/per-gate-locks.md``);
- the state file's schema, from r5-supervise's "State file schema":
  ``target_bead``, ``status`` and an append-only ``audit_trail`` of
  ``{ts, event, ...}``;
- the incident opensrm-flni records (2026-12-17): an intruding session,
  gating another bead, created the nthlayer state file while the lock was
  held for the in-flight gate, whose appends then landed in the intruder's
  file.

Run: uv run --no-project --with pytest pytest -q test/test_r5_state.py
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "scripts" / "r5_state.py"
_spec = importlib.util.spec_from_file_location("r5_state", SCRIPT)
assert _spec and _spec.loader
rs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rs)

REPO = "nthlayer"
MINE = "opensrm-vmfh"
OTHER = "opensrm-thm6.2"


def _lock_file(root: Path, target: str = MINE) -> Path:
    return root / ".claude" / f"r5-supervisor-{REPO}--{target}.lock"


def _lock(root: Path, target: str = MINE, repo: str = REPO, file_for: str | None = None) -> None:
    """The lock r5-lock.sh writes for ``target``; ``file_for`` names the
    gate whose file it is written as, when that differs (a corrupt lock)."""
    (root / ".claude").mkdir(exist_ok=True)
    _lock_file(root, file_for or target).write_text(json.dumps({
        "supervisor": "r5-supervise",
        "target": target,
        "repo": repo,
        "session_id": "s-1",
        "acquired_at": "2026-12-17T12:07:52Z",
        "refreshed_at": "2026-12-17T12:07:52Z",
    }))


def _state(target: str = MINE, events: int = 1, lock_target: str | None = None) -> dict:
    trail = [{"ts": f"2026-12-17T12:0{i}:00Z", "event": "pass_started", "pass": "correctness"}
             for i in range(events)]
    state = {"supervisor": "r5-supervise", "version": 2, "target_bead": target,
             "status": "in_progress", "audit_trail": trail}
    if lock_target is not None:
        state["lock_target"] = lock_target
    return state


def _path(root: Path, bead: str = MINE) -> Path:
    return root / ".claude" / f"r5-active-{REPO}--{bead}.json"


class _Result:
    def __init__(self, returncode: int, stdout: str, stderr: str) -> None:
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr


def _run(root: Path, *args: str, stdin: str = "") -> _Result:
    """Run main in process. A traceback also exits 1, so a subprocess cannot
    tell a handled error from a crash; here an uncaught exception fails the
    test instead of reading as exit 1."""
    out, err = io.StringIO(), io.StringIO()
    old_stdin = sys.stdin
    sys.stdin = io.StringIO(stdin)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = rs.main(["--root", str(root), *args])
    finally:
        sys.stdin = old_stdin
    return _Result(code, out.getvalue(), err.getvalue())


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / ".claude").mkdir()
    return tmp_path


# ------------------------------------------------------------------ init

def test_init_writes_when_the_lock_is_held_for_the_bead(root: Path) -> None:
    _lock(root)
    r = _run(root, "init", "--repo", REPO, "--target", MINE, stdin=json.dumps(_state()))
    assert r.returncode == 0, r.stderr
    assert json.loads(_path(root).read_text()) == _state()


def test_init_refuses_the_incident_another_beads_lock(root: Path) -> None:
    # opensrm-flni: the lock named vmfh; a thm6.2 gate created the state file.
    _lock(root, target=MINE)
    r = _run(root, "init", "--repo", REPO, "--target", OTHER, stdin=json.dumps(_state(OTHER)))
    assert r.returncode == 2
    assert not _path(root).exists()


def test_init_refuses_without_a_lock(root: Path) -> None:
    r = _run(root, "init", "--repo", REPO, "--target", MINE, stdin=json.dumps(_state()))
    assert r.returncode == 2
    assert not _path(root).exists()


def test_init_refuses_a_lock_naming_another_repo(root: Path) -> None:
    _lock(root, repo="nthlayer-common")
    r = _run(root, "init", "--repo", REPO, "--target", MINE, stdin=json.dumps(_state()))
    assert r.returncode == 2
    assert not _path(root).exists()


def test_init_refuses_a_state_naming_another_bead(root: Path) -> None:
    _lock(root)
    r = _run(root, "init", "--repo", REPO, "--target", MINE, stdin=json.dumps(_state(OTHER)))
    assert r.returncode == 2
    assert not _path(root).exists()


def test_init_never_overwrites_an_existing_state(root: Path) -> None:
    _lock(root)
    before = json.dumps(_state(events=3))
    _path(root).write_text(before)
    r = _run(root, "init", "--repo", REPO, "--target", MINE, stdin=json.dumps(_state()))
    assert r.returncode == 2
    assert _path(root).read_text() == before


@pytest.mark.parametrize("lock_text", ["", "{not json", "[]"])
def test_init_refuses_an_unreadable_lock(root: Path, lock_text: str) -> None:
    _lock_file(root).write_text(lock_text)
    r = _run(root, "init", "--repo", REPO, "--target", MINE, stdin=json.dumps(_state()))
    assert r.returncode == 2
    assert not _path(root).exists()


# ----------------------------------------------------------------- write

def test_write_appends_when_lock_and_file_are_the_beads(root: Path) -> None:
    _lock(root)
    _path(root).write_text(json.dumps(_state(events=2)))
    new = _state(events=3)
    r = _run(root, "write", "--repo", REPO, "--target", MINE, stdin=json.dumps(new))
    assert r.returncode == 0, r.stderr
    assert json.loads(_path(root).read_text()) == new


def test_write_leaves_no_temporary_file(root: Path) -> None:
    _lock(root)
    _path(root).write_text(json.dumps(_state()))
    _run(root, "write", "--repo", REPO, "--target", MINE, stdin=json.dumps(_state(events=2)))
    assert sorted(p.name for p in (root / ".claude").iterdir()) == sorted(
        [_lock_file(root).name, _path(root).name])


def test_write_refuses_the_incident_appending_to_another_gates_file(root: Path) -> None:
    # opensrm-flni: vmfh still held the lock, but the file on disk was thm6.2's.
    _lock(root, target=MINE)
    theirs = json.dumps(_state(OTHER))
    _path(root).write_text(theirs)
    mine = _state(MINE, events=2)
    r = _run(root, "write", "--repo", REPO, "--target", MINE, stdin=json.dumps(mine))
    assert r.returncode == 2
    assert _path(root).read_text() == theirs


def test_write_refuses_when_the_lock_is_anothers(root: Path) -> None:
    _lock(root, target=OTHER)
    before = json.dumps(_state())
    _path(root).write_text(before)
    r = _run(root, "write", "--repo", REPO, "--target", MINE, stdin=json.dumps(_state(events=2)))
    assert r.returncode == 2
    assert _path(root).read_text() == before


def test_write_refuses_without_a_lock(root: Path) -> None:
    before = json.dumps(_state())
    _path(root).write_text(before)
    r = _run(root, "write", "--repo", REPO, "--target", MINE, stdin=json.dumps(_state(events=2)))
    assert r.returncode == 2
    assert _path(root).read_text() == before


def test_write_refuses_a_new_state_naming_another_bead(root: Path) -> None:
    _lock(root)
    before = json.dumps(_state())
    _path(root).write_text(before)
    r = _run(root, "write", "--repo", REPO, "--target", MINE, stdin=json.dumps(_state(OTHER, 2)))
    assert r.returncode == 2
    assert _path(root).read_text() == before


@pytest.mark.parametrize("new_trail", [
    pytest.param(lambda old: old[:-1], id="drops-the-last-event"),
    pytest.param(lambda old: [], id="empties-the-trail"),
    pytest.param(lambda old: [dict(old[0], event="pass_completed")] + old[1:], id="edits-an-event"),
    pytest.param(lambda old: old[1:] + old[:1], id="reorders"),
])
def test_write_refuses_a_trail_that_does_not_extend_the_old(root: Path, new_trail) -> None:
    _lock(root)
    old = _state(events=3)
    before = json.dumps(old)
    _path(root).write_text(before)
    new = dict(old, audit_trail=new_trail(old["audit_trail"]))
    r = _run(root, "write", "--repo", REPO, "--target", MINE, stdin=json.dumps(new))
    assert r.returncode == 2
    assert _path(root).read_text() == before


def test_write_allows_the_same_trail_with_other_fields_changed(root: Path) -> None:
    # Advancing current_pass or status changes no event.
    _lock(root)
    old = _state(events=2)
    _path(root).write_text(json.dumps(old))
    new = dict(old, status="completed")
    r = _run(root, "write", "--repo", REPO, "--target", MINE, stdin=json.dumps(new))
    assert r.returncode == 0, r.stderr
    assert json.loads(_path(root).read_text())["status"] == "completed"


def test_write_refuses_when_there_is_no_state(root: Path) -> None:
    _lock(root)
    r = _run(root, "write", "--repo", REPO, "--target", MINE, stdin=json.dumps(_state()))
    assert r.returncode == 2
    assert not _path(root).exists()


def test_write_refuses_when_the_file_changes_while_it_is_checked(root: Path, monkeypatch) -> None:
    _lock(root)
    _path(root).write_text(json.dumps(_state()))
    racer = json.dumps(_state(events=2))
    real_dump = rs._dump

    def dump_then_race(state: dict) -> str:
        _path(root).write_text(racer)  # another writer lands after validation
        return real_dump(state)

    monkeypatch.setattr(rs, "_dump", dump_then_race)
    with pytest.raises(rs.Refused):
        rs.write(root, REPO, MINE, json.dumps(_state(events=3)))
    assert _path(root).read_text() == racer
    assert sorted(p.name for p in (root / ".claude").iterdir()) == sorted(
        [_lock_file(root).name, _path(root).name])


# ------------------------------------------------------------ lock target

EPIC = "opensrm-6kqs"
TASK = "opensrm-6kqs.4"


@pytest.mark.parametrize("cmd", ["init", "write"])
def test_epic_executor_writes_a_tasks_state_under_the_epics_lock(root: Path, cmd: str) -> None:
    # epic-executor acquires the lock for <epic-id>; target_bead is the task.
    _lock(root, target=EPIC)
    if cmd == "write":
        _path(root, TASK).write_text(json.dumps(_state(TASK, lock_target=EPIC)))
    new = _state(TASK, events=2, lock_target=EPIC)
    r = _run(root, cmd, "--repo", REPO, "--target", TASK, "--lock-target", EPIC, stdin=json.dumps(new))
    assert r.returncode == 0, r.stderr
    assert json.loads(_path(root, TASK).read_text()) == new


@pytest.mark.parametrize("cmd", ["init", "write"])
@pytest.mark.parametrize("named", [None, "opensrm-zzzz", TASK], ids=["missing", "another-lock", "itself"])
def test_a_task_state_must_name_the_epics_lock(root: Path, cmd: str, named) -> None:
    # The dispatch hook finds an epic's task states by lock_target, since a
    # task's id need not derive from the epic's (opensrm-d7ky.6 correctness).
    _lock(root, target=EPIC)
    before = json.dumps(_state(TASK, lock_target=EPIC))
    if cmd == "write":
        _path(root, TASK).write_text(before)
    r = _run(root, cmd, "--repo", REPO, "--target", TASK, "--lock-target", EPIC,
             stdin=json.dumps(_state(TASK, events=2, lock_target=named)))
    assert r.returncode == 2
    assert (_path(root, TASK).read_text() == before) if cmd == "write" else not _path(root, TASK).exists()


@pytest.mark.parametrize("named", [MINE, OTHER], ids=["itself", "another-bead"])
def test_a_state_under_its_own_lock_names_no_lock_target(root: Path, named: str) -> None:
    _lock(root)
    r = _run(root, "init", "--repo", REPO, "--target", MINE,
             stdin=json.dumps(_state(MINE, lock_target=named)))
    assert r.returncode == 2
    assert not _path(root).exists()


def test_the_same_lock_target_as_the_target_is_its_own_lock(root: Path) -> None:
    # --lock-target B for target B is the bead's own lock: no lock_target key.
    _lock(root)
    r = _run(root, "init", "--repo", REPO, "--target", MINE, "--lock-target", MINE,
             stdin=json.dumps(_state()))
    assert r.returncode == 0, r.stderr


@pytest.mark.parametrize("cmd", ["init", "write"])
def test_without_lock_target_the_epics_lock_refuses_the_task(root: Path, cmd: str) -> None:
    _lock(root, target=EPIC)
    before = json.dumps(_state(TASK, lock_target=EPIC))
    if cmd == "write":
        _path(root, TASK).write_text(before)
    r = _run(root, cmd, "--repo", REPO, "--target", TASK,
             stdin=json.dumps(_state(TASK, events=2, lock_target=EPIC)))
    assert r.returncode == 2
    assert (_path(root, TASK).read_text() == before) if cmd == "write" else not _path(root, TASK).exists()


def test_lock_target_still_checks_the_states_bead(root: Path) -> None:
    _lock(root, target=EPIC)
    # the task's file on disk names another bead
    before = json.dumps(_state(OTHER, lock_target=EPIC))
    _path(root, TASK).write_text(before)
    r = _run(root, "write", "--repo", REPO, "--target", TASK, "--lock-target", EPIC,
             stdin=json.dumps(_state(TASK, events=2, lock_target=EPIC)))
    assert r.returncode == 2
    assert _path(root, TASK).read_text() == before


def test_a_wrong_lock_target_refuses(root: Path) -> None:
    _lock(root, target=EPIC)
    r = _run(root, "init", "--repo", REPO, "--target", TASK, "--lock-target", "opensrm-zzzz",
             stdin=json.dumps(_state(TASK, lock_target="opensrm-zzzz")))
    assert r.returncode == 2
    assert not _path(root, TASK).exists()


def test_write_refuses_when_the_file_is_removed_while_it_is_checked(root: Path, monkeypatch) -> None:
    # Another session archives (removes) the state between validation and rename.
    _lock(root)
    _path(root).write_text(json.dumps(_state()))
    real_dump = rs._dump

    def dump_then_remove(state: dict) -> str:
        _path(root).unlink()
        return real_dump(state)

    monkeypatch.setattr(rs, "_dump", dump_then_remove)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(_state(events=2))))
    code = rs.main(["--root", str(root), "write", "--repo", REPO, "--target", MINE])
    assert code == 2
    assert not _path(root).exists()
    assert sorted(p.name for p in (root / ".claude").iterdir()) == [_lock_file(root).name]


def test_init_that_fails_mid_write_leaves_no_file(root: Path, monkeypatch) -> None:
    # ENOSPC after the exclusive create: a 0-byte file would block every gate.
    _lock(root)

    def full_disk(state: dict) -> str:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(rs, "_dump", full_disk)
    with pytest.raises(OSError):
        rs.init(root, REPO, MINE, json.dumps(_state()))
    assert not _path(root).exists()
    _lock(root)
    monkeypatch.undo()
    r = _run(root, "init", "--repo", REPO, "--target", MINE, stdin=json.dumps(_state()))
    assert r.returncode == 0, r.stderr


@pytest.mark.parametrize("stdin", ["", "{"])
def test_a_late_write_after_the_archive_is_refused_not_unreadable(root: Path, stdin: str) -> None:
    # `jq ... "$(path)" | write` after r5-record.sh archive removed the file:
    # jq fails, stdin is empty, and the file's absence decides the exit.
    _lock(root)
    r = _run(root, "write", "--repo", REPO, "--target", MINE, stdin=stdin)
    assert r.returncode == 2
    assert not _path(root).exists()


# ---------------------------------------------------------- input errors

@pytest.mark.parametrize("stdin", ["", "{", "[]", json.dumps({"target_bead": MINE})])
@pytest.mark.parametrize("cmd", ["init", "write"])
def test_unusable_input_exits_1_and_writes_nothing(root: Path, cmd: str, stdin: str) -> None:
    _lock(root)
    before = json.dumps(_state())
    if cmd == "write":  # with no file, write refuses before it parses the new state
        _path(root).write_text(before)
    r = _run(root, cmd, "--repo", REPO, "--target", MINE, stdin=stdin)
    assert r.returncode == 1
    assert (_path(root).read_text() == before) if cmd == "write" else not _path(root).exists()


@pytest.mark.parametrize("repo", ["../etc", "a/b", "", ".hidden"])
@pytest.mark.parametrize("cmd", ["init", "write"])
def test_a_repo_that_is_not_a_name_exits_1(root: Path, cmd: str, repo: str) -> None:
    _lock(root)
    r = _run(root, cmd, "--repo", repo, "--target", MINE, stdin=json.dumps(_state()))
    assert r.returncode == 1
    assert sorted(p.name for p in (root / ".claude").iterdir()) == [_lock_file(root).name]


@pytest.mark.parametrize("repo", ["../etc", "a/b", "", ".hidden"])
def test_path_with_a_repo_that_is_not_a_name_exits_1(root: Path, repo: str) -> None:
    # path's output is where a caller writes; it must never point outside .claude/.
    r = _run(root, "path", "--repo", repo, "--target", MINE)
    assert r.returncode == 1
    assert r.stdout == ""


@pytest.mark.parametrize("bead", ["../etc", "a/b", "", ".hidden", "opensrm--x"])
def test_path_with_a_target_that_is_not_a_bead_id_exits_1(root: Path, bead: str) -> None:
    # "--" would make a name that splits back into another repo and bead.
    r = _run(root, "path", "--repo", REPO, "--target", bead)
    assert r.returncode == 1
    assert r.stdout == ""


def test_a_repo_name_holding_the_separator_exits_1(root: Path) -> None:
    r = _run(root, "path", "--repo", "nthlayer--x", "--target", MINE)
    assert r.returncode == 1


# ------------------------------------------------- two gates in one repo
# opensrm-d7ky.6: the lock and the state are per gate, so two gates in one
# repo run at once, each writing only its own file under its own lock.

def test_two_gates_in_one_repo_each_write_their_own_state(root: Path) -> None:
    _lock(root, target=MINE)
    _lock(root, target=OTHER)
    for bead in (MINE, OTHER):
        r = _run(root, "init", "--repo", REPO, "--target", bead, stdin=json.dumps(_state(bead)))
        assert r.returncode == 0, r.stderr
    r = _run(root, "write", "--repo", REPO, "--target", MINE, stdin=json.dumps(_state(MINE, events=2)))
    assert r.returncode == 0, r.stderr
    assert json.loads(_path(root, MINE).read_text()) == _state(MINE, events=2)
    assert json.loads(_path(root, OTHER).read_text()) == _state(OTHER)


def test_one_gates_lock_does_not_cover_another_gate_in_the_repo(root: Path) -> None:
    _lock(root, target=MINE)
    for cmd in ("init", "write"):
        if cmd == "write":
            _path(root, OTHER).write_text(json.dumps(_state(OTHER)))
        r = _run(root, cmd, "--repo", REPO, "--target", OTHER,
                 stdin=json.dumps(_state(OTHER, events=2)))
        assert r.returncode == 2, cmd
    assert json.loads(_path(root, OTHER).read_text()) == _state(OTHER)


def test_a_lock_file_naming_another_target_refuses(root: Path) -> None:
    # the file is MINE's, its content another gate's: a lock is read, not trusted by name
    _lock(root, target=OTHER, file_for=MINE)
    r = _run(root, "init", "--repo", REPO, "--target", MINE, stdin=json.dumps(_state()))
    assert r.returncode == 2
    assert not _path(root).exists()


def test_the_legacy_per_repo_lock_does_not_count(root: Path) -> None:
    # r5-supervisor-<repo>.lock, before opensrm-d7ky.6, names no gate
    (root / ".claude" / f"r5-supervisor-{REPO}.lock").write_text(json.dumps({
        "supervisor": "r5-supervise", "target": MINE, "repo": REPO, "session_id": "s-1",
        "acquired_at": "2026-12-17T12:07:52Z", "refreshed_at": "2026-12-17T12:07:52Z"}))
    r = _run(root, "init", "--repo", REPO, "--target", MINE, stdin=json.dumps(_state()))
    assert r.returncode == 2
    assert not _path(root).exists()


@pytest.mark.parametrize("stdin", ["[]", "3", '"s"', "null"])
@pytest.mark.parametrize("cmd", ["init", "write"])
def test_a_new_state_that_is_not_an_object_is_unusable_not_a_crash(
    root: Path, monkeypatch, cmd: str, stdin: str
) -> None:
    # In process: an uncaught traceback also exits 1, so only main's return
    # value without an exception tells the handled path from a crash.
    _lock(root)
    before = json.dumps(_state())
    if cmd == "write":
        _path(root).write_text(before)
    monkeypatch.setattr(sys, "stdin", io.StringIO(stdin))
    assert rs.main(["--root", str(root), cmd, "--repo", REPO, "--target", MINE]) == 1
    assert (_path(root).read_text() == before) if cmd == "write" else not _path(root).exists()


def test_no_root_exits_1(monkeypatch) -> None:
    monkeypatch.delenv("NTHLAYER_ECOSYSTEM_ROOT", raising=False)
    assert rs.main(["path", "--repo", REPO, "--target", MINE]) == 1


def test_the_script_runs_as_a_command(root: Path) -> None:
    # The shim execs the file; every other test calls main in process.
    _lock(root)
    r = subprocess.run([sys.executable, str(SCRIPT), "--root", str(root), "init", "--repo", REPO,
                        "--target", MINE], input=json.dumps(_state()), capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert Path(r.stdout.strip()) == _path(root)
    r = subprocess.run([sys.executable, str(SCRIPT), "--root", str(root), "init", "--repo", REPO,
                        "--target", OTHER], input=json.dumps(_state(OTHER)), capture_output=True, text=True)
    assert r.returncode == 2


def test_write_replaces_the_file_in_one_rename(root: Path, monkeypatch) -> None:
    # Readers must never see a half-written state: the new version is written
    # beside it and renamed over it.
    _lock(root)
    _path(root).write_text(json.dumps(_state()))
    calls = []
    real_replace = os.replace

    def recording_replace(src, dst):
        calls.append((Path(src), Path(dst), json.loads(Path(src).read_text())))
        return real_replace(src, dst)

    monkeypatch.setattr(os, "replace", recording_replace)
    new = _state(events=2)
    assert rs.write(root, REPO, MINE, json.dumps(new)) == _path(root)
    assert len(calls) == 1
    src, dst, content = calls[0]
    assert dst == _path(root)
    assert src.parent == _path(root).parent and src != dst
    assert content == new


def test_path_prints_the_state_file_beside_the_lock(root: Path) -> None:
    r = _run(root, "path", "--repo", REPO, "--target", MINE)
    assert r.returncode == 0
    assert Path(r.stdout.strip()) == _path(root)
    assert _path(root).name == f"r5-active-{REPO}--{MINE}.json"


# ------------------------------------------------------------------ hook
#
# Sources for the hook's inputs and expected values (opensrm-uhq8), never the
# script: the PreToolUse payload is ``{"tool_name", "tool_input"}`` with
# ``tool_input.command`` for Bash and ``file_path`` (``notebook_path`` for
# NotebookEdit) for the file tools, and exit 2 blocks the call; bash(1)
# REDIRECTION for which operators write their target (``>``, ``>>``, ``>|``,
# ``&>``, ``<>``) and which do not (``<``, ``2>&1``, ``<<<``); bash(1) Here
# Documents for a heredoc body being data; the commands' own manuals for
# which argument they write (mv moves its source, cp/install/ln write the
# last operand, sed -i / perl -i edit their files, dd writes ``of=``). The
# flni incident's own command shape is the first refused case.

STATE = "/eco/.claude/r5-active-nthlayer.json"


def _bash(command: str) -> str:
    return json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})


def _hook(payload: str) -> int:
    out, err = io.StringIO(), io.StringIO()
    old_stdin = sys.stdin
    sys.stdin = io.StringIO(payload)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            return rs.main(["hook"])
    finally:
        sys.stdin = old_stdin


@pytest.mark.parametrize("command", [
    pytest.param(f"jq '.audit_trail += [1]' {STATE} > {STATE}.tmp && mv {STATE}.tmp {STATE}", id="flni-incident-shape"),
    pytest.param(f"jq . x > {STATE}", id="redirect"),
    pytest.param(f"jq . x >{STATE}", id="redirect-touching"),
    pytest.param(f"jq . x >> '{STATE}'", id="append-quoted"),
    pytest.param(f"jq . x >| {STATE}", id="clobber"),
    pytest.param(f"jq . x &> {STATE}", id="stdout-and-stderr"),
    pytest.param(f"exec 3<> {STATE}", id="read-write-open"),
    pytest.param(f"jq . x >& {STATE}", id="redirect-ampersand-form"),
    pytest.param(f"cat x | tee {STATE}", id="tee"),
    pytest.param(f"cat x | tee -a {STATE} >/dev/null", id="tee-append"),
    pytest.param(f"mv {STATE} /tmp/aside.json", id="mv-source"),
    pytest.param(f"mv /tmp/new.json {STATE}", id="mv-destination"),
    pytest.param(f"cp /tmp/new.json {STATE}", id="cp-destination"),
    pytest.param(f"install -m 644 /tmp/new.json {STATE}", id="install-destination"),
    pytest.param(f"ln -sf /tmp/new.json {STATE}", id="ln-destination"),
    pytest.param(f"rm -f {STATE}", id="rm"),
    pytest.param(f"unlink {STATE}", id="unlink"),
    pytest.param(f"truncate -s 0 {STATE}", id="truncate"),
    pytest.param(f"sed -i 's/a/b/' {STATE}", id="sed-i"),
    pytest.param(f"sed -Ei 's/a/b/' {STATE}", id="sed-combined-flags"),
    pytest.param(f"sed --in-place 's/a/b/' {STATE}", id="sed-in-place-long"),
    pytest.param(f"perl -pi -e 's/a/b/' {STATE}", id="perl-pi"),
    pytest.param(f"dd if=/tmp/new.json of={STATE}", id="dd-of"),
    pytest.param(f"echo ok; FOO=1 rm {STATE}", id="after-separator-with-assignment"),
    pytest.param(f"echo ok\nrm {STATE}", id="second-line"),
    pytest.param(f"X=$(rm {STATE})", id="in-substitution"),
    pytest.param("(cd /eco && rm .claude/r5-active-nthlayer.json)", id="in-subshell-relative"),
    pytest.param(f"sudo rm {STATE}", id="wrapped"),
    pytest.param(f"echo 'unbalanced {STATE}", id="unparseable-naming-a-state"),
    pytest.param(f"x=$(rm {STATE}", id="unclosed-substitution"),
    pytest.param(f"(jq . a.json)>{STATE}", id="redirect-after-subshell"),
    pytest.param(f"true;>{STATE}", id="redirect-after-semicolon"),
    pytest.param(f"(>{STATE})", id="redirect-inside-subshell"),
    pytest.param(f"jq . x 2>{STATE}", id="stderr-redirect"),
    pytest.param(f'jq . x > "{STATE}"', id="redirect-double-quoted"),
    pytest.param(f'x="$(rm {STATE})"', id="substitution-in-double-quotes"),
    pytest.param(f"echo `rm {STATE}`", id="backquote-substitution"),
    pytest.param(f'echo "`rm {STATE}`"', id="backquote-in-double-quotes"),
    pytest.param(f"a && rm {STATE}", id="after-and"),
    pytest.param(f"a || rm {STATE}", id="after-or"),
    pytest.param(f"a |& tee {STATE}", id="after-pipe-stderr"),
    pytest.param(f"env -i rm {STATE}", id="wrapper-with-flag"),
    pytest.param(f"sudo -u me rm {STATE}", id="wrapper-flag-with-value"),
    pytest.param(f"perl -i.bak -pe 1 {STATE}", id="perl-i-with-suffix"),
    pytest.param(f"sed -n -i 's/a/b/' {STATE}", id="sed-i-separate-flag"),
    pytest.param(f"cp new.json {STATE} 2>/dev/null", id="cp-destination-then-stderr-redirect"),
    pytest.param(f"cp new.json {STATE} 2>&1 | tail", id="cp-destination-then-fd-duplication"),
    pytest.param(f"ln -sf new.json {STATE} {{fd}}>/dev/null", id="ln-destination-then-named-fd"),
    pytest.param(f"jq . x 3>{STATE}", id="numbered-fd-redirect"),
    pytest.param(f"perl -0pi -e 's/a/b/' {STATE}", id="perl-0-then-i"),
    pytest.param(f"perl -l012pi -e 1 {STATE}", id="perl-l-digits-then-i"),
    pytest.param(f"time -p rm {STATE}", id="time-p-takes-no-value"),
    pytest.param(f"command -p rm {STATE}", id="command-p-takes-no-value"),
    pytest.param(f"exec -a name rm {STATE}", id="exec-a-takes-a-value"),
    pytest.param(f"env -u HOME rm {STATE}", id="env-u-takes-a-value"),
    pytest.param(f"jq . x > {STATE} # it's the state", id="write-before-a-comment"),
    pytest.param(f"# don't do this by hand\nrm {STATE}", id="write-after-a-comment-line"),
    pytest.param(f"jq . x  # first\nrm {STATE}", id="comment-ends-at-its-newline"),
    pytest.param(f"echo a#b > {STATE}", id="hash-inside-a-word-then-redirect"),
    pytest.param("rm /eco/.claude/r5-active-*", id="glob-ending-in-star"),
    pytest.param("rm /eco/.claude/r5-active-nthlayer.js?n", id="glob-with-question-mark"),
    pytest.param("cp -t /eco/.claude/ /tmp/r5-active-nthlayer.json", id="cp-t-lands-a-state-name"),
    pytest.param(f"rm -f \\\n{STATE}", id="backslash-newline-continues"),
    pytest.param(f"true\\\n# ; rm {STATE}", id="backslash-newline-joins-a-hash"),
    pytest.param(f"sed -i -e 's/r5-active-*//' {STATE}", id="sed-e-script-then-state"),
    pytest.param(f"sed -i --expression='s/a/b/' {STATE}", id="sed-long-expression-then-state"),
    pytest.param(f"sed -i -f /tmp/script.sed {STATE}", id="sed-f-script-file-then-state"),
    pytest.param(f"sed -i -es/a/b/ {STATE}", id="sed-attached-e-value-then-state"),
    # bash(1) Pattern Matching, QUOTING and Command Substitution:
    pytest.param("rm /eco/.claude/r5-active-nthlayer.jso[n]", id="bracket-glob"),
    pytest.param(f'x="$(echo \\) ; rm {STATE})"', id="escaped-paren-inside-quoted-substitution"),
    pytest.param("rm /eco/.claude/r5-active-nthlayer.jso\\n", id="escaped-letter-in-a-path"),
    pytest.param(f"echo `jq . {STATE}", id="unclosed-backquote"),
    pytest.param("x=" + '"$(echo ' * 9 + f"jq . {STATE}" + ')"' * 9, id="quoted-substitutions-one-past-the-limit"),
    # a command named by its path; nohup(1), shred(1), time(1) -o:
    pytest.param(f"/bin/rm -f {STATE}", id="command-by-absolute-path"),
    pytest.param(f"/usr/bin/sudo rm {STATE}", id="wrapper-by-absolute-path"),
    pytest.param(f"nohup rm {STATE}", id="nohup-wrapper"),
    pytest.param(f"shred -u {STATE}", id="shred"),
    pytest.param(f"time -o /tmp/t rm {STATE}", id="time-o-takes-a-value"),
    # sed(1) --in-place=SUFFIX, --file=; perlrun(1) -E:
    pytest.param(f"sed --in-place=.bak 's/a/b/' {STATE}", id="sed-in-place-with-suffix"),
    pytest.param(f"sed -i --file=s.sed {STATE}", id="sed-long-file-then-state"),
    pytest.param(f"perl -pi -E 's/a/b/' {STATE}", id="perl-E-script-then-state"),
    # perlrun(1): "-" as the program name reads the program from stdin.
    pytest.param(f"printf 's/a/b/' | perl -pi - {STATE}", id="perl-program-from-stdin"),
    # cp(1) (GNU) permutes options, so the destination is the last operand:
    pytest.param(f"cp new.json {STATE} -v", id="cp-destination-before-an-option"),
    pytest.param(f"perl -pi -e 's/r5-active-.*//' notes.md {STATE}", id="perl-e-then-two-files"),
    pytest.param(f'x="$(cat $(ls) > {STATE})"', id="redirect-after-nested-substitution"),
    pytest.param(f'x="$(rm {STATE}', id="unclosed-quoted-substitution"),
    pytest.param("x=" + '"$(echo ' * 10 + f"jq . {STATE}" + ')"' * 10, id="quoted-substitutions-nested-too-deep"),
])
def test_hook_refuses_a_bash_write_to_a_state_file(command: str) -> None:
    assert _hook(_bash(command)) == 2


@pytest.mark.parametrize("command", [
    pytest.param(f"jq . {STATE}", id="jq-read"),
    pytest.param(f"cat {STATE} > /tmp/copy.json", id="read-redirected-elsewhere"),
    pytest.param(f"jq . {STATE} 2>&1 | head", id="fd-duplication"),
    pytest.param(f"jq . < {STATE}", id="input-redirection"),
    pytest.param(f"tee /tmp/out.json < {STATE}", id="input-redirection-into-a-writer"),
    pytest.param(f"cp {STATE} /tmp/copy.json", id="cp-source"),
    pytest.param(f"sed -n 1p {STATE}", id="sed-without-i"),
    pytest.param("ls -la /eco/.claude/ | grep r5-active-", id="mention-not-a-path"),
    pytest.param(f"git commit -F - <<'EOF'\nrm {STATE}\nEOF", id="heredoc-body-is-data"),
    pytest.param("jq . x > $SF", id="computed-path-not-seen"),
    pytest.param(f"jq '.a=1' {STATE} | /eco/.claude/bin/r5-state.sh write --repo nthlayer --target b",
                 id="the-guarded-writer"),
    pytest.param("rm -f /eco/.claude/r5-state-flni-completed.json", id="an-archive-is-not-a-state"),
    pytest.param("echo nothing to see", id="no-state-named"),
    pytest.param(f'grep -c ">" {STATE}', id="quoted-greater-than-is-text"),
    pytest.param(f'grep "|" {STATE} | head', id="quoted-pipe-is-text"),
    pytest.param(f"echo '$(rm {STATE})'", id="single-quoted-substitution-is-text"),
    pytest.param(f"echo 'x > {STATE}'", id="single-quoted-redirect-is-text"),
    pytest.param(f"perl -Mstrict -ne 'print' {STATE}", id="perl-value-flag-before-i"),
    pytest.param(f"sed -ne p {STATE}", id="sed-e-value-not-i"),
    pytest.param(f"/eco/.claude/bin/r5-record.sh build {STATE} > /eco/record.json", id="record-build"),
    pytest.param(f'x="$(echo ")")"; jq . {STATE}', id="quoted-paren-inside-substitution"),
    pytest.param(f'x="$(cat $(ls))"; jq . {STATE}', id="nested-substitution"),
    pytest.param("echo 'unbalanced", id="unparseable-naming-nothing"),
    pytest.param(f"cp {STATE} /tmp/copy.json 2>/dev/null", id="cp-source-then-stderr-redirect"),
    pytest.param(f"cp new.json {STATE} '2'>/dev/null", id="quoted-digit-is-a-word"),
    pytest.param(f"perl -C7 -ne 'print' {STATE}", id="perl-C-value-holds-no-i"),
    pytest.param(f"jq .passes {STATE}  # what's open", id="apostrophe-in-a-comment"),
    pytest.param(f"# don't touch by hand\njq . {STATE}", id="comment-line-before-a-read"),
    pytest.param(f"jq . {STATE} # > {STATE}", id="redirect-inside-a-comment"),
    pytest.param(f"echo a#b > /tmp/x; jq . {STATE}", id="hash-inside-a-word-is-not-a-comment"),
    pytest.param("ls /eco/.claude/r5-active-*", id="glob-read"),
    pytest.param(f"dd if={STATE} of=/tmp/x", id="dd-reads-if"),
    pytest.param("sed -i --expression 's/r5-active-*//' notes.md", id="sed-long-expression-separate-value"),
    pytest.param(f'x="$(echo "\\")")"; jq . {STATE}', id="escaped-quote-inside-quoted-substitution"),
    pytest.param("sed -i -l 80 's/r5-active-*//' notes.md", id="sed-l-value-is-not-a-script"),
    pytest.param("x=" + '"$(echo ' * 8 + f"jq . {STATE}" + ')"' * 8, id="quoted-substitutions-at-the-limit"),
    # perlrun(1) -C: its letters (S, i, o, D ...) are I/O layers, not -i.
    pytest.param(f"perl -CSi -ne 'print' {STATE}", id="perl-C-layer-letters-hold-no-i"),
    # bash(1) refuses a redirection with no word; nothing runs, nothing is written.
    pytest.param(f"cat {STATE} >", id="redirection-without-a-target"),
    pytest.param("sed -i 's/r5-active-*//' docs/r5-gate.md", id="sed-script-naming-a-state-glob"),
    pytest.param("sed -i 's|r5-active-[a-z]*|X|' docs/r5-gate.md", id="sed-script-with-a-bracket"),
    pytest.param("perl -pi -e 's/r5-active-.*//' notes.md", id="perl-e-script-naming-a-state-glob"),
    pytest.param("sed -i -e 's/a/b/' -e 's/r5-active-*//' notes.md", id="sed-two-e-scripts"),
    pytest.param(f"sed -i {STATE}.sed notes.md", id="sed-script-operand-named-like-a-state"),
])
def test_hook_allows_reads_and_the_guarded_tools(command: str) -> None:
    assert _hook(_bash(command)) == 0


@pytest.mark.parametrize("tool,key", [("Write", "file_path"), ("Edit", "file_path"),
                                      ("MultiEdit", "file_path"), ("NotebookEdit", "notebook_path")])
def test_hook_refuses_the_file_tools_on_a_state_file(tool: str, key: str) -> None:
    assert _hook(json.dumps({"tool_name": tool, "tool_input": {key: STATE}})) == 2


@pytest.mark.parametrize("payload", [
    pytest.param({"tool_name": "Write", "tool_input": {"file_path": "/eco/.claude/r5-state-x-completed.json"}},
                 id="write-an-archive"),
    pytest.param({"tool_name": "Read", "tool_input": {"file_path": STATE}}, id="read-tool"),
    pytest.param({"tool_name": "Agent", "tool_input": {"prompt": f"read {STATE}"}}, id="other-tool"),
])
def test_hook_allows_other_files_and_tools(payload: dict) -> None:
    assert _hook(json.dumps(payload)) == 0


@pytest.mark.parametrize("payload,expected", [
    pytest.param(f"not json, but names {STATE}", 2, id="unreadable-naming-a-state"),
    pytest.param("not json at all", 0, id="unreadable-naming-nothing"),
    pytest.param(json.dumps({"tool_name": "Bash", "tool_input": f"rm {STATE}"}), 2, id="input-not-an-object"),
    pytest.param(json.dumps([f"rm {STATE}"]), 2, id="payload-not-an-object"),
])
def test_hook_refuses_an_unreadable_payload_only_when_it_names_a_state(payload: str, expected: int) -> None:
    assert _hook(payload) == expected


def test_hook_gives_its_reason_on_stderr_only() -> None:
    # On exit 2 Claude Code shows the hook's stderr to the model; stdout is not.
    out, err = io.StringIO(), io.StringIO()
    old_stdin = sys.stdin
    sys.stdin = io.StringIO(_bash(f"rm {STATE}"))
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = rs.main(["hook"])
    finally:
        sys.stdin = old_stdin
    assert (code, out.getvalue()) == (2, "")
    assert STATE in err.getvalue()


def test_hook_runs_as_a_command_without_root(monkeypatch) -> None:
    # The workspace hook pipes the payload into the file; it passes no --root.
    monkeypatch.delenv("NTHLAYER_ECOSYSTEM_ROOT", raising=False)
    r = subprocess.run([sys.executable, str(SCRIPT), "hook"], input=_bash(f"rm {STATE}"),
                       capture_output=True, text=True)
    assert r.returncode == 2
    r = subprocess.run([sys.executable, str(SCRIPT), "hook"], input=_bash(f"jq . {STATE}"),
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


# ------------------------------------------------ shared scanner [o930]

def test_a_read_after_an_ansi_c_quote_is_allowed() -> None:
    """bash(1), QUOTING: $'it\\'s' is one word. The guard's own scanner could
    not read it, so a later read of a state file was refused as unparseable;
    shell_scan (opensrm-o930) reads it, and the read passes."""
    assert _hook(_bash("echo $'it\\'s' > /tmp/x; cat .claude/r5-active-nthlayer.json")) == 0
    assert _hook(_bash("echo $'it\\'s' > .claude/r5-active-nthlayer.json")) == 2


def test_the_guard_reads_commands_with_the_shared_scanner() -> None:
    """One reading for both hooks: the guard and the merge check import the
    same scanner, not copies of it."""
    import shell_scan
    from r5_merge_check import shell_scan as merge_checks_scanner

    assert _hook(_bash("cat .claude/r5-active-nthlayer.json")) == 0
    assert sys.modules["shell_scan"] is shell_scan is merge_checks_scanner


@pytest.mark.parametrize("command", ["cp x &>/dev/null .claude/r5-active-nthlayer.json",
                                     "cp x &>>log .claude/r5-active-nthlayer.json"],
                         ids=["both", "both-append"])
def test_a_destination_after_a_both_streams_redirection_is_still_seen(command: str) -> None:
    """bash(1), REDIRECTION: cp's destination after &>/dev/null is still cp's
    last argument (correctness, opensrm-o930)."""
    assert _hook(_bash(command)) == 2


@pytest.mark.parametrize("command", ["tee $(echo x) .claude/r5-active-nthlayer.json",
                                     "cp <(echo x) .claude/r5-active-nthlayer.json"],
                         ids=["command-substitution", "process-substitution"])
def test_a_target_after_an_unquoted_substitution_is_still_seen(command: str) -> None:
    """bash(1): the substitution is one argument; the state file after it is
    still tee's or cp's (edge cases, opensrm-o930)."""
    assert _hook(_bash(command)) == 2

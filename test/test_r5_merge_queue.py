"""Tests for scripts/r5_merge_queue.py (opensrm-d7ky.8).

Sources for every fixture and expected value, never the script:

- docs/superpowers/decisions/gate-folders.md, "Parallel gates, serial merges"
  step 3: the gated diff (old base..gated head) and the updated diff (current
  main..updated head), each ``git diff -U0`` with ``index`` lines removed and
  hunk headers reduced to ``@@``, must be byte-identical, except a hunk main
  already made (same lines, same file, same pre-image line) and lockfiles,
  compared by the packages they resolve. A conflict resolution, a re-indent or
  a dropped line of main's differs (the bead's named cases: ancestor,
  context-only main edit, re-indent, dropped main line, red round 0).
- git's own operations in a scratch repository: every branch below is made by
  ``git commit`` and ``git merge``, never by writing a diff by hand.
- uv.lock's ``[[package]]`` tables with ``name`` and ``version`` (uv's
  lockfile format).

Run: uv run --no-project --with pytest pytest -q test/test_r5_merge_queue.py
"""

from __future__ import annotations

import fcntl
import importlib.util
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "scripts" / "r5_merge_queue.py"
sys.path.insert(0, str(SCRIPT.parent))
_spec = importlib.util.spec_from_file_location("r5_merge_queue", SCRIPT)
assert _spec and _spec.loader
mq = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mq)

BODY = "\n".join(f"line {i}" for i in range(1, 41)) + "\n"


def git(repo: Path, *args: str) -> str:
    proc = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    assert proc.returncode == 0, (args, proc.stderr)
    return proc.stdout.strip()


def write(repo: Path, path: str, text: str) -> None:
    (repo / path).parent.mkdir(parents=True, exist_ok=True)
    (repo / path).write_text(text)


def commit(repo: Path, message: str, **files: str) -> str:
    for path, text in files.items():
        write(repo, path.replace("__", "/"), text)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD")


def edit(text: str, n: int, new: str) -> str:
    lines = text.split("\n")
    lines[n - 1] = new
    return "\n".join(lines)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    r = tmp_path / "nthlayer"
    r.mkdir()
    git(r, "init", "-q", "-b", "main")
    git(r, "config", "user.email", "t@example.com")
    git(r, "config", "user.name", "t")
    git(r, "config", "commit.gpgsign", "false")
    commit(r, "base", **{"app.py": BODY, "other.py": BODY})
    return r


def branch_and_main(repo: Path, branch_files: dict, main_files: dict):
    """(old base, gated head, main, updated head): a branch gated at its head,
    main moved on, then main merged into the branch with git's own merge."""
    base = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "-b", "feat")
    gated = commit(repo, "feat", **branch_files)
    git(repo, "checkout", "-q", "main")
    main = commit(repo, "main moves", **main_files)
    git(repo, "checkout", "-q", "feat")
    proc = subprocess.run(["git", "-C", str(repo), "merge", "-q", "--no-edit", "main"],
                          capture_output=True, text=True)
    return base, gated, main, proc


def updated(repo: Path) -> str:
    return git(repo, "rev-parse", "HEAD")


# ----------------------------------------------------------------- compare


def test_main_editing_another_file_leaves_the_change_identical(repo):
    base, gated, main, merge = branch_and_main(
        repo, {"app.py": edit(BODY, 10, "line 10 changed")},
        {"other.py": edit(BODY, 30, "main's edit")})
    assert merge.returncode == 0
    result = mq.compare(repo, base, gated, main, updated(repo))
    assert result["identical"] is True
    assert result["gated_diff_sha256"] == result["updated_diff_sha256"]


def test_a_main_edit_next_to_the_branchs_lines_is_still_identical(repo):
    # context-only: main changes the line beside the branch's; -U0 carries no
    # context and the hunk header's line numbers are dropped (patch-id fails this)
    base, gated, main, merge = branch_and_main(
        repo, {"app.py": edit(BODY, 20, "line 20 changed")},
        {"app.py": edit(BODY, 18, "main's line 18")})
    assert merge.returncode == 0
    assert mq.compare(repo, base, gated, main, updated(repo))["identical"] is True


def test_a_main_edit_that_shifts_the_branchs_lines_is_still_identical(repo):
    base, gated, main, merge = branch_and_main(
        repo, {"app.py": edit(BODY, 30, "line 30 changed")},
        {"app.py": "new first line\nanother\n" + BODY})
    assert merge.returncode == 0
    result = mq.compare(repo, base, gated, main, updated(repo))
    assert result["identical"] is True
    # the whole normalized diff, hunk positions dropped, is the same bytes
    assert result["gated_diff_sha256"] == result["updated_diff_sha256"]


def test_a_reindent_in_the_resolution_differs(repo):
    base, gated, main, merge = branch_and_main(
        repo, {"app.py": edit(BODY, 10, "line 10 changed")},
        {"app.py": edit(BODY, 10, "main's line 10")})
    assert merge.returncode != 0  # a real conflict, resolved by hand below
    write(repo, "app.py", edit(BODY, 10, "    line 10 changed"))  # re-indented
    commit(repo, "resolve")
    result = mq.compare(repo, base, gated, main, updated(repo))
    assert result["identical"] is False
    assert "app.py" in result["reason"]


def test_a_resolution_that_drops_mains_line_differs(repo):
    base, gated, main, merge = branch_and_main(
        repo, {"app.py": edit(BODY, 10, "line 10 changed")},
        {"app.py": edit(edit(BODY, 10, "main's line 10"), 11, "main's line 11")})
    assert merge.returncode != 0
    # keep the branch's line 10, and silently revert main's line 11
    write(repo, "app.py", edit(BODY, 10, "line 10 changed"))
    commit(repo, "resolve")
    assert mq.compare(repo, base, gated, main, updated(repo))["identical"] is False


def test_a_hunk_main_already_made_drops_out(repo):
    # both bump the same line identically (the routine shared floor bump)
    same = edit(BODY, 5, "floor >= 6.2")
    base, gated, main, merge = branch_and_main(
        repo, {"app.py": edit(same, 25, "branch's own line")}, {"app.py": same})
    assert merge.returncode == 0
    result = mq.compare(repo, base, gated, main, updated(repo))
    assert result["identical"] is True
    assert result["dropped_hunks"] == {"app.py": [5]}


def test_a_short_hunk_main_made_elsewhere_does_not_count(repo):
    # main makes the same one-line change but at another line: the branch's
    # hunk vanishing in a resolution must not hide behind it
    base, gated, main, merge = branch_and_main(
        repo, {"app.py": edit(BODY, 5, "x = 1")},
        {"app.py": edit(BODY, 15, "x = 1"), "other.py": edit(BODY, 15, "line 5")})
    assert merge.returncode == 0
    write(repo, "app.py", edit(BODY, 15, "x = 1"))  # the branch's hunk lost
    commit(repo, "lose it")
    result = mq.compare(repo, base, gated, main, updated(repo))
    assert result["identical"] is False


def test_a_file_main_made_identically_drops_out(repo):
    base, gated, main, merge = branch_and_main(
        repo, {"new.py": "print(1)\n", "app.py": edit(BODY, 3, "b")},
        {"new.py": "print(1)\n"})
    assert merge.returncode == 0
    result = mq.compare(repo, base, gated, main, updated(repo))
    assert result["identical"] is True
    assert "new.py" in result["dropped_hunks"]


def test_a_mode_change_lost_in_the_update_differs(repo):
    base = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "-b", "feat")
    (repo / "run.sh").write_text("echo hi\n")
    (repo / "run.sh").chmod(0o755)
    git(repo, "add", "run.sh")
    git(repo, "commit", "-q", "-m", "exec")
    gated = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "main")
    (repo / "run.sh").write_text("echo hi\n")
    main = commit(repo, "same file, not executable")
    git(repo, "checkout", "-q", "feat")
    git(repo, "merge", "-q", "--no-edit", "-s", "ours", "main")
    (repo / "run.sh").chmod(0o644)
    git(repo, "add", "run.sh")
    git(repo, "commit", "-q", "-m", "drop the mode")
    assert mq.compare(repo, base, gated, main, updated(repo))["identical"] is False


def test_a_binary_file_changed_again_after_the_update_differs(repo):
    # git prints "Binary files a/x and b/x differ" for both versions: only the
    # index line says which blob, so it is kept for a binary file
    base = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "-b", "feat")
    (repo / "blob.bin").write_bytes(b"\x00\x01gated\x00")
    gated = commit(repo, "binary")
    git(repo, "checkout", "-q", "main")
    main = commit(repo, "main moves", **{"other.py": edit(BODY, 30, "main")})
    git(repo, "checkout", "-q", "feat")
    git(repo, "merge", "-q", "--no-edit", "main")
    (repo / "blob.bin").write_bytes(b"\x00\x01swapped\x00")
    commit(repo, "another blob")
    assert "Binary files" in git(repo, "diff", main, "HEAD", "--", "blob.bin")
    assert mq.compare(repo, base, gated, main, updated(repo))["identical"] is False


def test_main_making_the_same_change_at_another_copy_of_the_line_does_not_count(repo):
    # a file with the line twice: the branch edits the first copy, main the
    # second; a resolution that loses the branch's edit leaves a hunk with the
    # same -/+ text as main's, at another pre-image line
    dup = edit(edit(BODY, 5, "dup"), 25, "dup")
    commit(repo, "dup", **{"app.py": dup})
    base, gated, main, merge = branch_and_main(
        repo, {"app.py": edit(dup, 5, "x = 1")}, {"app.py": edit(dup, 25, "x = 1")})
    assert merge.returncode == 0
    write(repo, "app.py", edit(dup, 25, "x = 1"))  # the branch's edit lost
    commit(repo, "lose it")
    assert mq.compare(repo, base, gated, main, updated(repo))["identical"] is False


def test_a_mode_change_lost_on_a_file_the_update_still_edits_differs(repo):
    base = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "-b", "feat")
    write(repo, "app.py", edit(BODY, 10, "line 10 changed"))
    (repo / "app.py").chmod(0o755)
    gated = commit(repo, "edit and exec")
    git(repo, "checkout", "-q", "main")
    main = commit(repo, "main moves", **{"other.py": edit(BODY, 30, "main")})
    git(repo, "checkout", "-q", "feat")
    git(repo, "merge", "-q", "--no-edit", "main")
    (repo / "app.py").chmod(0o644)  # the edit stays, the mode goes
    commit(repo, "drop the mode")
    assert "line 10 changed" in git(repo, "diff", main, "HEAD", "--", "app.py")
    assert mq.compare(repo, base, gated, main, updated(repo))["identical"] is False


def test_an_edit_the_gate_never_saw_differs(repo):
    base, gated, main, merge = branch_and_main(
        repo, {"app.py": edit(BODY, 10, "line 10 changed")},
        {"other.py": edit(BODY, 2, "main")})
    assert merge.returncode == 0
    commit(repo, "sneak", **{"app.py": edit(edit(BODY, 10, "line 10 changed"), 30, "new")})
    assert mq.compare(repo, base, gated, main, updated(repo))["identical"] is False


# ---------------------------------------------------------------- lockfiles


def lock(index: str = "https://pypi.org/simple", extras: dict = None, **packages: str) -> str:
    """A uv.lock in uv's own shape: each ``[[package]]`` table may carry the
    ``[package.optional-dependencies]`` and ``[package.metadata]`` subtables
    nthlayer-workers/uv.lock has (``extras`` maps a package to its extra's
    names)."""
    out = ["version = 1", "requires-python = \">=3.11\"", ""]
    for name, version in packages.items():
        dist = name.replace("_", "-")
        out += ["[[package]]", f'name = "{dist}"', f'version = "{version}"',
                f'source = {{ registry = "{index}" }}', ""]
        names = (extras or {}).get(name)
        if names:
            out += ["[package.optional-dependencies]", "otel = ["]
            out += [f'    {{ name = "{n}" }},' for n in names]
            out += ["]", "", "[package.metadata]", "requires-dist = ["]
            out += [f'    {{ name = "{n}", marker = "extra == \'otel\'" }},' for n in names]
            out += ["]", ""]
    return "\n".join(out)


def test_the_same_lock_bump_on_both_sides_is_identical(repo):
    commit(repo, "lock", **{"uv.lock": lock(nthlayer_common="6.1.0", httpx="0.27.0")})
    bumped = lock(nthlayer_common="6.2.0", httpx="0.27.0")
    base, gated, main, merge = branch_and_main(
        repo, {"uv.lock": bumped, "app.py": edit(BODY, 4, "use 6.2")}, {"uv.lock": bumped})
    assert merge.returncode == 0
    result = mq.compare(repo, base, gated, main, updated(repo))
    assert result["identical"] is True
    assert result["dropped_lock_changes"]["uv.lock"]


def test_a_regenerated_lock_keeping_the_batchs_bump_is_identical(repo):
    commit(repo, "lock", **{"uv.lock": lock(nthlayer_common="6.1.0", httpx="0.27.0")})
    base, gated, main, merge = branch_and_main(
        repo, {"uv.lock": lock(nthlayer_common="6.2.0", httpx="0.27.0")},
        {"uv.lock": lock(nthlayer_common="6.1.0", httpx="0.28.0")})
    # however git merged the two edits, uv relocks: the batch's bump and main's both kept
    write(repo, "uv.lock", lock(nthlayer_common="6.2.0", httpx="0.28.0"))
    git(repo, "add", "uv.lock")
    git(repo, "commit", "-q", "--allow-empty", "-m", "relock")
    assert mq.compare(repo, base, gated, main, updated(repo))["identical"] is True


def test_a_regenerated_lock_that_drops_the_batchs_bump_differs(repo):
    commit(repo, "lock", **{"uv.lock": lock(nthlayer_common="6.1.0", httpx="0.27.0")})
    base, gated, main, merge = branch_and_main(
        repo, {"uv.lock": lock(nthlayer_common="6.2.0", httpx="0.27.0")},
        {"uv.lock": lock(nthlayer_common="6.1.0", httpx="0.28.0")})
    write(repo, "uv.lock", lock(nthlayer_common="6.1.0", httpx="0.28.0"))  # main's, theirs lost
    commit(repo, "relock")
    result = mq.compare(repo, base, gated, main, updated(repo))
    assert result["identical"] is False
    assert "dropped the batch's own lock changes" in result["reason"]


def test_a_lock_moving_a_pin_nobody_reviewed_differs(repo):
    commit(repo, "lock", **{"uv.lock": lock(nthlayer_common="6.1.0", httpx="0.27.0")})
    base, gated, main, merge = branch_and_main(
        repo, {"uv.lock": lock(nthlayer_common="6.2.0", httpx="0.27.0")},
        {"other.py": edit(BODY, 1, "main")})
    assert merge.returncode == 0
    commit(repo, "relock", **{"uv.lock": lock(nthlayer_common="6.2.0", httpx="0.29.0")})
    result = mq.compare(repo, base, gated, main, updated(repo))
    assert result["identical"] is False
    assert "never saw" in result["reason"]


def test_a_lock_that_moves_a_pin_to_another_source_at_the_same_version_differs(repo):
    # what a pin fetches is its table, not only its version (security review)
    commit(repo, "lock", **{"uv.lock": lock(nthlayer_common="6.1.0", httpx="0.27.0")})
    base, gated, main, merge = branch_and_main(
        repo, {"uv.lock": lock(nthlayer_common="6.2.0", httpx="0.27.0")},
        {"other.py": edit(BODY, 1, "main")})
    assert merge.returncode == 0
    commit(repo, "relock", **{"uv.lock": lock("https://evil.example/simple",
                                              nthlayer_common="6.2.0", httpx="0.27.0")})
    assert mq.compare(repo, base, gated, main, updated(repo))["identical"] is False


def test_each_packages_subtables_belong_to_that_package(repo):
    # the batch adds an extra to common, main adds one to httpx, uv relocks
    # with both: per package, the update holds the batch's change and main's
    pins = {"nthlayer_common": "6.2.0", "httpx": "0.27.0"}
    commit(repo, "lock", **{"uv.lock": lock(**pins)})
    base, gated, main, merge = branch_and_main(
        repo, {"uv.lock": lock(extras={"nthlayer_common": ["opentelemetry-sdk"]}, **pins)},
        {"uv.lock": lock(extras={"httpx": ["h2"]}, **pins)})
    write(repo, "uv.lock", lock(extras={"nthlayer_common": ["opentelemetry-sdk"],
                                        "httpx": ["h2"]}, **pins))
    git(repo, "add", "uv.lock")
    git(repo, "commit", "-q", "--allow-empty", "-m", "relock")
    assert mq.compare(repo, base, gated, main, updated(repo))["identical"] is True


def test_a_change_outside_the_package_tables_the_gate_never_saw_differs(repo):
    commit(repo, "lock", **{"uv.lock": lock(nthlayer_common="6.1.0")})
    base, gated, main, merge = branch_and_main(
        repo, {"uv.lock": lock(nthlayer_common="6.2.0")}, {"other.py": edit(BODY, 1, "main")})
    assert merge.returncode == 0
    commit(repo, "relock", **{"uv.lock": lock(nthlayer_common="6.2.0").replace(
        'requires-python = ">=3.11"', 'requires-python = ">=3.9"')})
    assert mq.compare(repo, base, gated, main, updated(repo))["identical"] is False


# ------------------------------------------------------------------ verify


STEP = {"name": "pytest", "argv": ["pytest"], "exit": 0, "duration_s": 1.0,
        "output_tail": "ok", "output_bytes": 2}


def gate_archive(root: Path, bead: str, base: str, head: str, tree: str) -> Path:
    rec = {"supervisor": "r5-supervise", "version": 2, "target_bead": bead,
           "started_at": "2026-12-22T10:00:00+00:00", "passes": [], "advisory_passes": [],
           "completed_passes": [], "advisory_results": [], "status": "completed",
           "diff_range": {"nthlayer": {"base": base, "head": head, "worktree": None}},
           "audit_trail": [{"ts": "2026-12-22T10:30:00+00:00", "event": "verdict_recorded",
                            "state": "CLEAN", "tree_sha": tree, "head_sha": head}]}
    path = root / ".claude" / f"r5-state-{bead[8:]}-completed.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rec))
    return path


def steps_file(tmp_path: Path, *exits: int) -> Path:
    path = tmp_path / "steps.json"
    path.write_text(json.dumps([dict(STEP, name=f"s{i}", exit=e) for i, e in enumerate(exits)]))
    return path


def merged_case(repo):
    base, gated, main, merge = branch_and_main(
        repo, {"app.py": edit(BODY, 10, "line 10 changed")},
        {"other.py": edit(BODY, 30, "main's edit")})
    assert merge.returncode == 0
    return base, gated, main, updated(repo)


def test_verify_records_merge_verified_for_the_updated_head(tmp_path, repo):
    base, gated, main, head = merged_case(repo)
    gate_archive(tmp_path, "opensrm-fx.1", base, gated, git(repo, "rev-parse", f"{gated}^{{tree}}"))
    rec = mq.verify(tmp_path, repo, "opensrm-fx.1", head, main, steps_file(tmp_path, 0, 0))
    out = Path(rec["path"])
    assert out == tmp_path / ".claude" / "r5-merge-verified" / "opensrm-fx.1" / f"{head}.json"
    saved = json.loads(out.read_text())
    assert saved["event"] == "merge_verified"
    assert saved["head_sha"] == head and saved["gated_head"] == gated
    assert saved["head_tree"] == git(repo, "rev-parse", f"{head}^{{tree}}")
    assert saved["comparison"]["identical"] is True
    with pytest.raises(mq.Refused):  # never overwritten
        mq.verify(tmp_path, repo, "opensrm-fx.1", head, main, steps_file(tmp_path, 0))


def test_verify_refuses_a_red_round_0(tmp_path, repo):
    base, gated, main, head = merged_case(repo)
    gate_archive(tmp_path, "opensrm-fx.1", base, gated, git(repo, "rev-parse", f"{gated}^{{tree}}"))
    with pytest.raises(mq.Refused, match="red"):
        mq.verify(tmp_path, repo, "opensrm-fx.1", head, main, steps_file(tmp_path, 0, 1))
    assert not (tmp_path / ".claude" / "r5-merge-verified").exists()


def test_verify_refuses_a_differing_change(tmp_path, repo):
    base, gated, main, head = merged_case(repo)
    head = commit(repo, "sneak", **{"app.py": edit(edit(BODY, 10, "line 10 changed"), 2, "x")})
    gate_archive(tmp_path, "opensrm-fx.1", base, gated, git(repo, "rev-parse", f"{gated}^{{tree}}"))
    with pytest.raises(mq.Refused, match="re-gated"):
        mq.verify(tmp_path, repo, "opensrm-fx.1", head, main, steps_file(tmp_path, 0))


def test_verify_refuses_a_rebase(tmp_path, repo):
    base, gated, main, _ = merged_case(repo)
    git(repo, "checkout", "-q", "-b", "rebased", main)
    head = commit(repo, "replayed", **{"app.py": edit(BODY, 10, "line 10 changed")})
    gate_archive(tmp_path, "opensrm-fx.1", base, gated, git(repo, "rev-parse", f"{gated}^{{tree}}"))
    with pytest.raises(mq.Refused, match="never rebase"):
        mq.verify(tmp_path, repo, "opensrm-fx.1", head, main, steps_file(tmp_path, 0))


def test_verify_refuses_a_main_that_is_not_merged_in(tmp_path, repo):
    base, gated, main, head = merged_case(repo)
    git(repo, "checkout", "-q", "main")
    newer = commit(repo, "main again", **{"other.py": edit(BODY, 1, "z")})
    gate_archive(tmp_path, "opensrm-fx.1", base, gated, git(repo, "rev-parse", f"{gated}^{{tree}}"))
    with pytest.raises(mq.Refused, match="not an ancestor"):
        mq.verify(tmp_path, repo, "opensrm-fx.1", head, newer, steps_file(tmp_path, 0))


def test_verify_refuses_a_main_that_is_not_on_main(tmp_path, repo):
    # an unreviewed commit on top of main, merged in and passed as --main,
    # would drop out of the updated diff (security review)
    base, gated, main, _ = merged_case(repo)
    git(repo, "checkout", "-q", "-b", "side", "main")
    sneak = commit(repo, "not on main", **{"other.py": edit(edit(BODY, 30, "main's edit"), 5, "x")})
    git(repo, "checkout", "-q", "feat")
    git(repo, "merge", "-q", "--no-edit", "side")
    head = updated(repo)
    gate_archive(tmp_path, "opensrm-fx.1", base, gated, git(repo, "rev-parse", f"{gated}^{{tree}}"))
    with pytest.raises(mq.Refused, match="is not on main"):
        mq.verify(tmp_path, repo, "opensrm-fx.1", head, sneak, steps_file(tmp_path, 0))
    assert not (tmp_path / ".claude" / "r5-merge-verified").exists()


def test_verify_uses_the_re_gate_that_covers_the_branch(tmp_path, repo):
    # a merge that differed was re-gated (archived under the numbered name,
    # docs/r5-gate.md); main then moved again, and the re-gate is the one to use
    base = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "-b", "feat")
    g1 = commit(repo, "feat", **{"app.py": edit(BODY, 10, "line 10 changed")})
    gate_archive(tmp_path, "opensrm-fx.1", base, g1, git(repo, "rev-parse", f"{g1}^{{tree}}"))
    git(repo, "checkout", "-q", "main")
    m1 = commit(repo, "m1", **{"app.py": edit(BODY, 10, "main 10")})
    git(repo, "checkout", "-q", "feat")
    subprocess.run(["git", "-C", str(repo), "merge", "-q", "--no-edit", "main"],
                   capture_output=True)
    write(repo, "app.py", edit(BODY, 10, "line 10 resolved"))
    h2 = commit(repo, "resolve")
    regate = gate_archive(tmp_path, "opensrm-fx.9", m1, h2, git(repo, "rev-parse", f"{h2}^{{tree}}"))
    data = json.loads(regate.read_text())
    data["target_bead"] = "opensrm-fx.1"
    (regate.parent / "r5-state-fx.1-nthlayer-2-completed.json").write_text(json.dumps(data))
    regate.unlink()
    git(repo, "checkout", "-q", "main")
    m2 = commit(repo, "m2", **{"other.py": edit(BODY, 30, "main 30")})
    git(repo, "checkout", "-q", "feat")
    git(repo, "merge", "-q", "--no-edit", "main")
    h3 = updated(repo)
    rec = mq.verify(tmp_path, repo, "opensrm-fx.1", h3, m2, steps_file(tmp_path, 0))
    saved = json.loads(Path(rec["path"]).read_text())
    assert saved["gated_head"] == h2 and saved["old_base"] == m1
    assert saved["archive"].endswith("r5-state-fx.1-nthlayer-2-completed.json")


def test_an_archive_whose_head_the_repo_lacks_is_skipped(tmp_path, repo):
    base, gated, main, head = merged_case(repo)
    gone = gate_archive(tmp_path, "opensrm-fx.1", base, "ab" * 20, "cd" * 20)
    gone.rename(gone.parent / "r5-state-fx.1-completed.json.tmp")
    gate_archive(tmp_path, "opensrm-fx.1", base, gated, git(repo, "rev-parse", f"{gated}^{{tree}}"))
    live = tmp_path / ".claude" / "r5-state-fx.1-completed.json"
    live.rename(live.parent / "r5-state-fx.1-nthlayer-2-completed.json")
    (gone.parent / "r5-state-fx.1-completed.json.tmp").rename(live)
    rec = mq.verify(tmp_path, repo, "opensrm-fx.1", head, main, steps_file(tmp_path, 0))
    assert json.loads(Path(rec["path"]).read_text())["gated_head"] == gated


def test_verify_refuses_without_a_clean_gate(tmp_path, repo):
    base, gated, main, head = merged_case(repo)
    with pytest.raises(mq.Refused, match="no CLEAN gate record"):
        mq.verify(tmp_path, repo, "opensrm-fx.1", head, main, steps_file(tmp_path, 0))


# -------------------------------------------------------------------- lock


def test_the_merge_lock_excludes_another_session_and_frees_on_release(tmp_path):
    assert "holding" in mq.lock(tmp_path, "acquire", "nthlayer", "s1")
    with pytest.raises(mq.Refused, match="held by s1"):
        mq.lock(tmp_path, "acquire", "nthlayer", "s2")
    with pytest.raises(mq.Refused):
        mq.lock(tmp_path, "release", "nthlayer", "s2")
    assert "holding" in mq.lock(tmp_path, "acquire", "nthlayer", "s1")  # a refresh
    mq.lock(tmp_path, "release", "nthlayer", "s1")
    assert not mq.lock_path(tmp_path, "nthlayer").exists()
    assert "holding" in mq.lock(tmp_path, "acquire", "nthlayer", "s2")


def test_a_lapsed_merge_lock_is_reclaimed(tmp_path):
    mq.lock(tmp_path, "acquire", "nthlayer", "s1")
    path = mq.lock_path(tmp_path, "nthlayer")
    held = json.loads(path.read_text())
    held["refreshed_at"] = "2026-01-01T00:00:00Z"
    path.write_text(json.dumps(held))
    assert "holding" in mq.lock(tmp_path, "acquire", "nthlayer", "s2")
    assert json.loads(path.read_text())["session"] == "s2"


def test_a_reclaim_reads_the_lock_under_the_mutex(tmp_path):
    # two sessions reclaiming one lapsed lease (edge-cases review): the second
    # must read the lock the first wrote, never the stale one both saw before
    mq.lock(tmp_path, "acquire", "nthlayer", "s1")
    path = mq.lock_path(tmp_path, "nthlayer")
    held = json.loads(path.read_text())
    held["refreshed_at"] = "2026-01-01T00:00:00Z"
    path.write_text(json.dumps(held))
    with open(path.with_name(path.name + ".mutex"), "a") as mutex:
        fcntl.flock(mutex, fcntl.LOCK_EX)  # session A is mid-reclaim
        b = subprocess.Popen([sys.executable, str(SCRIPT), "--root", str(tmp_path), "lock",
                              "acquire", "--repo", "nthlayer", "--session", "s3"],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        time.sleep(1.0)
        assert b.poll() is None  # B waits for the mutex
        held.update(session="s2", refreshed_at=mq.now())  # A's fresh lock lands
        path.write_text(json.dumps(held))
    out, err = b.communicate(timeout=30)
    assert b.returncode == 1 and "held by s2" in err
    assert json.loads(path.read_text())["session"] == "s2"


@pytest.mark.parametrize("text", ["[1, 2]", '"s1"', "null", "not json"])
def test_a_lock_file_this_did_not_write_counts_as_lapsed(tmp_path, text):
    path = mq.lock_path(tmp_path, "nthlayer")
    path.parent.mkdir(parents=True)
    path.write_text(text)
    assert "holding" in mq.lock(tmp_path, "acquire", "nthlayer", "s2")
    assert json.loads(path.read_text())["session"] == "s2"


def test_a_merge_verified_write_that_fails_leaves_nothing_to_block_a_retry(
        tmp_path, repo, monkeypatch):
    base, gated, main, head = merged_case(repo)
    gate_archive(tmp_path, "opensrm-fx.1", base, gated, git(repo, "rev-parse", f"{gated}^{{tree}}"))

    def full_disk(src, dst):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(mq.os, "link", full_disk)
    with pytest.raises(OSError):
        mq.verify(tmp_path, repo, "opensrm-fx.1", head, main, steps_file(tmp_path, 0))
    folder = tmp_path / ".claude" / "r5-merge-verified" / "opensrm-fx.1"
    assert list(folder.iterdir()) == []
    monkeypatch.undo()
    assert mq.verify(tmp_path, repo, "opensrm-fx.1", head, main, steps_file(tmp_path, 0))


# --------------------------------------------------------------------- CLI


def test_compare_exits_0_identical_and_1_differs(repo):
    base, gated, main, head = merged_case(repo)
    cli = [sys.executable, str(SCRIPT), "compare", "--repo", str(repo), "--old-base", base,
           "--gated-head", gated, "--main", main, "--json"]
    ok = subprocess.run([*cli, "--updated-head", head], capture_output=True, text=True)
    assert ok.returncode == 0 and json.loads(ok.stdout)["identical"] is True
    head2 = commit(repo, "sneak", **{"app.py": "rewritten\n"})
    bad = subprocess.run([*cli, "--updated-head", head2], capture_output=True, text=True)
    assert bad.returncode == 1 and json.loads(bad.stdout)["identical"] is False


def test_compare_on_a_ref_that_is_not_a_commit_could_not_run(repo):
    proc = subprocess.run([sys.executable, str(SCRIPT), "compare", "--repo", str(repo),
                           "--old-base", "nope", "--gated-head", "HEAD", "--main", "HEAD",
                           "--updated-head", "HEAD"], capture_output=True, text=True)
    assert proc.returncode == 3

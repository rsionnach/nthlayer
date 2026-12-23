"""Tests for scripts/gate_overlap.py (opensrm-d7ky.9).

Sources for every fixture and expected value, never the script:

- the bead and docs/superpowers/decisions/gate-folders.md: at lane kickoff
  and gate start, list the files each in-flight branch in the repo changes
  (``git diff --name-only merge-base..branch``) and report overlap with the new
  batch's branch; advisory only;
- what marks a branch in flight: a gate folder's ``inputs.json``
  (``gated.repo``, ``gated.branch``; ``branch`` null for the merge queue's
  ``build --at`` folder, eco_gate.py) and a gate state's ``diff_range``
  (r5-supervise's state file schema);
- git's own branches and worktrees in a scratch repository.

Run: uv run --no-project --with pytest pytest -q test/test_gate_overlap.py
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "scripts" / "gate_overlap.py"
_spec = importlib.util.spec_from_file_location("gate_overlap", SCRIPT)
assert _spec and _spec.loader
go = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(go)

MEMBER = "nthlayer-workers"


def git(repo: Path, *args: str) -> str:
    proc = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    assert proc.returncode == 0, (args, proc.stderr)
    return proc.stdout.strip()


def branch(repo: Path, name: str, *files: str) -> str:
    git(repo, "checkout", "-q", "-b", name, "main")
    for f in files:
        (repo / f).parent.mkdir(parents=True, exist_ok=True)
        (repo / f).write_text(f"{name}\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", name)
    git(repo, "checkout", "-q", "main")
    return git(repo, "rev-parse", name)


@pytest.fixture
def eco(tmp_path: Path) -> Path:
    root = tmp_path / "eco"
    repo = root / MEMBER
    repo.mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "t@example.com")
    git(repo, "config", "user.name", "t")
    git(repo, "config", "commit.gpgsign", "false")
    (repo / "README.md").write_text("x\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "base")
    return root


def folder(root: Path, batch: str, branch_name, at: str | None = None) -> Path:
    """A gate folder as eco_gate.py writes it: the gated repo's worktree
    (on its branch, or detached ``--at``) and inputs.json."""
    f = root / ".gates" / batch
    f.mkdir(parents=True)
    if branch_name:
        git(root / MEMBER, "worktree", "add", "-q", str(f / MEMBER), branch_name)
    else:
        git(root / MEMBER, "worktree", "add", "-q", "--detach", str(f / MEMBER), at)
    gated = ({"repo": MEMBER, "branch": branch_name} if branch_name
             else {"repo": MEMBER, "branch": None, "at": at})
    (f / "inputs.json").write_text(json.dumps({"gated": gated, "inputs": {}}))
    return f


def state(root: Path, bead: str, head: str) -> None:
    """A gate state as r5_state.py names it: one per gate (opensrm-d7ky.6)."""
    (root / ".claude").mkdir(exist_ok=True)
    (root / ".claude" / f"r5-active-{MEMBER}--{bead}.json").write_text(json.dumps(
        {"target_bead": bead, "diff_range": {MEMBER: {"base": "1" * 40, "head": head}}}))


def test_a_shared_file_with_a_gated_branch_is_reported(eco):
    repo = eco / MEMBER
    branch(repo, "batch-a", "src/core.py", "src/a.py")
    branch(repo, "batch-b", "src/core.py", "src/b.py")
    folder(eco, "opensrm-a", "batch-a")
    report = go.overlap(eco, MEMBER, "batch-b")
    assert report["files"] == ["src/b.py", "src/core.py"]
    [entry] = report["in_flight"]
    assert entry["branch"] == "batch-a" and entry["source"] == "gate folder opensrm-a"
    assert entry["files"] == ["src/a.py", "src/core.py"]
    assert report["overlap"] == ["src/core.py"]


def test_mains_own_changes_after_a_branch_is_cut_are_not_the_branchs(eco):
    # each branch is read from its merge-base with main, so a file main
    # changed since is in neither branch's list
    repo = eco / MEMBER
    branch(repo, "batch-a", "src/a.py")
    branch(repo, "batch-b", "src/b.py")
    (repo / "src").mkdir(exist_ok=True)
    (repo / "src" / "main_only.py").write_text("main\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "main moves")
    folder(eco, "opensrm-a", "batch-a")
    report = go.overlap(eco, MEMBER, "batch-b")
    assert report["files"] == ["src/b.py"]
    assert report["in_flight"][0]["files"] == ["src/a.py"]


def test_main_is_read_from_its_upstream_as_fetched(eco):
    # the branch was cut from origin/main, which the local main has not pulled:
    # origin/main's own commit is not the branch's
    repo = eco / MEMBER
    git(repo, "remote", "add", "origin", str(repo))
    git(repo, "checkout", "-q", "-b", "upstream-tip", "main")
    (repo / "fetched.py").write_text("x\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "landed upstream")
    tip = git(repo, "rev-parse", "HEAD")
    git(repo, "update-ref", "refs/remotes/origin/main", tip)
    git(repo, "branch", "-q", "--set-upstream-to=origin/main", "main")
    git(repo, "checkout", "-q", "-b", "batch-b", tip)
    (repo / "mine.py").write_text("y\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "batch")
    git(repo, "checkout", "-q", "main")
    report = go.overlap(eco, MEMBER, "batch-b")
    assert report["main"] == tip and report["files"] == ["mine.py"]


def test_disjoint_branches_report_no_overlap(eco):
    repo = eco / MEMBER
    branch(repo, "batch-a", "src/a.py")
    branch(repo, "batch-b", "src/b.py")
    folder(eco, "opensrm-a", "batch-a")
    report = go.overlap(eco, MEMBER, "batch-b")
    assert len(report["in_flight"]) == 1 and report["overlap"] == []


def test_the_merge_queues_detached_folder_is_not_a_batch_in_flight(eco):
    repo = eco / MEMBER
    tip = branch(repo, "batch-a", "src/core.py")
    branch(repo, "batch-b", "src/core.py")
    folder(eco, "opensrm-a-merge", None, at=tip)
    assert go.overlap(eco, MEMBER, "batch-b")["in_flight"] == []


def test_another_members_folder_is_not_in_flight_here(eco):
    repo = eco / MEMBER
    branch(repo, "batch-a", "src/core.py")
    branch(repo, "batch-b", "src/core.py")
    f = folder(eco, "opensrm-a", "batch-a")
    data = json.loads((f / "inputs.json").read_text())
    data["gated"]["repo"] = "nthlayer-core"
    (f / "inputs.json").write_text(json.dumps(data))
    assert go.overlap(eco, MEMBER, "batch-b")["in_flight"] == []


def test_a_gate_state_without_a_folder_counts_by_its_head(eco):
    repo = eco / MEMBER
    tip = branch(repo, "batch-a", "src/core.py")
    branch(repo, "batch-b", "src/core.py")
    state(eco, "opensrm-a", tip)
    [entry] = go.overlap(eco, MEMBER, "batch-b")["in_flight"]
    assert entry["source"].startswith("gate state") and entry["overlap"] == ["src/core.py"]


def test_every_gate_state_in_the_repo_counts(eco):
    # two gates in one repo, neither in a folder [opensrm-d7ky.6]
    repo = eco / MEMBER
    a = branch(repo, "batch-a", "src/core.py")
    c = branch(repo, "batch-c", "src/c.py")
    branch(repo, "batch-b", "src/core.py", "src/c.py")
    state(eco, "opensrm-a", a)
    state(eco, "opensrm-c", c)
    entries = go.overlap(eco, MEMBER, "batch-b")["in_flight"]
    assert sorted(e["overlap"][0] for e in entries) == ["src/c.py", "src/core.py"]


def test_a_state_of_a_repo_whose_name_extends_the_members_is_not_read(eco):
    # nthlayer-workers--*.json must not match nthlayer-workers-x's states
    repo = eco / MEMBER
    tip = branch(repo, "batch-a", "src/core.py")
    branch(repo, "batch-b", "src/core.py")
    # its diff_range names MEMBER too, so only the file name keeps it out
    (eco / ".claude").mkdir(exist_ok=True)
    (eco / ".claude" / f"r5-active-{MEMBER}-x--opensrm-a.json").write_text(json.dumps(
        {"target_bead": "opensrm-a", "diff_range": {MEMBER: {"base": "1" * 40, "head": tip}}}))
    assert go.overlap(eco, MEMBER, "batch-b")["in_flight"] == []


def test_a_state_and_its_folder_count_once(eco):
    repo = eco / MEMBER
    tip = branch(repo, "batch-a", "src/core.py")
    branch(repo, "batch-b", "src/core.py")
    folder(eco, "opensrm-a", "batch-a")
    state(eco, "opensrm-a", tip)
    assert len(go.overlap(eco, MEMBER, "batch-b")["in_flight"]) == 1


def test_a_state_behind_its_folders_branch_counts_once(eco):
    # fix commits land on the branch after the state's diff_range head
    repo = eco / MEMBER
    old = branch(repo, "batch-a", "src/core.py")
    git(repo, "checkout", "-q", "batch-a")
    (repo / "src" / "fix.py").write_text("fix\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "fix")
    git(repo, "checkout", "-q", "main")
    branch(repo, "batch-b", "src/core.py")
    folder(eco, "opensrm-a", "batch-a")
    state(eco, "opensrm-a", old)
    [entry] = go.overlap(eco, MEMBER, "batch-b")["in_flight"]
    assert entry["source"] == "gate folder opensrm-a"


def test_the_new_batchs_own_lagging_state_is_skipped(eco):
    repo = eco / MEMBER
    old = branch(repo, "batch-a", "src/core.py")
    git(repo, "checkout", "-q", "batch-a")
    (repo / "src" / "fix.py").write_text("fix\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "fix")
    git(repo, "checkout", "-q", "main")
    state(eco, "opensrm-a", old)
    assert go.overlap(eco, MEMBER, "batch-a")["in_flight"] == []


def test_a_folder_whose_worktree_is_gone_is_skipped_not_fatal(eco):
    # an interrupted teardown removes the worktree before inputs.json
    repo = eco / MEMBER
    branch(repo, "batch-a", "src/core.py")
    branch(repo, "batch-b", "src/core.py")
    f = folder(eco, "opensrm-a", "batch-a")
    git(repo, "worktree", "remove", "--force", str(f / MEMBER))
    report = go.overlap(eco, MEMBER, "batch-b")
    assert report["in_flight"] == [] and len(report["skipped"]) == 1
    proc = subprocess.run([sys.executable, str(SCRIPT), "--root", str(eco), "--repo", MEMBER,
                           "--branch", "batch-b"], capture_output=True, text=True)
    assert proc.returncode == 0 and "SKIPPED" in proc.stdout


def test_the_new_branch_itself_is_skipped(eco):
    repo = eco / MEMBER
    branch(repo, "batch-a", "src/core.py")
    folder(eco, "opensrm-a", "batch-a")
    assert go.overlap(eco, MEMBER, "batch-a")["in_flight"] == []


def test_the_cli_is_advisory_and_exits_0_on_overlap(eco):
    repo = eco / MEMBER
    branch(repo, "batch-a", "src/core.py")
    branch(repo, "batch-b", "src/core.py")
    folder(eco, "opensrm-a", "batch-a")
    proc = subprocess.run([sys.executable, str(SCRIPT), "--root", str(eco), "--repo", MEMBER,
                           "--branch", "batch-b", "--json"], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["overlap"] == ["src/core.py"]


def test_a_branch_that_does_not_exist_could_not_run(eco):
    proc = subprocess.run([sys.executable, str(SCRIPT), "--root", str(eco), "--repo", MEMBER,
                           "--branch", "no-such"], capture_output=True, text=True)
    assert proc.returncode == 3


def test_a_member_that_is_not_a_checkout_could_not_run(eco):
    proc = subprocess.run([sys.executable, str(SCRIPT), "--root", str(eco), "--repo",
                           "nthlayer-core", "--branch", "main"], capture_output=True, text=True)
    assert proc.returncode == 3

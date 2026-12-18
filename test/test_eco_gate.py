"""Tests for scripts/eco_gate.py, the gate folder builder [opensrm-d7ky.1].

Every test runs the script as a subprocess, as the workspace shim does, over a
throwaway ecosystem of real git repos in tmp_path. Fixture shapes come from the
members, not from the builder:

- the sibling source line is nthlayer-workers/pyproject.toml:99 (and
  nthlayer-generate/pyproject.toml:171) verbatim;
- the spec-dir line is nthlayer-workers/pyproject.toml:117 and
  nthlayer-common/pyproject.toml:67 verbatim;
- the examples path is the one nthlayer-common's
  tests/test_manifest_v2_archetypes.py reads (spec/v2/examples/services);
- the state file name is r5_state.py's `.claude/r5-active-<repo>.json`;
- the expected input set per gated repo is gate-folders.md's inputs table, and
  for the front door test_jmy18_smoke.py's import of nthlayer_override_adapter.

The root has a space and a quote in it, as a home directory may.
"""

from __future__ import annotations

import datetime
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "eco_gate.py"

SOURCE_LINE = 'nthlayer-common = { path = "../nthlayer-common", editable = true }'
SPEC_LINE = 'opensrm_spec_dir = "../opensrm"'
MEMBERS = (
    "opensrm", "nthlayer-common", "nthlayer-generate", "nthlayer-core",
    "nthlayer-workers", "nthlayer-bench", "nthlayer-override-adapter", "nthlayer",
)


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def commit(repo: Path, rel: str, text: str) -> str:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", f"add {rel}")
    return git(repo, "rev-parse", "HEAD")


def run(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), *args],
        capture_output=True, text=True,
    )


@pytest.fixture
def eco(tmp_path: Path) -> Path:
    root = tmp_path / "e co's"
    for name in MEMBERS:
        repo = root / name
        repo.mkdir(parents=True)
        git(repo, "init", "-q", "-b", "main")
        git(repo, "config", "user.email", "t@example.invalid")
        git(repo, "config", "user.name", "t")
        commit(repo, "README.md", f"{name}\n")
    commit(root / "opensrm", "spec/v2/examples/services/api.yaml", "kind: x\n")
    for name in ("nthlayer-workers", "nthlayer-common"):
        lines = [SPEC_LINE] if name == "nthlayer-common" else [SOURCE_LINE, SPEC_LINE]
        commit(root / name, "pyproject.toml", "\n".join(lines) + "\n")
    git(root / "nthlayer-workers", "branch", "feat-x")
    return root


def failed_checks(proc: subprocess.CompletedProcess) -> set:
    """The ids of the checks a ``--json`` build, verify or repin reports failed."""
    report = json.loads(proc.stdout)
    return {c["id"] for c in report["checks"] if not c["ok"]}


def refused(proc: subprocess.CompletedProcess) -> bool:
    """A refusal the tool made (exit 3, its own message), not a crash."""
    return (proc.returncode == 3 and proc.stderr.startswith("eco-gate:")
            and "Traceback" not in proc.stderr)


def worktrees(repo: Path) -> list:
    return [line for line in git(repo, "worktree", "list", "--porcelain").splitlines()
            if line.startswith("worktree ")]


def inputs(root: Path, batch: str) -> dict:
    return json.loads((root / ".gates" / batch / "inputs.json").read_text())


def test_build_pins_each_input_detached_at_main(eco: Path) -> None:
    proc = run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x")
    assert proc.returncode == 0, proc.stderr
    folder = eco / ".gates" / "b1"
    data = inputs(eco, "b1")
    assert set(data["inputs"]) == {"nthlayer-common", "opensrm", "nthlayer"}
    for member, sha in data["inputs"].items():
        assert sha == git(eco / member, "rev-parse", "main")
        assert git(folder / member, "rev-parse", "HEAD") == sha
    assert git(folder / "nthlayer-workers", "symbolic-ref", "--short", "HEAD") == "feat-x"
    assert data["env"] == {
        "NTHLAYER_ECOSYSTEM_ROOT": str(folder),
        "OPENSRM_SPEC_DIR": str(folder / "opensrm"),
        "NTHLAYER_FRONT_DOOR": str(folder / "nthlayer"),
    }


def test_a_pull_in_the_main_checkout_does_not_move_the_folder(eco: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    pinned = inputs(eco, "b1")["inputs"]["nthlayer-common"]
    moved = commit(eco / "nthlayer-common", "later.txt", "moved\n")
    folder_common = eco / ".gates" / "b1" / "nthlayer-common"
    assert git(folder_common, "rev-parse", "HEAD") == pinned != moved
    assert run(eco, "verify", "b1").returncode == 0


def test_default_pin_is_the_upstream_not_unpushed_local_work(eco: Path, tmp_path: Path) -> None:
    common = eco / "nthlayer-common"
    remote = tmp_path / "common.git"
    git(tmp_path, "clone", "-q", "--bare", str(common), str(remote))
    git(common, "remote", "add", "origin", str(remote))
    git(common, "fetch", "-q", "origin")
    git(common, "branch", "-q", "--set-upstream-to", "origin/main", "main")
    upstream = git(common, "rev-parse", "origin/main")
    local = commit(common, "unpushed.txt", "local only\n")
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    assert inputs(eco, "b1")["inputs"]["nthlayer-common"] == upstream != local


def test_pin_overrides_the_default(eco: Path) -> None:
    old = git(eco / "opensrm", "rev-parse", "HEAD~1")
    proc = run(eco, "build", "b1", "--repo", "nthlayer-common", "--branch", "main",
               "--pin", f"opensrm={old}")
    # main is checked out in the main checkout, so git refuses a second
    # worktree on it: the lane works on its own branch.
    assert refused(proc)
    assert not (eco / ".gates" / "b1").exists()
    proc = run(eco, "--json", "build", "b1", "--repo", "nthlayer-common", "--branch", "feat-y",
               "--create-from", "main", "--pin", f"opensrm={old}")
    # the old opensrm commit predates the examples, so verify fails on it
    assert proc.returncode == 1
    assert failed_checks(proc) == {"spec-examples"}
    assert inputs(eco, "b1")["inputs"]["opensrm"] == old


def test_verify_passes_every_check_on_a_fresh_build(eco: Path) -> None:
    proc = run(eco, "--json", "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x")
    assert proc.returncode == 0, proc.stderr
    ids = {c["id"] for c in json.loads(proc.stdout)["checks"]}
    assert ids == {
        "gated-branch", "input:nthlayer-common", "input:opensrm", "input:nthlayer",
        "source:nthlayer-common", "spec-dir", "spec-examples",
        "env:NTHLAYER_ECOSYSTEM_ROOT", "env:OPENSRM_SPEC_DIR", "env:NTHLAYER_FRONT_DOOR"}
    assert failed_checks(proc) == set()
    assert json.loads(proc.stdout)["ok"] is True


def test_verify_fails_a_sibling_source_the_folder_does_not_pin(eco: Path) -> None:
    commit(eco / "nthlayer-workers", "pyproject.toml",
           SOURCE_LINE + "\n" + 'nthlayer-bench = { path = "../nthlayer-bench" }\n' + SPEC_LINE + "\n")
    git(eco / "nthlayer-workers", "branch", "-f", "feat-x")
    proc = run(eco, "--json", "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x")
    assert proc.returncode == 1
    assert failed_checks(proc) == {"source:nthlayer-bench"}
    with_bench = run(eco, "teardown", "b1")
    assert with_bench.returncode == 0, with_bench.stderr
    proc = run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x",
               "--with", "nthlayer-bench")
    assert proc.returncode == 0, proc.stderr


def test_verify_catches_an_input_moved_off_its_pin(eco: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    folder_common = eco / ".gates" / "b1" / "nthlayer-common"
    git(folder_common, "checkout", "-q", "--detach", "HEAD~1")
    proc = run(eco, "--json", "verify", "b1")
    assert proc.returncode == 1
    assert failed_checks(proc) == {"input:nthlayer-common"}


def test_repin_moves_one_input_and_keeps_history(eco: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    before = inputs(eco, "b1")["inputs"]["nthlayer-common"]
    release = commit(eco / "nthlayer-common", "release.txt", "5.22.0\n")
    proc = run(eco, "repin", "b1", "nthlayer-common", release)
    assert proc.returncode == 0, proc.stderr
    data = inputs(eco, "b1")
    assert data["inputs"]["nthlayer-common"] == release
    assert [(h["member"], h["from"], h["to"]) for h in data["history"]] == [
        ("nthlayer-common", before, release)]
    assert git(eco / ".gates" / "b1" / "nthlayer-common", "rev-parse", "HEAD") == release


def test_repin_refuses_the_gated_repo(eco: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    before = inputs(eco, "b1")
    proc = run(eco, "repin", "b1", "nthlayer-workers", "HEAD")
    assert refused(proc)
    assert inputs(eco, "b1") == before


def test_env_prints_export_lines(eco: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    lines = run(eco, "env", "b1").stdout.splitlines()
    assert len(lines) == 3
    assert all(line.startswith("export ") for line in lines)


def test_teardown_refuses_while_a_state_file_names_the_folder(eco: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    folder = eco / ".gates" / "b1"
    state = eco / ".claude" / "r5-active-nthlayer-workers.json"
    state.parent.mkdir()
    state.write_text(json.dumps({"diff_range": {"nthlayer-workers": {"worktree": str(folder / "nthlayer-workers")}}}))
    proc = run(eco, "teardown", "b1")
    assert refused(proc)
    assert (folder / "inputs.json").is_file()
    state.unlink()
    assert run(eco, "teardown", "b1").returncode == 0
    assert not folder.exists()
    assert "b1" not in git(eco / "nthlayer-common", "worktree", "list")


def test_teardown_refuses_a_dirty_input_before_removing_anything(eco: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    folder = eco / ".gates" / "b1"
    # opensrm is removed last, so only a check made first can save the others
    (folder / "opensrm" / "README.md").write_text("edited\n")
    assert refused(run(eco, "teardown", "b1"))
    for member in ("nthlayer-workers", "nthlayer", "nthlayer-common", "opensrm"):
        assert (folder / member).is_dir()
        assert len(worktrees(eco / member)) == 2


def test_repin_refuses_a_dirty_input(eco: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    before = inputs(eco, "b1")
    worktree = eco / ".gates" / "b1" / "nthlayer-common"
    (worktree / "README.md").write_text("edited\n")
    release = commit(eco / "nthlayer-common", "release.txt", "5.22.0\n")
    assert refused(run(eco, "repin", "b1", "nthlayer-common", release))
    assert inputs(eco, "b1") == before
    assert git(worktree, "rev-parse", "HEAD") == before["inputs"]["nthlayer-common"]


def test_build_rolls_back_worktrees_when_a_later_one_fails(eco: Path) -> None:
    # git cannot record a worktree of opensrm, the last input added, so the
    # gated worktree and the two inputs before it already exist when it fails
    (eco / "opensrm" / ".git" / "worktrees").write_text("not a directory\n")
    proc = run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x")
    assert refused(proc)
    assert not (eco / ".gates" / "b1").exists()
    for member in ("nthlayer-workers", "nthlayer-common", "nthlayer"):
        assert len(worktrees(eco / member)) == 1


def test_build_refuses_an_unknown_pin_before_making_anything(eco: Path) -> None:
    proc = run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x",
               "--pin", "opensrm=0000000000000000000000000000000000000000")
    assert refused(proc)
    assert not (eco / ".gates" / "b1").exists()
    for member in ("nthlayer-workers", "opensrm"):
        assert ".gates" not in git(eco / member, "worktree", "list")


def test_build_refuses_an_existing_folder_and_a_missing_branch(eco: Path) -> None:
    assert refused(run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "nope"))
    assert not (eco / ".gates" / "b1").exists()
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    first = inputs(eco, "b1")
    proc = run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x")
    assert refused(proc)
    assert inputs(eco, "b1") == first


def test_verify_refuses_an_inputs_file_it_did_not_write(eco: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    path = eco / ".gates" / "b1" / "inputs.json"
    path.write_text(json.dumps({"inputs": {}}))
    proc = run(eco, "verify", "b1")
    assert refused(proc)
    assert proc.stdout == ""  # refused before any check ran


@pytest.mark.parametrize("damage", ["not json", "branch", "inputs", "history"])
def test_every_command_refuses_an_inputs_file_of_the_wrong_shape(eco: Path, damage: str) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    path = eco / ".gates" / "b1" / "inputs.json"
    data = json.loads(path.read_text())
    if damage == "not json":
        path.write_text("{")
    else:
        if damage == "branch":
            del data["gated"]["branch"]
        elif damage == "inputs":
            data["inputs"] = ["opensrm"]
        else:
            data["history"] = {}
        path.write_text(json.dumps(data))
    for command in (["verify", "b1"], ["env", "b1"], ["repin", "b1", "opensrm", "HEAD"]):
        assert refused(run(eco, *command)), command


def test_text_verify_puts_a_failed_check_on_stderr(eco: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    git(eco / ".gates" / "b1" / "nthlayer-workers", "checkout", "-q", "-b", "other")
    proc = run(eco, "verify", "b1")
    assert proc.returncode == 1
    err = proc.stderr.splitlines()
    assert any(line.startswith("  FAIL") for line in err)
    assert err[-1].startswith("eco-gate:")  # the summary, after the checks
    assert "FAIL" not in proc.stdout
    assert all(line.startswith("  ok") for line in proc.stdout.splitlines())


def test_teardown_prunes_an_input_already_deleted(eco: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    shutil.rmtree(eco / ".gates" / "b1" / "opensrm")
    assert run(eco, "teardown", "b1").returncode == 0
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0


def test_teardown_ignores_a_state_naming_a_sibling_batch(eco: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    state = eco / ".claude" / "r5-active-nthlayer-workers.json"
    state.parent.mkdir()
    state.write_text(json.dumps({"worktree": str(eco / ".gates" / "b12" / "nthlayer-workers")}))
    assert run(eco, "teardown", "b1").returncode == 0


def test_teardown_with_a_stray_entry_refuses_and_changes_nothing(eco: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    folder = eco / ".gates" / "b1"
    (folder / ".pytest_cache").mkdir()
    assert refused(run(eco, "teardown", "b1"))
    assert (folder / "inputs.json").is_file()
    assert (folder / "opensrm").is_dir()
    (folder / ".pytest_cache").rmdir()
    assert run(eco, "teardown", "b1").returncode == 0
    assert not folder.exists()


def test_teardown_recovers_a_build_that_never_wrote_inputs(eco: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    (eco / ".gates" / "b1" / "inputs.json").unlink()  # as if killed before write_inputs
    assert run(eco, "teardown", "b1").returncode == 0
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0


def test_teardown_sees_a_state_naming_the_folder_through_a_symlink(eco: Path, tmp_path: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    link = tmp_path / "link"
    link.symlink_to(eco)
    state = eco / ".claude" / "r5-active-nthlayer-workers.json"
    state.parent.mkdir()
    state.write_text(json.dumps({"worktree": str(link / ".gates" / "b1" / "nthlayer-workers")}))
    assert refused(run(eco, "teardown", "b1"))
    assert (eco / ".gates" / "b1" / "inputs.json").is_file()


def test_teardown_sees_a_state_naming_the_folder_itself_through_a_symlink(
        eco: Path, tmp_path: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    link = tmp_path / "link"
    link.symlink_to(eco)
    state = eco / ".claude" / "r5-active-nthlayer-workers.json"
    state.parent.mkdir()
    state.write_text(json.dumps({"gate_folder": str(link / ".gates" / "b1")}))
    assert refused(run(eco, "teardown", "b1"))
    assert (eco / ".gates" / "b1" / "inputs.json").is_file()


def test_text_verify_of_a_clean_folder_writes_only_ok_lines_to_stdout(eco: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    proc = run(eco, "verify", "b1")
    assert proc.returncode == 0
    assert proc.stderr == ""
    assert proc.stdout and all(line.startswith("  ok") for line in proc.stdout.splitlines())


def test_a_root_given_through_a_symlink_is_resolved(eco: Path, tmp_path: Path) -> None:
    # the shim builds --root from a logical pwd, which keeps a symlinked spelling
    link = tmp_path / "link"
    link.symlink_to(eco)
    assert run(link, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    real = eco.resolve() / ".gates" / "b1"
    data = inputs(eco, "b1")
    assert data["folder"] == str(real)
    assert data["env"]["NTHLAYER_ECOSYSTEM_ROOT"] == str(real)
    state = eco / ".claude" / "r5-active-nthlayer-workers.json"
    state.parent.mkdir()
    state.write_text(json.dumps({"worktree": str(real / "nthlayer-workers")}))
    assert refused(run(link, "teardown", "b1"))


def test_an_annotated_tag_pin_records_its_commit(eco: Path) -> None:
    opensrm = eco / "opensrm"
    git(opensrm, "tag", "-a", "v2.0.0", "-m", "release")
    proc = run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x",
               "--pin", "opensrm=v2.0.0")
    assert proc.returncode == 0, proc.stderr
    pinned = inputs(eco, "b1")["inputs"]["opensrm"]
    assert pinned == git(opensrm, "rev-parse", "v2.0.0^{commit}") != git(opensrm, "rev-parse", "v2.0.0")


def test_teardown_sees_a_state_naming_the_folder_inside_a_command(eco: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    folder = eco / ".gates" / "b1"
    state = eco / ".claude" / "r5-active-nthlayer-workers.json"
    state.parent.mkdir()
    state.write_text(json.dumps({"argv": f"cd {folder}/nthlayer-workers && uv run pytest"}))
    assert refused(run(eco, "teardown", "b1"))
    assert (folder / "inputs.json").is_file()


def test_teardown_removes_a_tmp_file_a_crashed_write_left(eco: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    folder = eco / ".gates" / "b1"
    (folder / ".inputs.json.4242.tmp").write_text("{}")
    assert run(eco, "teardown", "b1").returncode == 0
    assert not folder.exists()


def test_pin_sources_record_where_each_sha_came_from(eco: Path) -> None:
    old = git(eco / "opensrm", "rev-parse", "HEAD")
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x",
               "--pin", f"opensrm={old}").returncode == 0
    assert inputs(eco, "b1")["pin_sources"] == {
        "opensrm": "pin", "nthlayer-common": "local-main", "nthlayer": "local-main"}


def test_env_lines_round_trip_through_the_shell(eco: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    script = run(eco, "env", "b1").stdout + 'printf "%s" "$OPENSRM_SPEC_DIR"'
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True).stdout
    assert out == inputs(eco, "b1")["env"]["OPENSRM_SPEC_DIR"]


@pytest.mark.parametrize("batch", ["", "../x", ".hidden", "A", "a/b"])
def test_build_refuses_a_bad_batch_name(eco: Path, batch: str) -> None:
    proc = run(eco, "build", batch, "--repo", "nthlayer-workers", "--branch", "feat-x")
    assert refused(proc)
    assert not (eco / ".gates").exists()


# gate-folders.md's inputs table: who reads ../nthlayer-common, the spec, and
# the front door's shims (an input of every gate)
EXPECTED_INPUTS = {
    "opensrm": {"nthlayer-common", "nthlayer"},  # round 0 runs common's suite
    "nthlayer-common": {"opensrm", "nthlayer"},
    "nthlayer-generate": {"nthlayer-common", "opensrm", "nthlayer"},
    "nthlayer-core": {"nthlayer-common", "opensrm", "nthlayer"},
    "nthlayer-workers": {"nthlayer-common", "opensrm", "nthlayer"},
    "nthlayer-bench": {"nthlayer-common", "opensrm", "nthlayer"},
    "nthlayer-override-adapter": {"nthlayer-common", "opensrm", "nthlayer"},
    "nthlayer": {"nthlayer-core", "nthlayer-workers", "nthlayer-bench", "nthlayer-generate",
                 "nthlayer-common", "opensrm", "nthlayer-override-adapter"},
}


assert sorted(EXPECTED_INPUTS), "no gated repos: the parametrize below would collect nothing"


@pytest.mark.parametrize("gated", sorted(EXPECTED_INPUTS))
def test_each_gate_pins_the_members_it_reads(eco: Path, gated: str) -> None:
    git(eco / gated, "branch", "feat-z")
    proc = run(eco, "build", "b1", "--repo", gated, "--branch", "feat-z")
    assert proc.returncode == 0, proc.stderr  # opensrm, as in reality, has no pyproject.toml
    assert set(inputs(eco, "b1")["inputs"]) == EXPECTED_INPUTS[gated]


def test_every_member_has_an_expected_input_set() -> None:
    assert set(EXPECTED_INPUTS) == set(MEMBERS)


def test_build_refuses_a_pin_for_a_member_the_gate_does_not_read(eco: Path) -> None:
    proc = run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x",
               "--pin", "nthlayer-bench=main")
    assert refused(proc)
    assert not (eco / ".gates").exists()


def test_verify_fails_the_gated_repo_off_its_branch(eco: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    git(eco / ".gates" / "b1" / "nthlayer-workers", "checkout", "-q", "-b", "other")
    proc = run(eco, "--json", "verify", "b1")
    assert proc.returncode == 1
    assert failed_checks(proc) == {"gated-branch"}
    assert json.loads(proc.stdout)["ok"] is False


def test_verify_fails_an_input_on_a_branch_at_its_pin(eco: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    git(eco / ".gates" / "b1" / "nthlayer-common", "checkout", "-q", "-b", "tmp")
    proc = run(eco, "--json", "verify", "b1")
    assert proc.returncode == 1
    assert failed_checks(proc) == {"input:nthlayer-common"}


def test_verify_fails_an_input_missing_from_the_folder(eco: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    shutil.rmtree(eco / ".gates" / "b1" / "nthlayer")
    proc = run(eco, "--json", "verify", "b1")
    assert proc.returncode == 1
    assert failed_checks(proc) == {"input:nthlayer", "env:NTHLAYER_FRONT_DOOR"}


def test_verify_fails_a_spec_dir_outside_the_folder(eco: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    (eco / ".gates" / "b1" / "nthlayer-workers" / "pyproject.toml").write_text(
        SOURCE_LINE + "\n" + 'opensrm_spec_dir = "../../../opensrm"\n')
    proc = run(eco, "--json", "verify", "b1")
    assert proc.returncode == 1
    assert failed_checks(proc) == {"spec-dir"}


def test_verify_fails_an_env_root_outside_the_folder(eco: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    path = eco / ".gates" / "b1" / "inputs.json"
    data = json.loads(path.read_text())
    data["env"]["NTHLAYER_ECOSYSTEM_ROOT"] = str(eco)
    path.write_text(json.dumps(data))
    proc = run(eco, "--json", "verify", "b1")
    assert proc.returncode == 1
    assert failed_checks(proc) == {"env:NTHLAYER_ECOSYSTEM_ROOT"}


def test_verify_passes_a_yml_example_and_ignores_a_commented_source(eco: Path) -> None:
    opensrm = eco / "opensrm"
    git(opensrm, "mv", "spec/v2/examples/services/api.yaml", "spec/v2/examples/services/api.yml")
    git(opensrm, "commit", "-q", "-m", "yml")
    commit(eco / "nthlayer-workers", "pyproject.toml",
           SOURCE_LINE + "\n" + '# nthlayer-bench = { path = "../nthlayer-bench" }\n' + SPEC_LINE + "\n")
    git(eco / "nthlayer-workers", "branch", "-f", "feat-x")
    proc = run(eco, "--json", "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x")
    assert proc.returncode == 0, proc.stdout
    assert "source:nthlayer-bench" not in {c["id"] for c in json.loads(proc.stdout)["checks"]}


def test_build_refuses_a_repo_that_is_not_a_member(eco: Path) -> None:
    assert refused(run(eco, "build", "b1", "--repo", "nthlayer-observe", "--branch", "feat-x"))
    assert not (eco / ".gates").exists()


@pytest.mark.parametrize("command", [["verify", "b9"], ["env", "b9"], ["teardown", "b9"],
                                     ["repin", "b9", "opensrm", "HEAD"]])
def test_commands_on_a_batch_never_built_refuse(eco: Path, command: list) -> None:
    assert refused(run(eco, *command))


def test_with_the_gated_repo_does_not_pin_it_as_an_input(eco: Path) -> None:
    proc = run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x",
               "--with", "nthlayer-workers")
    assert proc.returncode == 0, proc.stderr
    assert set(inputs(eco, "b1")["inputs"]) == {"nthlayer-common", "opensrm", "nthlayer"}


def test_timestamps_are_utc_seconds(eco: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    release = commit(eco / "nthlayer-common", "release.txt", "5.22.0\n")
    assert run(eco, "repin", "b1", "nthlayer-common", release).returncode == 0
    data = inputs(eco, "b1")
    for stamp in (data["created"], data["history"][0]["at"]):
        datetime.datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ")  # raises on any other shape


def test_teardown_refuses_a_state_path_it_cannot_resolve(eco: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    state = eco / ".claude" / "r5-active-nthlayer-workers.json"
    state.parent.mkdir()
    state.write_text(json.dumps({"worktree": "/x\u0000y"}))
    assert refused(run(eco, "teardown", "b1"))
    assert (eco / ".gates" / "b1" / "inputs.json").is_file()

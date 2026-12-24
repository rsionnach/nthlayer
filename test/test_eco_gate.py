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
- the state file name is r5_state.py's `.claude/r5-active-<repo>--<bead>.json`;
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
    """The `worktree <path>` lines of `git worktree list --porcelain`.

    Never search the plain listing for a name: it also holds short shas, and
    a sha can contain the name (opensrm-w147)."""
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
        "source:nthlayer-common", "spec-dir:../opensrm", "spec-examples",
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
    state = eco / ".claude" / "r5-active-nthlayer-workers--opensrm-x.json"
    state.parent.mkdir()
    state.write_text(json.dumps({"diff_range": {"nthlayer-workers": {"worktree": str(folder / "nthlayer-workers")}}}))
    proc = run(eco, "teardown", "b1")
    assert refused(proc)
    assert (folder / "inputs.json").is_file()
    state.unlink()
    assert run(eco, "teardown", "b1").returncode == 0
    assert not folder.exists()
    assert not any("/.gates/b1/" in path for path in worktrees(eco / "nthlayer-common"))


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
        assert not any(".gates" in path for path in worktrees(eco / member))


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


@pytest.mark.parametrize("damage", ["not json", "array", "branch", "inputs", "history"])
def test_every_command_refuses_an_inputs_file_of_the_wrong_shape(eco: Path, damage: str) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    path = eco / ".gates" / "b1" / "inputs.json"
    data = json.loads(path.read_text())
    if damage == "not json":
        path.write_text("{")
    elif damage == "array":  # valid JSON, but not the object build writes
        path.write_text("[]")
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
    state = eco / ".claude" / "r5-active-nthlayer-workers--opensrm-x.json"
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
    state = eco / ".claude" / "r5-active-nthlayer-workers--opensrm-x.json"
    state.parent.mkdir()
    state.write_text(json.dumps({"worktree": str(link / ".gates" / "b1" / "nthlayer-workers")}))
    assert refused(run(eco, "teardown", "b1"))
    assert (eco / ".gates" / "b1" / "inputs.json").is_file()


def test_teardown_sees_a_state_naming_the_folder_itself_through_a_symlink(
        eco: Path, tmp_path: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    link = tmp_path / "link"
    link.symlink_to(eco)
    state = eco / ".claude" / "r5-active-nthlayer-workers--opensrm-x.json"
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
    state = eco / ".claude" / "r5-active-nthlayer-workers--opensrm-x.json"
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
    state = eco / ".claude" / "r5-active-nthlayer-workers--opensrm-x.json"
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
    assert failed_checks(proc) == {"spec-dir:../../../opensrm"}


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
                                     ["repin", "b9", "opensrm", "HEAD"], ["scratch", "b9"],
                                     ["scratch-remove", "b9"],
                                     ["postcheck", "b9", "--head", "HEAD"]])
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
    state = eco / ".claude" / "r5-active-nthlayer-workers--opensrm-x.json"
    state.parent.mkdir()
    state.write_text(json.dumps({"worktree": "/x\u0000y"}))
    assert refused(run(eco, "teardown", "b1"))
    assert (eco / ".gates" / "b1" / "inputs.json").is_file()


# --- closing survivors of the exhaustive mutant run (opensrm-d7ky.1 provenance) ---
# State shapes below follow the r5-supervise state schema (.claude/skills/
# r5-supervise/SKILL.md, "State file schema"): ints, bools, null, and an
# audit_trail list of dicts.


def gate_state(eco: Path) -> Path:
    state = eco / ".claude" / "r5-active-nthlayer-workers--opensrm-x.json"
    state.parent.mkdir(exist_ok=True)
    return state


def test_teardown_sees_the_folder_in_a_state_that_is_not_valid_json(eco: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    folder = eco / ".gates" / "b1"
    # a write cut short: the folder's exact spelling, quoted, and no closing brace
    gate_state(eco).write_text('{"gate_folder": "' + str(folder) + '"')
    assert refused(run(eco, "teardown", "b1"))
    assert (folder / "inputs.json").is_file()


def test_teardown_sees_a_symlinked_spelling_inside_the_audit_trail(eco: Path, tmp_path: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    link = tmp_path / "link"
    link.symlink_to(eco)
    gate_state(eco).write_text(json.dumps({
        "version": 2, "target_bead": "opensrm-x",
        "audit_trail": [{"event": "pass_started", "cwd": str(link / ".gates" / "b1")}],
    }))
    assert refused(run(eco, "teardown", "b1"))
    assert (eco / ".gates" / "b1" / "inputs.json").is_file()


def test_teardown_reads_a_full_state_that_names_another_folder(eco: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    gate_state(eco).write_text(json.dumps({
        "supervisor": "r5-supervise", "version": 2, "target_bead": "opensrm-x",
        "current_pass": None, "dry_run": False, "completed_passes": [],
        "audit_trail": [{"event": "round0_completed", "steps": [{"exit": 0, "duration_s": 1.5}]}],
        "diff_range": {"nthlayer-workers": {"base": "a" * 40, "head": "b" * 40,
                                            "worktree": str(eco / ".gates" / "b2")}},
    }))
    proc = run(eco, "teardown", "b1")
    assert proc.returncode == 0, proc.stderr
    assert not (eco / ".gates" / "b1").exists()


def test_verify_fails_a_gated_repo_with_a_detached_head(eco: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    git(eco / ".gates" / "b1" / "nthlayer-workers", "checkout", "-q", "--detach")
    proc = run(eco, "--json", "verify", "b1")
    assert proc.returncode == 1, proc.stderr
    assert failed_checks(proc) == {"gated-branch"}


def test_verify_fails_an_input_that_is_no_longer_a_checkout(eco: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    path = eco / ".gates" / "b1" / "nthlayer-common"
    shutil.rmtree(path)
    path.mkdir()
    proc = run(eco, "--json", "verify", "b1")
    assert proc.returncode == 1, proc.stderr
    assert failed_checks(proc) == {"input:nthlayer-common"}


def test_verify_fails_a_source_whose_pinned_input_is_missing(eco: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    shutil.rmtree(eco / ".gates" / "b1" / "nthlayer-common")
    proc = run(eco, "--json", "verify", "b1")
    assert proc.returncode == 1
    assert failed_checks(proc) == {"input:nthlayer-common", "source:nthlayer-common"}


def test_verify_fails_an_unpinned_source_even_with_a_directory_of_its_name(eco: Path) -> None:
    commit(eco / "nthlayer-workers", "pyproject.toml",
           SOURCE_LINE + "\n" + 'nthlayer-bench = { path = "../nthlayer-bench" }\n' + SPEC_LINE + "\n")
    git(eco / "nthlayer-workers", "branch", "-f", "feat-x")
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 1
    (eco / ".gates" / "b1" / "nthlayer-bench").mkdir()
    proc = run(eco, "--json", "verify", "b1")
    assert proc.returncode == 1
    assert failed_checks(proc) == {"source:nthlayer-bench"}


def test_with_a_member_already_an_input_pins_it_once(eco: Path) -> None:
    proc = run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x",
               "--with", "nthlayer-common")
    assert proc.returncode == 0, proc.stderr
    assert set(inputs(eco, "b1")["inputs"]) == {"nthlayer-common", "opensrm", "nthlayer"}


def test_repin_waits_for_a_repin_already_holding_the_folder(eco: Path) -> None:
    import fcntl
    import os
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    release = commit(eco / "nthlayer-common", "release.txt", "5.22.0\n")
    fd = os.open(eco / ".gates" / "b1", os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        proc = subprocess.Popen(
            [sys.executable, str(SCRIPT), "--root", str(eco), "repin", "b1", "nthlayer-common", release],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        with pytest.raises(subprocess.TimeoutExpired):
            proc.wait(timeout=2)
        assert inputs(eco, "b1")["history"] == []
    finally:
        os.close(fd)
    proc.communicate(timeout=60)
    assert proc.returncode == 0
    assert inputs(eco, "b1")["inputs"]["nthlayer-common"] == release


def test_repin_exits_with_the_verify_result(eco: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    git(eco / ".gates" / "b1" / "nthlayer-workers", "checkout", "-q", "-b", "other")
    release = commit(eco / "nthlayer-common", "release.txt", "5.22.0\n")
    proc = run(eco, "--json", "repin", "b1", "nthlayer-common", release)
    assert proc.returncode == 1
    assert failed_checks(proc) == {"gated-branch"}
    assert inputs(eco, "b1")["inputs"]["nthlayer-common"] == release


@pytest.mark.parametrize("name", [".inputs.json.bak", "notes.tmp"])
def test_teardown_refuses_a_file_that_is_not_its_own_tmp_file(eco: Path, name: str) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    backup = eco / ".gates" / "b1" / name
    backup.write_text("{}")
    assert refused(run(eco, "teardown", "b1"))
    assert backup.is_file()


@pytest.mark.parametrize("missing", ["--repo", "--branch"])
def test_build_without_a_required_option_is_a_usage_error(eco: Path, missing: str) -> None:
    args = {"--repo": "nthlayer-workers", "--branch": "feat-x"}
    del args[missing]
    proc = run(eco, "build", "b1", *[x for kv in args.items() for x in kv])
    assert proc.returncode == 2
    assert not (eco / ".gates").exists()


def test_teardown_is_not_blocked_by_an_unreadable_state_naming_another_folder(eco: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    gate_state(eco).write_text('{"gate_folder": "' + str(eco / ".gates" / "b2") + '"')
    proc = run(eco, "teardown", "b1")
    assert proc.returncode == 0, proc.stderr
    assert not (eco / ".gates" / "b1").exists()


def test_verify_fails_an_opensrm_whose_examples_hold_no_yaml(eco: Path) -> None:
    opensrm = eco / "opensrm"
    git(opensrm, "rm", "-q", "spec/v2/examples/services/api.yaml")
    commit(opensrm, "spec/v2/examples/services/README.md", "examples move here\n")
    proc = run(eco, "--json", "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x")
    assert proc.returncode == 1
    assert failed_checks(proc) == {"spec-examples"}


@pytest.mark.parametrize("argv", [["build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x"],
                                  ["--root", "."]])
def test_a_missing_root_or_command_is_a_usage_error(eco: Path, argv: list) -> None:
    proc = subprocess.run([sys.executable, str(SCRIPT), *argv], capture_output=True, text=True,
                          cwd=eco)
    assert proc.returncode == 2
    assert "Traceback" not in proc.stderr
    assert not (eco / ".gates").exists()


# --- the provenance scratch copy (opensrm-d7ky.4) ---------------------------
#
# The failure states are git's own: a detached HEAD left by a reviewer's
# checkout (opensrm-boar, 2026-12-18), a commit that moved the head, a
# modified file, and a copy left behind.


def built(eco: Path) -> Path:
    proc = run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x")
    assert proc.returncode == 0, proc.stderr
    return eco / ".gates" / "b1"


def postcheck_failures(eco: Path, head: str) -> set:
    proc = run(eco, "--json", "postcheck", "b1", "--head", head)
    assert proc.returncode in (0, 1), proc.stderr
    failed = failed_checks(proc)
    assert (proc.returncode == 0) == (not failed)
    return failed


def test_scratch_is_a_detached_copy_of_the_gated_head_beside_the_inputs(eco: Path) -> None:
    folder = built(eco)
    head = git(folder / "nthlayer-workers", "rev-parse", "HEAD")
    proc = run(eco, "scratch", "b1")
    assert proc.returncode == 0, proc.stderr
    path = Path(proc.stdout.strip())
    assert path == folder / "nthlayer-workers.scratch"
    assert git(path, "rev-parse", "HEAD") == head
    assert subprocess.run(["git", "-C", str(path), "symbolic-ref", "-q", "HEAD"],
                          capture_output=True).returncode != 0  # detached
    # its ../nthlayer-common is the folder's pinned input, as the gate worktree's is
    assert (path / ".." / "nthlayer-common").resolve() == (folder / "nthlayer-common").resolve()
    assert inputs(eco, "b1")["scratch"]["head"] == head
    assert run(eco, "verify", "b1").returncode == 0


def test_a_mutation_in_the_scratch_copy_leaves_the_gate_worktree_alone(eco: Path) -> None:
    folder = built(eco)
    head = git(folder / "nthlayer-workers", "rev-parse", "HEAD")
    path = Path(run(eco, "scratch", "b1").stdout.strip())
    (path / "pyproject.toml").write_text("mutated\n")
    (path / "new.py").write_text("x = 1\n")
    assert git(folder / "nthlayer-workers", "status", "--porcelain") == ""
    assert postcheck_failures(eco, head) == {"scratch-gone"}
    assert run(eco, "scratch-remove", "b1").returncode == 0  # dirty, removed anyway
    assert not path.exists()
    assert "scratch" not in inputs(eco, "b1")
    assert not any(str(path) in w for w in worktrees(eco / "nthlayer-workers"))
    assert postcheck_failures(eco, head) == set()


def test_scratch_refuses_a_second_copy_and_a_dirty_gate_worktree(eco: Path) -> None:
    folder = built(eco)
    assert run(eco, "scratch", "b1").returncode == 0
    assert refused(run(eco, "scratch", "b1"))
    assert run(eco, "scratch-remove", "b1").returncode == 0
    (folder / "nthlayer-workers" / "README.md").write_text("uncommitted\n")
    proc = run(eco, "scratch", "b1")
    assert refused(proc) and "uncommitted" in proc.stderr
    assert not (folder / "nthlayer-workers.scratch").exists()
    assert "scratch" not in inputs(eco, "b1")


def drop_scratch_record(folder: Path) -> None:
    data = json.loads((folder / "inputs.json").read_text())
    data.pop("scratch")
    (folder / "inputs.json").write_text(json.dumps(data))


def test_scratch_refuses_a_directory_already_at_its_path(eco: Path) -> None:
    # git worktree add takes over an existing empty directory, so the record
    # alone cannot stand for "a copy is there"
    folder = built(eco)
    (folder / "nthlayer-workers.scratch").mkdir()
    assert refused(run(eco, "scratch", "b1"))
    assert "scratch" not in inputs(eco, "b1")
    assert not any("nthlayer-workers.scratch" in w for w in worktrees(eco / "nthlayer-workers"))


def test_scratch_refuses_while_a_copy_is_recorded_even_if_its_directory_is_gone(eco: Path) -> None:
    folder = built(eco)
    path = Path(run(eco, "scratch", "b1").stdout.strip())
    assert run(eco, "scratch-remove", "b1").returncode == 0
    data = json.loads((folder / "inputs.json").read_text())
    data["scratch"] = {"path": str(path), "head": "0" * 40, "created": "2026-12-22T00:00:00Z"}
    (folder / "inputs.json").write_text(json.dumps(data))
    assert not path.exists()
    assert refused(run(eco, "scratch", "b1"))
    assert not path.exists()


def test_postcheck_fails_a_scratch_copy_left_on_disk_without_its_record(eco: Path) -> None:
    folder = built(eco)
    head = git(folder / "nthlayer-workers", "rev-parse", "HEAD")
    path = Path(run(eco, "scratch", "b1").stdout.strip())
    drop_scratch_record(folder)
    assert path.exists()
    assert postcheck_failures(eco, head) == {"scratch-gone"}


def test_scratch_remove_with_no_copy_is_a_no_op(eco: Path) -> None:
    built(eco)
    before = inputs(eco, "b1")
    assert run(eco, "scratch-remove", "b1").returncode == 0
    assert inputs(eco, "b1") == before


def test_scratch_remove_clears_a_record_whose_directory_is_gone(eco: Path) -> None:
    folder = built(eco)
    path = Path(run(eco, "scratch", "b1").stdout.strip())
    shutil.rmtree(path)
    head = git(folder / "nthlayer-workers", "rev-parse", "HEAD")
    assert postcheck_failures(eco, head) == {"scratch-gone"}  # still recorded
    assert run(eco, "scratch-remove", "b1").returncode == 0
    assert postcheck_failures(eco, head) == set()
    assert not any(str(path) in w for w in worktrees(eco / "nthlayer-workers"))


def test_postcheck_fails_a_gate_worktree_left_detached(eco: Path) -> None:
    # opensrm-boar: the tree was clean and at the head, but HEAD was detached,
    # so the next commit missed the branch
    folder = built(eco)
    head = git(folder / "nthlayer-workers", "rev-parse", "HEAD")
    git(folder / "nthlayer-workers", "checkout", "-q", "--detach", head)
    assert postcheck_failures(eco, head) == {"gated-on-branch"}


def test_postcheck_fails_a_gate_worktree_moved_off_the_gated_head(eco: Path) -> None:
    folder = built(eco)
    head = git(folder / "nthlayer-workers", "rev-parse", "HEAD")
    commit(folder / "nthlayer-workers", "stray.txt", "a commit the gate never saw\n")
    assert postcheck_failures(eco, head) == {"gated-at-head"}


def test_postcheck_fails_a_dirty_gate_worktree(eco: Path) -> None:
    folder = built(eco)
    head = git(folder / "nthlayer-workers", "rev-parse", "HEAD")
    (folder / "nthlayer-workers" / "README.md").write_text("left mutated\n")
    assert postcheck_failures(eco, head) == {"gated-clean"}


def test_postcheck_refuses_a_head_that_is_not_a_commit(eco: Path) -> None:
    built(eco)
    assert refused(run(eco, "postcheck", "b1", "--head", "no-such-ref"))


def test_postcheck_without_head_is_a_usage_error(eco: Path) -> None:
    built(eco)
    assert run(eco, "postcheck", "b1").returncode == 2


def test_teardown_removes_a_dirty_scratch_copy(eco: Path) -> None:
    folder = built(eco)
    path = Path(run(eco, "scratch", "b1").stdout.strip())
    (path / "README.md").write_text("mutated\n")
    proc = run(eco, "teardown", "b1")
    assert proc.returncode == 0, proc.stderr
    assert not folder.exists()
    assert not any(str(path) in w for w in worktrees(eco / "nthlayer-workers"))


def test_teardown_refuses_a_scratch_directory_that_is_not_a_worktree(eco: Path) -> None:
    folder = built(eco)
    (folder / "nthlayer-workers.scratch").mkdir()
    (folder / "nthlayer-workers.scratch" / "keep.txt").write_text("not ours\n")
    assert refused(run(eco, "teardown", "b1"))
    assert (folder / "nthlayer-workers.scratch" / "keep.txt").exists()
    assert (folder / "nthlayer-workers").is_dir()


# --------------------------------------------- the merge queue's folder (--at)
# opensrm-d7ky.8, gate-folders.md step 4: round 0 on the updated tree runs in
# <batch>-merge, a detached worktree of the updated head, because the branch
# stays checked out in the gate's own folder and git checks a branch out in
# one worktree only.


def test_build_at_detaches_the_gated_repo_beside_the_gate_folder(eco: Path) -> None:
    folder = built(eco)
    updated = commit(folder / "nthlayer-workers", "merged.txt", "main merged in\n")
    proc = run(eco, "--json", "build", "b1-merge", "--repo", "nthlayer-workers", "--at", updated)
    assert proc.returncode == 0, proc.stderr
    merge = eco / ".gates" / "b1-merge"
    assert git(merge / "nthlayer-workers", "rev-parse", "HEAD") == updated
    assert subprocess.run(["git", "-C", str(merge / "nthlayer-workers"), "symbolic-ref", "-q",
                           "HEAD"], capture_output=True).returncode != 0  # detached
    assert inputs(eco, "b1-merge")["gated"] == {"repo": "nthlayer-workers", "branch": None,
                                                "at": updated}
    report = json.loads(run(eco, "--json", "verify", "b1-merge").stdout)
    assert {c["id"] for c in report["checks"]} >= {"gated-at"}
    assert "gated-branch" not in {c["id"] for c in report["checks"]}
    assert report["ok"] is True
    # the gate's own folder is still on its branch
    assert run(eco, "verify", "b1").returncode == 0


def test_verify_fails_a_merge_folder_moved_off_its_commit(eco: Path) -> None:
    folder = built(eco)
    head = git(folder / "nthlayer-workers", "rev-parse", "HEAD")
    assert run(eco, "build", "b1-merge", "--repo", "nthlayer-workers", "--at", head).returncode == 0
    commit(eco / ".gates" / "b1-merge" / "nthlayer-workers", "stray.txt", "x\n")
    assert failed_checks(run(eco, "--json", "verify", "b1-merge")) == {"gated-at"}


def test_build_at_refuses_a_ref_that_is_not_a_commit(eco: Path) -> None:
    assert refused(run(eco, "build", "b1-merge", "--repo", "nthlayer-workers", "--at", "nope"))
    assert not (eco / ".gates" / "b1-merge").exists()


@pytest.mark.parametrize("extra", [
    ["--branch", "feat-x", "--at", "HEAD"],  # both
    [],                                     # neither
])
def test_build_takes_exactly_one_of_branch_and_at(eco: Path, extra: list) -> None:
    assert run(eco, "build", "b1-merge", "--repo", "nthlayer-workers", *extra).returncode == 2


def test_build_at_with_create_from_refuses(eco: Path) -> None:
    head = git(eco / "nthlayer-workers", "rev-parse", "HEAD")
    assert refused(run(eco, "build", "b1-merge", "--repo", "nthlayer-workers", "--at", head,
                       "--create-from", "main"))


def test_postcheck_refuses_a_merge_folder(eco: Path) -> None:
    head = git(eco / "nthlayer-workers", "rev-parse", "HEAD")
    assert run(eco, "build", "b1-merge", "--repo", "nthlayer-workers", "--at", head).returncode == 0
    assert refused(run(eco, "postcheck", "b1-merge", "--head", head))


def test_a_merge_folder_tears_down(eco: Path) -> None:
    head = git(eco / "nthlayer-workers", "rev-parse", "HEAD")
    assert run(eco, "build", "b1-merge", "--repo", "nthlayer-workers", "--at", head).returncode == 0
    assert run(eco, "teardown", "b1-merge").returncode == 0
    assert not (eco / ".gates" / "b1-merge").exists()


# --- opensrm-d7ky.10: advisory polish from the d7ky.1 gate -----------------


def test_spec_examples_failure_names_both_suffixes(eco: Path) -> None:
    old = git(eco / "opensrm", "rev-list", "--max-parents=0", "HEAD")
    proc = run(eco, "--json", "build", "b1", "--repo", "nthlayer-common", "--branch", "feat-y",
               "--create-from", "main", "--pin", f"opensrm={old}")
    check = next(c for c in json.loads(proc.stdout)["checks"] if c["id"] == "spec-examples")
    assert not check["ok"]
    assert "*.yaml or *.yml" in check["detail"], check


@pytest.mark.parametrize("where", ["before", "after"])
def test_json_is_accepted_before_or_after_the_subcommand(eco: Path, where: str) -> None:
    build = ["build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x"]
    proc = run(eco, *(["--json", *build] if where == "before" else [*build, "--json"]))
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["ok"] is True
    sha = git(eco / "opensrm", "rev-parse", "HEAD")
    for argv in (["verify", "b1"], ["repin", "b1", "opensrm", sha],
                 ["postcheck", "b1", "--head", git(eco / "nthlayer-workers", "rev-parse", "feat-x")]):
        proc = run(eco, *(["--json", *argv] if where == "before" else [*argv, "--json"]))
        assert "checks" in json.loads(proc.stdout), (argv, proc.stdout, proc.stderr)


def test_without_json_verify_prints_text(eco: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    proc = run(eco, "verify", "b1")
    assert proc.returncode == 0, proc.stderr
    with pytest.raises(json.JSONDecodeError):
        json.loads(proc.stdout)


def test_two_spec_dirs_get_two_check_ids(eco: Path) -> None:
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    (eco / ".gates" / "b1" / "nthlayer-workers" / "pyproject.toml").write_text(
        SOURCE_LINE + "\n" + SPEC_LINE + "\n" + 'opensrm_spec_dir = "../../../opensrm"\n')
    proc = run(eco, "--json", "verify", "b1")
    ids = [c["id"] for c in json.loads(proc.stdout)["checks"] if c["id"].startswith("spec-dir")]
    assert ids == ["spec-dir:../opensrm", "spec-dir:../../../opensrm"]
    assert failed_checks(proc) == {"spec-dir:../../../opensrm"}


def _module():
    sys.path.insert(0, str(SCRIPT.parent))
    try:
        import eco_gate
    finally:
        sys.path.pop(0)
    return eco_gate


def test_a_subcommand_with_no_handler_raises_not_tears_down(
        eco: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """main dispatches by name: before d7ky.10 any unmatched command fell
    through to teardown."""
    eco_gate = _module()
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    real = eco_gate.parser

    def with_extra():
        p = real()
        sub = next(a for a in p._actions if a.dest == "command")
        sub.add_parser("extra").add_argument("batch")
        return p

    monkeypatch.setattr(eco_gate, "parser", with_extra)
    with pytest.raises(AssertionError):
        eco_gate.main(["--root", str(eco), "extra", "b1"])
    assert (eco / ".gates" / "b1" / "inputs.json").is_file()


def test_every_real_subcommand_dispatches(eco: Path) -> None:
    sub = next(a for a in _module().parser()._actions if a.dest == "command")
    for name in sub.choices:
        proc = run(eco, name, "never-built", *(["x", "y"] if name == "repin" else []),
                   *(["--head", "0" * 40] if name == "postcheck" else []),
                   *(["--repo", "nthlayer-workers", "--branch", "nope"] if name == "build" else []))
        # a batch never built is refused (exit 3, the tool's own message), never a crash
        assert refused(proc), (name, proc.returncode, proc.stderr)


def test_teardown_from_inside_the_folder_ignores_a_relative_path_in_a_state(eco: Path) -> None:
    """names_folder resolves only absolute strings, so a relative string never
    names the folder, wherever teardown runs from (d7ky.1 provenance)."""
    assert run(eco, "build", "b1", "--repo", "nthlayer-workers", "--branch", "feat-x").returncode == 0
    folder = eco / ".gates" / "b1"
    gate_state(eco).write_text(json.dumps({"audit_trail": [{"cwd": "nthlayer-workers"}]}))
    proc = subprocess.run([sys.executable, str(SCRIPT), "--root", str(eco), "teardown", "b1"],
                          capture_output=True, text=True, cwd=folder / "nthlayer-workers")
    assert proc.returncode == 0, proc.stderr
    assert not folder.exists()

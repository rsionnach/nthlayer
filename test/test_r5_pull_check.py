"""Tests for scripts/r5_pull_check.py, the pull guard [opensrm-pt22].

Each test builds a throwaway ecosystem in tmp_path: real git repos directly
under a root, and a real linked worktree. Fixture shapes come from the things
the check reads, not from the check:

- the lock: the JSON shape ``.claude/hooks/r5-lock.sh`` documents and writes
  (``_lock_write``: supervisor, target, repo, session_id, acquired_at,
  refreshed_at, timestamps ``date -u +%Y-%m-%dT%H:%M:%SZ``), at
  ``.claude/r5-supervisor-<repo>.lock``; its constants as the script spells
  them (``LEASE_SECONDS=900``, ``ABSOLUTE_TTL_SECONDS=86400  # 24h``);
- a consumer's uv path source, as nthlayer-generate's pyproject.toml writes it
  (``nthlayer-common = { path = "../nthlayer-common", editable = true }``);
- nthlayer-common's spec checkout default, as its tests/conftest.py declares it
  (``parser.addini(INI_OPTION, ..., default="../opensrm")``);
- the front door's seam tests, which read ``NTHLAYER_ECOSYSTEM_ROOT``
  (test/test_slo_kind_selection_seam.py), and the ``.claude/bin`` shims, which
  exec ``$ROOT/nthlayer/scripts/<tool>.py`` (``.claude/bin/r5-record.sh``);
- the hook payload: Claude Code's PreToolUse input (session_id, cwd,
  tool_name, tool_input.command).
"""
from __future__ import annotations

import datetime
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import r5_pull_check as pc  # noqa: E402

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "r5_pull_check.py"
NOW = datetime.datetime(2026, 12, 20, 12, 0, 0, tzinfo=datetime.timezone.utc)  # noqa: UP017 (3.9: the hook runs the system python3)
ME, OTHER = "session-me", "session-other"


def _git(*args, cwd):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                   env={"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
                        "HOME": str(cwd), "PATH": "/usr/bin:/bin"})


def _repo(root: Path, name: str, files: dict) -> Path:
    path = root / name
    path.mkdir()
    for rel, text in files.items():
        (path / rel).parent.mkdir(parents=True, exist_ok=True)
        (path / rel).write_text(text)
    (path / "README.md").write_text(name)
    _git("init", "-q", "-b", "main", cwd=path)
    _git("add", "-A", cwd=path)
    _git("commit", "-q", "-m", "init", cwd=path)
    return path


@pytest.fixture
def eco(tmp_path):
    root = tmp_path / "eco"
    root.mkdir()
    _repo(root, "opensrm", {"spec/v2/schema.json": "{}"})
    _repo(root, "nthlayer-common", {
        "pyproject.toml": '[project]\nname = "nthlayer-common"\n',
        "tests/conftest.py": 'INI_OPTION = "opensrm_spec_dir"\n'
                             'def pytest_addoption(parser):\n'
                             '    parser.addini(INI_OPTION, help="spec", default="../opensrm")\n'})
    _repo(root, "nthlayer-generate", {
        "pyproject.toml": '[project]\nname = "nthlayer-generate"\n\n[tool.uv.sources]\n'
                          'nthlayer-common = { path = "../nthlayer-common", editable = true }\n'})
    _repo(root, "nthlayer", {
        "test/test_seam.py": 'import os\nROOT = os.environ["NTHLAYER_ECOSYSTEM_ROOT"]\n'})
    _repo(root, "nthlayer-site", {"index.html": "<html></html>"})
    _git("worktree", "add", "-q", "-b", "wip", str(root / "nthlayer-common-wip"),
         cwd=root / "nthlayer-common")
    bin_dir = root / ".claude" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "r5-record.sh").write_text(
        '#!/usr/bin/env bash\nROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"\n'
        'REAL="${NTHLAYER_FRONT_DOOR:-$ROOT/nthlayer}/scripts/r5_record.py"\n'
        'exec python3 "$REAL" "$@"\n')
    hooks = root / ".claude" / "hooks"
    hooks.mkdir()
    (hooks / "r5-lock.sh").write_text("LEASE_SECONDS=900\n"
                                      "ABSOLUTE_TTL_SECONDS=86400  # 24h\n")
    return root


def lock(root: Path, repo: str, session: str = OTHER, acquired: str = "2026-12-20T11:50:00Z",
         refreshed: str | None = None, target: str = "opensrm-abcd") -> Path:
    path = root / ".claude" / f"r5-supervisor-{repo}.lock"
    path.write_text(json.dumps({
        "supervisor": "r5-supervise", "target": target, "repo": repo,
        "session_id": session, "acquired_at": acquired,
        "refreshed_at": refreshed or acquired}))
    return path


def payload(command: str, cwd: Path | None, session: str | None = ME) -> str:
    data = {"tool_name": "Bash", "tool_input": {"command": command}}
    if cwd is not None:
        data["cwd"] = str(cwd)
    if session is not None:
        data["session_id"] = session
    return json.dumps(data)


def run(root, command, cwd, session=ME):
    return pc.hook(root, payload(command, cwd, session), NOW)


# ------------------------------------------------------------ the bead's acceptance


def test_a_pull_of_opensrm_waits_for_another_session_s_common_gate(eco):
    lock(eco, "nthlayer-common")
    assert run(eco, "git -C opensrm pull --ff-only", eco) == 2
    assert run(eco, "cd opensrm && git pull", eco) == 2


def test_the_callers_own_common_gate_does_not_hold_its_pull(eco):
    lock(eco, "nthlayer-common", session=ME)
    assert run(eco, "git -C opensrm pull --ff-only", eco) == 0


def test_with_no_lock_every_pull_goes_ahead(eco):
    assert run(eco, "git -C opensrm pull && git -C nthlayer pull", eco) == 0


@pytest.mark.parametrize("gated", ["opensrm", "nthlayer-common", "nthlayer-generate",
                                   "nthlayer-site", "nthlayer"])
def test_a_pull_of_the_front_door_waits_for_any_member_s_gate(eco, gated):
    lock(eco, gated)
    assert run(eco, "git -C nthlayer pull", eco) == 2


def test_a_pull_inside_a_sibling_worktree_goes_ahead(eco):
    lock(eco, "nthlayer-common")
    assert run(eco, "git pull", eco / "nthlayer-common-wip") == 0
    assert run(eco, "git -C nthlayer-common-wip rebase origin/main", eco) == 0


# ------------------------------------------------------------ which gates read which checkout


@pytest.mark.parametrize("pulled,gated,refused", [
    ("nthlayer-common", "nthlayer-generate", True),   # uv path source
    ("opensrm", "nthlayer-common", True),             # conftest spec default
    ("opensrm", "nthlayer-generate", False),          # generate does not read the spec
    ("nthlayer-generate", "nthlayer-common", False),  # nobody reads a consumer
    ("nthlayer-site", "nthlayer", True),              # front-door seam tests read every sibling
    ("nthlayer-site", "opensrm", False),
    ("nthlayer-generate", "nthlayer-generate", True),  # a repo's own gate
], ids=["common-for-generate", "opensrm-for-common", "opensrm-not-for-generate",
        "consumer-not-for-common", "site-for-front-door", "site-not-for-opensrm", "own-repo"])
def test_a_pull_waits_only_for_a_gate_that_reads_the_checkout(eco, pulled, gated, refused):
    lock(eco, gated)
    assert run(eco, f"git -C {pulled} pull", eco) == (2 if refused else 0)


def test_a_name_that_prefixes_another_is_not_read_through_it(eco):
    """../nthlayer-common must not make a repo read the front door ../nthlayer."""
    names = pc.members(eco)
    assert pc._named_paths('path = "../nthlayer-common"', names) == {"nthlayer-common"}
    assert pc._named_paths('x = "../nthlayer"', names) == {"nthlayer"}


@pytest.mark.parametrize("shim", [
    'REAL="${NTHLAYER_FRONT_DOOR:-$ROOT/nthlayer}/scripts/r5_record.py"\n',
    'exec python3 "$ROOT/nthlayer/scripts/eco_doctor.py" "$@"\n',
], ids=["overridable-front-door", "plain-root"])
def test_either_shim_form_makes_every_gate_read_the_front_door(eco, shim):
    (eco / ".claude" / "bin" / "r5-record.sh").write_text(shim)
    lock(eco, "opensrm")
    assert run(eco, "git -C nthlayer pull", eco) == 2


def test_without_the_shims_the_front_door_is_not_read_by_every_gate(eco):
    (eco / ".claude" / "bin" / "r5-record.sh").unlink()
    lock(eco, "opensrm")
    assert run(eco, "git -C nthlayer pull", eco) == 0


# ------------------------------------------------------------ which commands


@pytest.mark.parametrize("sub", ["pull", "merge origin/main", "rebase origin/main",
                                 "reset --hard origin/main", "checkout main", "switch -c x"])
def test_every_subcommand_that_moves_a_checkout_is_guarded(eco, sub):
    lock(eco, "nthlayer-generate")
    assert run(eco, f"git -C nthlayer-common {sub}", eco) == 2


@pytest.mark.parametrize("command", ["git -C nthlayer-common fetch", "git -C nthlayer-common status",
                                     "git -C nthlayer-common log --oneline -3",
                                     "ls nthlayer-common"])
def test_a_command_that_moves_no_checkout_goes_ahead(eco, command):
    lock(eco, "nthlayer-generate")
    assert run(eco, command, eco) == 0


@pytest.mark.parametrize("command", [
    "git -c core.pager=cat -C nthlayer-common pull",
    "git --no-pager -C nthlayer-common pull",
    "git -C nthlayer-common/tests pull",
    "cd nthlayer-common/tests; git pull",
    "/usr/bin/git -C nthlayer-common pull",
    'echo "$(git -C nthlayer-common pull)"',
], ids=["config-option", "no-pager", "subdir-C", "subdir-cd", "full-path", "substitution"])
def test_the_forms_that_still_aim_at_the_main_checkout_are_guarded(eco, command):
    lock(eco, "nthlayer-generate")
    assert run(eco, command, eco) == 2


@pytest.mark.parametrize("prefix", ["PYTHONDONTWRITEBYTECODE=1", "A=1 B=2", "env", "env -i X=1",
                                    "sudo", "sudo -u rob", "command", "time", "nice -n 5",
                                    "nohup", "exec"])
def test_a_git_behind_assignments_or_wrappers_is_guarded(eco, prefix):
    """bash(1) SIMPLE COMMAND EXPANSION: leading NAME=value words are
    assignments, and env, sudo, command, time, nice, nohup and exec run the
    command after them."""
    lock(eco, "nthlayer-generate")
    assert run(eco, f"{prefix} git -C nthlayer-common pull", eco) == 2


def test_a_git_named_later_in_another_command_is_an_unknown_checkout(eco):
    """git_at: behind an unknown command the directory is UNKNOWN, refused only
    while some foreign lock lives; a quoted word naming git with no moving subcommand is no git."""
    lock(eco, "nthlayer-site")  # a gate that reads no nthlayer-common
    assert run(eco, "echo git -C nthlayer-common pull", eco) == 2
    assert run(eco, "sudo -u rob git -C nthlayer-common pull", eco) == 2
    assert run(eco, "grep -n 'git log' notes.md", eco) == 0
    (eco / ".claude" / "r5-supervisor-nthlayer-site.lock").unlink()
    assert run(eco, "echo git -C nthlayer-common pull", eco) == 0


@pytest.mark.parametrize("prefix", ["timeout 60", "xargs", "stdbuf -oL", "ionice -c3",
                                    "builtin exec", "doas"])
def test_the_other_common_wrappers_are_guarded(eco, prefix):
    lock(eco, "nthlayer-generate")
    assert run(eco, f"{prefix} git -C nthlayer-common pull", eco) == 2


def test_a_wrapper_without_options_keeps_the_directory_exact(eco):
    """timeout 60 has no option word, so a pull in a worktree stays allowed."""
    lock(eco, "nthlayer-generate")
    assert run(eco, "timeout 60 git -C nthlayer-common-wip pull", eco) == 0


def test_env_chdir_is_not_read_as_the_current_directory(eco):
    """GNU env -C (--chdir) runs git elsewhere: the directory is UNKNOWN."""
    lock(eco, "nthlayer-site")
    assert run(eco, "env -C nthlayer-common git pull", eco) == 2


@pytest.mark.parametrize("command", ['bash -c "git -C nthlayer-common pull"',
                                     "sh -c 'cd nthlayer-common && git pull'",
                                     "eval git -C nthlayer-common pull",
                                     "bash -lc 'git -C nthlayer-common pull'",
                                     "sh -ec 'git -C nthlayer-common pull'",
                                     "bash -c -- 'git -C nthlayer-common pull'",
                                     "timeout 5 bash -c 'git -C nthlayer-common pull'",
                                     "FOO=1 bash -c 'git -C nthlayer-common pull'",
                                     "env bash -c 'git -C nthlayer-common pull'"],
                         ids=["bash-c", "sh-c-cd", "eval", "clustered-lc", "clustered-ec",
                              "double-dash", "wrapped", "assigned", "env-wrapped"])
def test_a_command_line_run_by_a_shell_or_eval_is_read(eco, command):
    lock(eco, "nthlayer-generate")
    assert run(eco, command, eco) == 2


def test_a_shell_c_aimed_at_a_worktree_goes_ahead(eco):
    lock(eco, "nthlayer-generate")
    assert run(eco, 'bash -c "git -C nthlayer-common-wip pull"', eco) == 0


def test_a_wrapped_shell_aimed_at_a_worktree_goes_ahead(eco):
    lock(eco, "nthlayer-generate")
    assert run(eco, "timeout 5 bash -lc 'git -C nthlayer-common-wip pull'", eco) == 0


@pytest.mark.parametrize("command", ["sudo -u rob bash -c 'git pull'",
                                     "ssh host 'git -C nthlayer-common pull'",
                                     "echo 'then git pull'"],
                         ids=["wrapper-with-options", "ssh", "echo-quoted"])
def test_a_git_it_cannot_place_is_unknown(eco, command):
    """_nested and _names_a_move: refused only while some foreign lock lives."""
    lock(eco, "nthlayer-site")
    assert run(eco, command, eco) == 2
    (eco / ".claude" / "r5-supervisor-nthlayer-site.lock").unlink()
    assert run(eco, command, eco) == 0


@pytest.mark.parametrize("command", [
    'bd update opensrm-x --append-notes "ran git pull in the worktree"',
    'gh pr create --title t --body "never git pull a main checkout mid-gate"',
    'git commit -m "refuse git pull of a main checkout"'],
    ids=["bd-notes", "gh-body", "commit-message"])
def test_prose_that_names_a_pull_is_no_move(eco, command):
    lock(eco, "nthlayer-site")
    assert run(eco, command, eco) == 0


def test_an_unparseable_shell_c_naming_git_is_unknown(eco):
    lock(eco, "nthlayer-site")
    assert run(eco, """bash -c "git pull 'oops" """, eco) == 2


def test_minus_c_is_cumulative_as_git_applies_it(eco):
    lock(eco, "nthlayer-generate")
    assert run(eco, "git -C nthlayer-common -C tests pull", eco) == 2
    assert run(eco, "git -C nthlayer-common -C ../nthlayer-common-wip pull", eco) == 0


def test_pushd_and_popd_change_the_directory_as_cd_does(eco):
    lock(eco, "nthlayer-generate")
    assert run(eco, "pushd nthlayer-common && git pull", eco) == 2
    # popd returns to the cwd: a worktree here, so the pull goes ahead ...
    assert run(eco, "pushd ../nthlayer-common && popd && git pull",
               eco / "nthlayer-common-wip") == 0
    # ... and a main checkout there, so it is refused
    assert run(eco, "pushd ../nthlayer-common-wip && popd && git pull",
               eco / "nthlayer-common") == 2


@pytest.mark.parametrize("command", ["grep -rn 'git pull' docs/", 'rg "git reset --hard" CLAUDE.md',
                                     "egrep 'git (pull|merge)' notes.md"],
                         ids=["grep", "rg", "egrep"])
def test_a_search_for_git_text_is_no_move(eco, command):
    lock(eco, "nthlayer-site")
    assert run(eco, command, eco) == 0


@pytest.mark.parametrize("cd,refused", [("cd -- ../nthlayer-common", True),
                                        ("cd -L ../nthlayer-common", True),
                                        ("cd -P ../nthlayer-common", True),
                                        ("cd -", True)],
                         ids=["double-dash", "logical", "physical-unknown", "oldpwd-unknown"])
def test_cd_options_are_not_read_as_the_directory(eco, cd, refused):
    """bash(1) cd [-L|[-P [-e]] [-@]] [dir]; cd - is OLDPWD. -P and - are UNKNOWN."""
    lock(eco, "nthlayer-generate")
    assert run(eco, f"{cd} && git pull", eco / "nthlayer-common-wip") == (2 if refused else 0)


def test_cd_folds_dot_dot_logically_as_bash_does(eco):
    """From a cwd that no longer exists, cd ../x still names <parent>/x."""
    lock(eco, "nthlayer-generate")
    assert run(eco, "cd ../nthlayer-common && git pull", eco / "deleted-dir") == 2


def test_the_lock_file_name_names_the_gated_repo(eco):
    """A non-string repo field (or a wrong one) does not change the key."""
    path = lock(eco, "nthlayer-generate")
    data = json.loads(path.read_text())
    data["repo"] = 5
    path.write_text(json.dumps(data))
    assert run(eco, "git -C nthlayer-common pull", eco) == 2


def test_a_lock_for_a_repo_not_on_disk_reads_every_checkout(eco):
    lock(eco, "nthlayer-ghost")
    assert run(eco, "git -C nthlayer-site pull", eco) == 2


def test_a_lock_released_before_it_is_read_does_not_hold(eco, monkeypatch):
    path = lock(eco, "nthlayer-generate")
    real = Path.read_text

    def vanish(self, *a, **k):
        if self == path:
            path.unlink()
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", vanish)
    assert pc.foreign_locks(eco, ME, NOW) == []


@pytest.mark.parametrize("command", ["pushd -n nthlayer-common-wip; git pull",
                                     "pushd ../nthlayer-common-wip && pushd /tmp && popd +1 && git pull",
                                     "popd && git pull"],
                         ids=["pushd-n", "popd-rotate", "popd-empty-stack"])
def test_a_directory_stack_move_it_cannot_follow_is_unknown(eco, command):
    """bash(1): pushd -n does not cd; popd +N rotates; popd with no pushd
    in the line returns to a directory the check never saw."""
    lock(eco, "nthlayer-site")
    assert run(eco, command, eco / "nthlayer-common") == 2


def test_cd_changes_the_directory_for_later_commands_only(eco):
    lock(eco, "nthlayer-generate")
    assert run(eco, "git pull; cd nthlayer-common", eco / "nthlayer-common-wip") == 0
    assert run(eco, "cd ../nthlayer-common && git pull", eco / "nthlayer-common-wip") == 2


@pytest.mark.parametrize("command", ["git -C $REPO pull", "cd $X && git pull",
                                     "git --git-dir=/elsewhere/.git pull",
                                     "git --work-tree /w pull"],
                         ids=["var-C", "var-cd", "git-dir", "work-tree"])
def test_a_directory_it_cannot_know_is_refused_while_any_foreign_lock_lives(eco, command):
    lock(eco, "nthlayer-site")
    assert run(eco, command, eco) == 2
    (eco / ".claude" / "r5-supervisor-nthlayer-site.lock").unlink()
    assert run(eco, command, eco) == 0


def test_an_unparseable_pull_is_refused_while_a_foreign_lock_lives(eco):
    lock(eco, "nthlayer-site")
    assert run(eco, "git -C opensrm pull 'unclosed", eco) == 2
    assert run(eco, "PYTHONDONTWRITEBYTECODE=1 git -C opensrm pull 'unclosed", eco) == 2
    assert run(eco, "echo 'unclosed", eco) == 0


def test_a_directory_outside_the_ecosystem_is_not_guarded(eco, tmp_path):
    other = tmp_path / "elsewhere"
    other.mkdir()
    _git("init", "-q", cwd=other)
    lock(eco, "nthlayer")
    assert run(eco, "git pull", other) == 0
    assert run(eco, "git pull", eco) == 0  # the root itself is no checkout


# ------------------------------------------------------------ locks


def test_another_session_s_lock_past_its_lease_still_holds(eco):
    """A reviewer outruns the 15-minute lease without a refresh."""
    lock(eco, "nthlayer-generate", acquired="2026-12-20T10:00:00Z")
    assert run(eco, "git -C nthlayer-common pull", eco) == 2


def test_a_lock_past_the_absolute_ttl_no_longer_holds(eco):
    lock(eco, "nthlayer-generate", acquired="2026-12-19T11:59:00Z")
    assert run(eco, "git -C nthlayer-common pull", eco) == 0
    lock(eco, "nthlayer-generate", acquired="2026-12-19T12:01:00Z")
    assert run(eco, "git -C nthlayer-common pull", eco) == 2


@pytest.mark.parametrize("text", ["{not json", "[]", ""], ids=["broken", "array", "empty"])
def test_an_unreadable_lock_holds(eco, text):
    (eco / ".claude" / "r5-supervisor-nthlayer-generate.lock").write_text(text)
    assert run(eco, "git -C nthlayer-common pull", eco) == 2


def test_an_unreadable_timestamp_or_ttl_holds(eco):
    lock(eco, "nthlayer-generate", acquired="yesterday")
    assert run(eco, "git -C nthlayer-common pull", eco) == 2
    lock(eco, "nthlayer-generate", acquired="2026-12-01T00:00:00Z")
    (eco / ".claude" / "hooks" / "r5-lock.sh").write_text("LEASE_SECONDS=900\n")
    assert run(eco, "git -C nthlayer-common pull", eco) == 2


def test_with_no_session_in_the_payload_every_lock_is_another_session_s(eco):
    lock(eco, "nthlayer-generate", session=ME)
    assert run(eco, "git -C nthlayer-common pull", eco, session=None) == 2


# ------------------------------------------------------------ the hook


def test_the_refusal_names_the_checkout_the_gate_and_the_way_out(eco, capsys):
    lock(eco, "nthlayer-generate", target="opensrm-zz99")
    assert run(eco, "git -C nthlayer-common pull", eco) == 2
    err = capsys.readouterr().err
    assert "nthlayer-common main checkout" in err and "opensrm-zz99" in err
    assert "eco-worktree.sh" in err


def test_the_cli_exits_2_on_a_refusal_and_0_otherwise(eco):
    # The CLI judges on the real clock (no NOW to inject), so lock at the real
    # now: the fixture's fixed date ages past ABSOLUTE_TTL_SECONDS and reads stale.
    now = datetime.datetime.now(datetime.timezone.utc)  # noqa: UP017 (3.9)
    lock(eco, "nthlayer-generate", acquired=now.strftime("%Y-%m-%dT%H:%M:%SZ"))
    for command, code in (("git -C nthlayer-common pull", 2), ("git -C nthlayer-common fetch", 0)):
        out = subprocess.run([sys.executable, str(SCRIPT), "hook", "--root", str(eco)],
                             input=payload(command, eco, ME), text=True, capture_output=True,
                             check=False)
        assert out.returncode == code, out.stderr


def test_an_unreadable_payload_that_mentions_a_pull_is_judged_as_a_command(eco):
    lock(eco, "nthlayer-site")
    assert pc.hook(eco, "not json: git pull", NOW) == 2
    assert pc.hook(eco, "not json at all", NOW) == 0


def test_usage_errors_exit_1():
    assert pc.main([]) == 1
    assert pc.main(["hook"]) == 1


# ------------------------------------------------------------ fail-closed and allow sides


def test_cd_minus_p_is_unknown_even_toward_a_worktree(eco):
    lock(eco, "nthlayer-site")
    assert run(eco, "cd -P ../nthlayer-common-wip && git pull", eco / "nthlayer-common") == 2
    assert run(eco, "cd -L ../nthlayer-common-wip && git pull", eco / "nthlayer-common") == 0


def test_cd_double_dash_ends_the_options_and_bare_cd_is_home(eco, monkeypatch):
    lock(eco, "nthlayer-generate")
    assert run(eco, "cd -- ../nthlayer-common && git pull", eco / "nthlayer-common-wip") == 2
    # after --, a word starting with - is the directory, not an option
    (eco / "nthlayer-common-wip" / "-P").mkdir()
    assert run(eco, "cd -- -P && git pull", eco / "nthlayer-common-wip") == 0
    monkeypatch.setenv("HOME", str(eco / "nthlayer-common"))
    assert run(eco, "cd && git pull", eco / "nthlayer-common-wip") == 2
    monkeypatch.setenv("HOME", str(eco / "nthlayer-common-wip"))
    assert run(eco, "cd && git pull", eco / "nthlayer-common") == 0


def test_a_payload_without_cwd_is_an_unknown_directory(eco):
    lock(eco, "nthlayer-site")
    assert run(eco, "git pull", None) == 2


@pytest.mark.parametrize("lock_sh", ["LEASE_SECONDS=900\nABSOLUTE_TTL_SECONDS=abc\n", None],
                         ids=["non-numeric-ttl", "no-r5-lock-sh"])
def test_a_ttl_it_cannot_read_keeps_an_old_lock_live(eco, lock_sh):
    script = eco / ".claude" / "hooks" / "r5-lock.sh"
    if lock_sh is None:
        script.unlink()
    else:
        script.write_text(lock_sh)
    lock(eco, "nthlayer-generate", acquired="2026-11-01T00:00:00Z")
    assert run(eco, "git -C nthlayer-common pull", eco) == 2


def test_a_gated_repo_whose_files_cannot_be_read_reads_every_checkout(eco, monkeypatch):
    lock(eco, "nthlayer-generate")
    real = Path.read_text
    bad = eco / "nthlayer-generate" / "pyproject.toml"

    def refuse(self, *a, **k):
        if self == bad:
            raise PermissionError("denied")
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", refuse)
    assert run(eco, "git -C nthlayer-site pull", eco) == 2


def test_an_unparseable_line_naming_a_move_in_a_word_is_unknown(eco):
    lock(eco, "nthlayer-site")
    assert run(eco, "ssh host 'git -C nthlayer-common pull' 'unclosed", eco) == 2
    assert run(eco, "ssh host 'git -C nthlayer-common log' 'unclosed", eco) == 0


def test_named_paths_finds_a_name_after_a_longer_one(eco):
    names = pc.members(eco)
    assert pc._named_paths('a = "../nthlayer-common"\nb = "../nthlayer"', names) == \
        {"nthlayer-common", "nthlayer"}


@pytest.mark.parametrize("command", [
    "PYTHONDONTWRITEBYTECODE=1 git -C nthlayer-common-wip pull",
    "env git -C nthlayer-common-wip pull", "doas git -C nthlayer-common-wip pull",
    "chrt git -C nthlayer-common-wip pull", "eval git -C nthlayer-common-wip pull",
    "bash -c -- 'git -C nthlayer-common-wip pull'", "sh -c 'git -C nthlayer-common-wip pull'",
    "FOO=1 bash -c 'git -C nthlayer-common-wip pull'"],
    ids=["assignment", "env", "doas", "chrt", "eval", "double-dash", "sh", "assigned-shell"])
def test_the_exact_forms_aimed_at_a_worktree_go_ahead(eco, command):
    lock(eco, "nthlayer-generate")
    assert run(eco, command, eco) == 0


def test_a_checkout_nested_inside_a_member_is_not_its_main_checkout(eco):
    inner = eco / "nthlayer-common" / "vendor" / "inner"
    inner.mkdir(parents=True)
    _git("init", "-q", "-b", "main", cwd=inner)
    lock(eco, "nthlayer-generate")
    assert pc.main_checkout(eco, inner) is None
    assert run(eco, "git pull", inner) == 0


def test_a_worktree_inside_the_root_is_not_a_main_checkout(eco):
    assert pc.main_checkout(eco, eco / "nthlayer-common-wip") is None
    assert pc.main_checkout(eco, eco / "nthlayer-common" / "tests") == "nthlayer-common"


def test_a_non_string_command_in_the_payload_is_judged_as_unreadable(eco):
    lock(eco, "nthlayer-site")
    body = json.dumps({"tool_input": {"command": ["git", "pull"]}, "session_id": ME})
    assert pc.hook(eco, body, NOW) == 2


def test_main_refuses_extra_arguments(eco):
    assert pc.main(["hook", "--root", str(eco), "extra"]) == 1

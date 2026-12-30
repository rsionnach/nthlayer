"""Tests for scripts/r5_merge_check.py (opensrm-6kqs.6, R5-R49).

Sources for every input and expected value, never the script:

- section 6's "Verdict check" (docs/superpowers/specs/2026-11-03-r5-gate-v2-
  nthlayer-spec.md): CLEAN and the tree equal to ``verdict.tree_sha``, else a
  refusal naming the state or the mismatch;
- r5-supervise's Final step 3a for the archive names
  (``r5-state-<bead>-completed.json``, then ``-<repo>-``);
- gh's own JSON: ``gh pr view --json headRefOid,headRefName,baseRefName,files,
  changedFiles,commits`` (files as ``{"path", "additions", "deletions"}``,
  commits with ``messageHeadline``) and ``gh api repos/<o>/<r>/commits/<sha>``
  (``commit.tree.sha``), the REST commit object, and ``gh api
  repos/<o>/<r>/compare/<base>...<head>``, whose ``status`` is ``ahead``,
  ``identical``, ``behind`` or ``diverged`` (GitHub's compare API);
- the merge queue's record (gate-folders.md, "Parallel gates, serial merges",
  steps 4 and 5): ``merge_verified`` for the PR head, the verdict's tree as the
  gated tree, round 0 green, and main still an ancestor of the head;
- the PreToolUse hook protocol: the payload's ``tool_input.command``, exit 2
  blocks with stderr shown to the session;
- the exemptions ruled for bead 6: doc-only PRs skip R5; release-please and
  dependabot PRs carry no bead.

Run: uv run --no-project --with pytest pytest -q test/test_r5_merge_check.py
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "scripts" / "r5_merge_check.py"
sys.path.insert(0, str(SCRIPT.parent))
_spec = importlib.util.spec_from_file_location("r5_merge_check", SCRIPT)
assert _spec and _spec.loader
mc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mc)

REPO = "rsionnach/nthlayer"
HEAD = "c" * 40
TREE = "ab" * 20
OTHER_TREE = "cd" * 20
# A gated merge binds itself to the head judged (edge-cases, opensrm-6kqs.6).
BOUND = ["--match-head-commit", HEAD]


def view(files=("scripts/x.py",), subjects=("chore: fix it [opensrm-fx.1]",),
         branch="fx-branch", changed=None, head=HEAD, bodies=None) -> dict:
    """gh pr view's JSON for the fields the script asks for."""
    bodies = bodies or [""] * len(subjects)
    return {"headRefOid": head, "headRefName": branch, "baseRefName": "main",
            "files": [{"path": f, "additions": 1, "deletions": 0} for f in files],
            "changedFiles": len(files) if changed is None else changed,
            "commits": [{"oid": "d" * 40, "messageHeadline": s, "messageBody": bodies[i]}
                        for i, s in enumerate(subjects)]}


def archive(root: Path, name: str, *, repo="nthlayer", state="CLEAN", tree=TREE,
            bead="opensrm-fx.1", members=None, dropped=()) -> Path:
    """An r5-state archive whose audit trail ends in verdict_recorded. With
    ``members``, a grouped gate's (opensrm-thm6.3: batch_declared at
    pre-flight, member_dropped per ``dropped`` bead, both before the verdict;
    grouped-gate.md items 5 and 7)."""
    rec = {
        "supervisor": "r5-supervise", "version": 2, "target_bead": bead,
        "started_at": "2026-11-14T10:00:00+00:00", "passes": [], "advisory_passes": [],
        "completed_passes": [], "advisory_results": [], "status": "completed",
        "diff_range": {repo: {"base": "1" * 40, "head": HEAD, "worktree": None}},
        "audit_trail": [{"ts": "2026-11-14T10:30:00+00:00", "event": "verdict_recorded",
                         "state": state, "tree_sha": tree, "head_sha": HEAD}],
    }
    if members is not None:
        size = {"members": len(members), "changed_lines": 120, "excluded_paths": []}
        rec["audit_trail"][:0] = [
            {"ts": "2026-11-14T10:00:00+00:00", "event": "batch_declared",
             "members": list(members), "batch_size": size},
            *({"ts": "2026-11-14T10:20:00+00:00", "event": "member_dropped", "bead": b,
               "reason": "held the batch back", "reverted_shas": ["e" * 40]} for b in dropped)]
    (root / ".claude").mkdir(exist_ok=True)
    path = root / ".claude" / name
    path.write_text(json.dumps(rec))
    return path


@pytest.fixture
def stub(monkeypatch):
    """gh answers from a dict: the PR view and the head commit's tree."""
    answers = {"view": view(), "tree": TREE}
    calls = []

    def fake(args):
        calls.append(args)
        if args[:2] == ["pr", "view"]:
            if isinstance(answers["view"], Exception):
                raise answers["view"]
            return json.dumps(answers["view"])
        if args[:2] == ["api", "--paginate"]:
            assert args[2] == f"repos/{REPO}/pulls/7/files"
            if ".status" in args[4]:  # the lock refresh's read (opensrm-hecqw)
                if isinstance(answers.get("statuses"), Exception):
                    raise answers["statuses"]
                return "".join(s + "\n" for s in answers["statuses"])
            if isinstance(answers.get("renamed_from"), Exception):
                raise answers["renamed_from"]
            return "".join(p + "\n" for p in answers.get("renamed_from", ()))
        if args[0] == "api" and args[1].startswith(f"repos/{REPO}/compare/"):
            if args[1] == f"repos/{REPO}/compare/{VERIFIED_MAIN}...main":
                return answers.get("main_on_base", "ahead") + "\n"
            assert args[1] == f"repos/{REPO}/compare/main...{answers['view']['headRefOid']}"
            return answers.get("compare", "ahead") + "\n"
        if args[0] == "api":
            assert args[1] == f"repos/{REPO}/commits/{answers['view']['headRefOid']}"
            return answers["tree"] + "\n"
        raise AssertionError(args)

    monkeypatch.setattr(mc, "gh", fake)
    answers["calls"] = calls
    return answers


def payload(command: str) -> str:
    return json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})


# ------------------------------------------------------------ the verdict


def test_a_clean_verdict_for_the_head_tree_allows(tmp_path, stub):
    archive(tmp_path, "r5-state-fx.1-completed.json")
    assert "verdict CLEAN" in mc.judge(tmp_path, REPO, "7", BOUND)


def test_a_commit_after_the_gate_refuses_naming_the_mismatch(tmp_path, stub):
    archive(tmp_path, "r5-state-fx.1-completed.json")
    stub["tree"] = OTHER_TREE
    with pytest.raises(mc.Refused) as caught:
        mc.judge(tmp_path, REPO, "7", BOUND)
    assert "tree_mismatch" in str(caught.value)
    assert TREE in str(caught.value) and OTHER_TREE in str(caught.value)


def test_a_verdict_that_is_not_clean_refuses(tmp_path, stub):
    archive(tmp_path, "r5-state-fx.1-completed.json", state="ESCALATED")
    with pytest.raises(mc.Refused, match="not_clean: state ESCALATED"):
        mc.judge(tmp_path, REPO, "7", BOUND)


def test_no_archive_refuses(tmp_path, stub):
    with pytest.raises(mc.Refused, match="opensrm-fx.1: no archive"):
        mc.judge(tmp_path, REPO, "7", BOUND)


def test_an_archive_with_no_verdict_refuses(tmp_path, stub):
    path = archive(tmp_path, "r5-state-fx.1-completed.json")
    rec = json.loads(path.read_text())
    rec["audit_trail"] = []
    path.write_text(json.dumps(rec))
    with pytest.raises(mc.Refused, match="no_verdict"):
        mc.judge(tmp_path, REPO, "7", BOUND)


def test_an_archive_from_another_repo_says_nothing_about_this_pr(tmp_path, stub):
    archive(tmp_path, "r5-state-fx.1-completed.json", repo="nthlayer-common")
    with pytest.raises(mc.Refused, match="gated repo nthlayer-common, not nthlayer"):
        mc.judge(tmp_path, REPO, "7", BOUND)


def test_the_repo_named_archive_is_read_when_the_plain_one_is_another_repos(tmp_path, stub):
    """Final step 3a: the second gate of a bead is r5-state-<bead>-<repo>-completed.json."""
    archive(tmp_path, "r5-state-fx.1-completed.json", repo="nthlayer-common")
    archive(tmp_path, "r5-state-fx.1-nthlayer-completed.json")
    assert "r5-state-fx.1-nthlayer-completed.json" in mc.judge(tmp_path, REPO, "7", BOUND)


def test_a_hyphenated_archive_name_is_found(tmp_path, stub):
    """Older archives spell the bead's dots as hyphens (r5-state-wo62-4-1-...)."""
    archive(tmp_path, "r5-state-fx-1-completed.json")
    assert "verdict CLEAN" in mc.judge(tmp_path, REPO, "7", BOUND)


def _epic_verdict(root: Path, run: str, tree: str = TREE, state: str = "CLEAN") -> None:
    """epic-executor Step 9 writes <run-dir>/verdict.json (ruling M3)."""
    d = root / ".claude" / "r5-reports" / "opensrm-fx.1" / run
    d.mkdir(parents=True)
    (d / "verdict.json").write_text(json.dumps(
        {"state": state, "tree_sha": tree, "head_sha": HEAD, "at": "2026-11-14T10:00:00Z"}))


def test_an_epic_task_s_verdict_json_is_read(tmp_path, stub):
    _epic_verdict(tmp_path, "epic-20261114T100000Z", tree=OTHER_TREE)
    with pytest.raises(mc.Refused, match="tree_mismatch"):
        mc.judge(tmp_path, REPO, "7", BOUND)
    _epic_verdict(tmp_path, "epic-20261114T110000Z")
    assert "verdict.json" in mc.judge(tmp_path, REPO, "7", BOUND)


def test_an_epic_verdict_that_is_not_clean_refuses(tmp_path, stub):
    _epic_verdict(tmp_path, "epic-20261114T100000Z", state="ESCALATED")
    with pytest.raises(mc.Refused, match="not_clean"):
        mc.judge(tmp_path, REPO, "7", BOUND)


# opensrm-thm6.2: until then the check allowed a PR on the FIRST bead with a
# CLEAN verdict, so nthlayer#240 merged opensrm-xfxx's commit on opensrm-n2xc's
# gate. Every bead in the subjects now needs its own verdict for the tree.
TWO_BEADS = ("test: first [opensrm-fx.2]", "chore: then [opensrm-fx.1]")


def test_one_gated_bead_does_not_vouch_for_another(tmp_path, stub):
    stub["view"] = view(subjects=TWO_BEADS)
    archive(tmp_path, "r5-state-fx.1-completed.json")
    with pytest.raises(mc.Refused) as caught:
        mc.judge(tmp_path, REPO, "7", BOUND)
    message = str(caught.value)
    assert "not gated for this tree: opensrm-fx.2 (gated: opensrm-fx.1)" in message
    assert "opensrm-fx.2: no archive" in message


def test_every_bead_gated_for_the_tree_allows(tmp_path, stub):
    stub["view"] = view(subjects=TWO_BEADS)
    archive(tmp_path, "r5-state-fx.1-completed.json")
    archive(tmp_path, "r5-state-fx.2-completed.json", bead="opensrm-fx.2")
    allowed = mc.judge(tmp_path, REPO, "7", BOUND)
    assert "for every bead in its commit subjects" in allowed
    assert "opensrm-fx.2 (r5-state-fx.2-completed.json)" in allowed
    assert "opensrm-fx.1 (r5-state-fx.1-completed.json)" in allowed


def test_a_second_bead_gated_for_another_tree_refuses(tmp_path, stub):
    stub["view"] = view(subjects=TWO_BEADS)
    archive(tmp_path, "r5-state-fx.1-completed.json")
    archive(tmp_path, "r5-state-fx.2-completed.json", bead="opensrm-fx.2", tree=OTHER_TREE)
    with pytest.raises(mc.Refused) as caught:
        mc.judge(tmp_path, REPO, "7", BOUND)
    message = str(caught.value)
    assert "not gated for this tree: opensrm-fx.2 (gated: opensrm-fx.1)" in message
    assert "r5-state-fx.2-completed.json: tree_mismatch" in message


# Synthetic, in the shape of GitHub's own split of a long subject (PR204_CUT
# below is the real thing): the headline ends in "\u2026" and the body starts
# with "\u2026" and the rest of the subject, then a blank line.
CUT = ("b: a long subject that GitHub cut before its bead [opensrm-f\u2026",
       "\u2026x.2]\n\nThe body proper.")


def test_a_bead_in_a_cut_subject_is_still_required(tmp_path, stub):
    stub["view"] = view(subjects=("a: first [opensrm-fx.1]", CUT[0]), bodies=("", CUT[1]))
    archive(tmp_path, "r5-state-fx.1-completed.json")
    with pytest.raises(mc.Refused, match=r"not gated for this tree: opensrm-fx\.2"):
        mc.judge(tmp_path, REPO, "7", BOUND)


def test_a_bead_in_a_cut_subject_is_covered_by_its_own_verdict(tmp_path, stub):
    stub["view"] = view(subjects=("a: first [opensrm-fx.1]", CUT[0]), bodies=("", CUT[1]))
    archive(tmp_path, "r5-state-fx.1-completed.json")
    archive(tmp_path, "r5-state-fx.2-completed.json", bead="opensrm-fx.2")
    assert "opensrm-fx.2 (r5-state-fx.2-completed.json)" in mc.judge(tmp_path, REPO, "7", BOUND)


def test_a_cut_subject_with_no_continuation_refuses(tmp_path, stub):
    stub["view"] = view(subjects=("a: first [opensrm-fx.1]", CUT[0]))
    archive(tmp_path, "r5-state-fx.1-completed.json")
    with pytest.raises(mc.Refused, match="cut by GitHub with no continuation"):
        mc.judge(tmp_path, REPO, "7", BOUND)


# nthlayer#204's five cut commits: headline and body exactly as `gh pr view 204
# --json commits` returned them, and the whole subject from the REST commits API
# (`commit.message`), an independent source (opensrm-thm6.2 provenance).
PR204_CUT = [
    ("chore: round 0's provenance mechanical checks, scripts/r5_provenance_…",
     "…checks.py [opensrm-6kqs.5]\n\nR5-R33 over the test files changed in BASE..HEAD: module-level skip,\nlayout-relative path, early return in a test body, swallowing except and\ncollection-time parametrise without a minimum (static, ast at HEAD), and\nzero-collecting modules and changed tests SKIPPED or deselected (runtime,\nin the repo's own environment through a probe plugin). Each hit is a\nblocking section 6 provenance finding; a check that cannot run exits 1.\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>",
     "chore: round 0's provenance mechanical checks, scripts/r5_provenance_checks.py [opensrm-6kqs.5]"),
    ('chore: r5_record derives a preflight round from round0_completed [ope…',
     '…nsrm-6kqs.5]\n\nRound 0 (R5-R1) is round 1, kind preflight, lenses {} and a preflight\nobject with results, findings and verdict. A PREFLIGHT_FAILED round 0 is a\ncomplete record; a contradicting verdict, a late or repeated round 0 and\nany round after a failed one are refused. Archives without the event\nderive unchanged (sweep: 61 built, 37 refused).\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>',
     'chore: r5_record derives a preflight round from round0_completed [opensrm-6kqs.5]'),
    ('test: R5-R33 fixtures per clause and the preflight round [opensrm-6kq…',
     '…s.5]\n\nSynthetic git repos in tmp_path, one fixture per R5-R33 clause, the\narchetypes shape rebuilt (module skip, parents[2], empty-able parametrise)\nwith all three hits, negatives for each check, and runtime checks over a\ntiny pytest project run with the current interpreter.\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>',
     'test: R5-R33 fixtures per clause and the preflight round [opensrm-6kqs.5]'),
    ("ci: run test_r5_provenance_checks.py on the runner's Python and 3.9 […",
     '…opensrm-6kqs.5]\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>',
     "ci: run test_r5_provenance_checks.py on the runner's Python and 3.9 [opensrm-6kqs.5]"),
    ("docs: R5 Gate v2 spec v1.12, preflight round and bead 5's split closi…",
     '…ng condition [opensrm-6kqs.5]\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>',
     "docs: R5 Gate v2 spec v1.12, preflight round and bead 5's split closing condition [opensrm-6kqs.5]"),
]


def test_subject_of_rejoins_github_s_split_exactly():
    for headline, body, whole in PR204_CUT:
        assert mc.subject_of({"messageHeadline": headline, "messageBody": body}) == whole
    assert {mc.beads_in([whole])[0] for _, _, whole in PR204_CUT} == {"opensrm-6kqs.5"}


def test_a_covered_bead_s_other_archives_are_not_reasons(tmp_path, stub):
    """fx.1's plain archive is another repo's, its second is CLEAN here: fx.1 is
    covered, so only fx.2's reason is named."""
    stub["view"] = view(subjects=TWO_BEADS)
    archive(tmp_path, "r5-state-fx.1-completed.json", repo="nthlayer-common")
    archive(tmp_path, "r5-state-fx.1-frontdoor-completed.json")
    with pytest.raises(mc.Refused) as caught:
        mc.judge(tmp_path, REPO, "7", BOUND)
    message = str(caught.value)
    assert "not gated for this tree: opensrm-fx.2 (gated: opensrm-fx.1)" in message
    assert "nthlayer-common" not in message


def test_beads_come_from_subjects_only():
    assert mc.beads_in(["r5(provenance): 1 finding · opensrm-6kqs.15",
                        "chore: x [opensrm-6kqs.15]", "fix: y (opensrm-ab12)"]) == \
        ["opensrm-6kqs.15", "opensrm-ab12"]


@pytest.mark.parametrize("subject,expected", [
    ("test: R5-R33 fixtures per clause and the preflight round [opensrm-6kq\u2026", []),
    ("chore: x [opensrm-fx.1] and a long tail \u2026", ["opensrm-fx.1"]),
    ("opensrm-fx.1\u2026", []),
], ids=["cut-in-the-id", "cut-after-the-id", "one-cut-word"])
def test_a_subject_github_cut_short_loses_only_its_last_word(subject, expected):
    """gh's messageHeadline truncates long subjects with an ellipsis (seen on PR 204)."""
    assert mc.beads_in([subject]) == expected


def test_no_bead_in_any_subject_refuses(tmp_path, stub):
    stub["view"] = view(subjects=("quick fix",))
    with pytest.raises(mc.Refused, match="no opensrm-<id> in any commit subject"):
        mc.judge(tmp_path, REPO, "7", BOUND)


def test_a_head_tree_gh_cannot_give_refuses(tmp_path, stub):
    archive(tmp_path, "r5-state-fx.1-completed.json")
    stub["tree"] = "null"
    with pytest.raises(mc.Refused, match="cannot read the head tree"):
        mc.judge(tmp_path, REPO, "7", BOUND)


def test_a_pr_gh_cannot_read_refuses(tmp_path, stub):
    stub["view"] = mc.GhError("gh pr view: exit 1: no pull requests found")
    with pytest.raises(mc.Refused, match="cannot read PR"):
        mc.judge(tmp_path, REPO, "7", BOUND)


# ------------------------------------------------------------ exemptions


@pytest.mark.parametrize("files", [("CLAUDE.md",), ("docs/r5-gate.md", "README.rst", "x.txt")],
                         ids=["one-md", "md-rst-txt"])
def test_a_doc_only_pr_is_exempt(tmp_path, stub, files):
    stub["view"] = view(files=files, subjects=("no bead here",))
    assert "exempt: doc-only" in mc.judge(tmp_path, REPO, "7", BOUND)
    assert not any(c[:2] == ["api", f"repos/{REPO}/commits/{HEAD}"] for c in stub["calls"])


@pytest.mark.parametrize("files,changed", [(("CLAUDE.md", "scripts/x.py"), None),
                                           (("CLAUDE.md",), 101), (("docs/x.py",), None),
                                           ((), 0)],
                         ids=["md-and-py", "truncated-list", "py-under-docs", "no-files"])
def test_a_pr_that_is_not_only_docs_is_not_exempt(tmp_path, stub, files, changed):
    stub["view"] = view(files=files, changed=changed, subjects=("no bead here",))
    with pytest.raises(mc.Refused, match="no opensrm-<id>"):
        mc.judge(tmp_path, REPO, "7", BOUND)


@pytest.mark.parametrize("branch", ["release-please--branches--main--components--meta",
                                    "dependabot/uv/meta-package/nthlayer-core-5.0.0"])
def test_release_please_and_dependabot_prs_are_exempt(tmp_path, stub, branch):
    stub["view"] = view(branch=branch, subjects=("chore(main): release meta 1.2.0",))
    assert "exempt: branch" in mc.judge(tmp_path, REPO, "7", BOUND)


def test_a_branch_merely_mentioning_release_please_is_not_exempt(tmp_path, stub):
    stub["view"] = view(branch="fix-release-please--config", subjects=("x",))
    with pytest.raises(mc.Refused):
        mc.judge(tmp_path, REPO, "7", BOUND)


# --------------------------------------------------------- command parsing


@pytest.mark.parametrize("command,expected", [
    ("gh pr merge 206 -R rsionnach/nthlayer --merge", [["206", "-R", "rsionnach/nthlayer", "--merge"]]),
    ("cd /x && gh pr merge 5 --repo a/b", [["5", "--repo", "a/b"]]),
    ("gh pr checks 5; gh pr merge 5 -Ra/b | tail -2", [["5", "-Ra/b"]]),
    ("gh pr view 1\n/usr/bin/gh pr merge 9 -R a/b", [["9", "-R", "a/b"]]),
    ("gh pr merge 1 -R a/b && gh pr merge 2 -R a/c", [["1", "-R", "a/b"], ["2", "-R", "a/c"]]),
    ('git commit -m "then gh pr merge 5"', []),
    ("git merge --ff-only origin/main", []),
    ("gh pr view 5 --json mergeCommit", []),
], ids=["plain", "after-cd", "semicolon-pipe", "newline-abs-path", "two", "quoted",
        "git-merge", "view"])
def test_merges_in(command, expected):
    assert mc.merges_in(command) == expected


def test_an_unparseable_command_that_may_merge_refuses():
    with pytest.raises(mc.Refused, match="cannot parse"):
        mc.merges_in('gh pr merge 5 -R a/b --body "unclosed')
    assert mc.merges_in('echo "unclosed') == []


@pytest.mark.parametrize("args,expected", [
    (["206", "-R", "a/b", "--merge"], ("a/b", "206")),
    (["--repo=a/b", "7"], ("a/b", "7")),
    (["-Ra/b", "7", "-d"], ("a/b", "7")),
    (["https://github.com/a/b/pull/12"], ("a/b", "12")),
    (["-R", "a/b", "https://github.com/a/b/pull/12/"], ("a/b", "12")),
    (["7", "-R", "a/b", "--body", "merge 8", "--merge"], ("a/b", "7")),
    (["5", "-R", "o/r", "-A", "me@example.invalid"], ("o/r", "5")),
    (["-t", "", "5", "-R", "o/r"], ("o/r", "5")),
])
def test_target_of(args, expected):
    assert mc.target_of(args) == expected


@pytest.mark.parametrize("args,match", [
    (["7"], "pass -R"),
    ([], "name exactly one PR"),
    (["-R", "a/b"], "name exactly one PR"),
    (["7", "8", "-R", "a/b"], "name exactly one PR"),
    (["my-branch", "-R", "a/b"], "by number or URL"),
    (["-R", "x/y", "https://github.com/a/b/pull/1"], "disagrees"),
    (["7", "-R"], "has no value"),
    (["7", "-R", "nthlayer"], "pass -R"),
])
def test_target_of_refuses_what_it_cannot_pin(args, match):
    with pytest.raises(mc.Refused, match=match):
        mc.target_of(args)


# -------------------------------------------------------------- the hook


def test_hook_allows_a_command_that_is_not_a_merge(tmp_path, stub, capsys):
    assert mc.hook(tmp_path, payload("git status --short")) == 0
    assert stub["calls"] == []


def test_hook_refuses_with_exit_2_and_says_why(tmp_path, stub, capsys):
    assert mc.hook(tmp_path, payload(f"gh pr merge 7 -R rsionnach/nthlayer --merge --match-head-commit {HEAD}")) == 2
    err = capsys.readouterr().err
    assert "merge refused" in err and "no archive" in err


def test_hook_allows_a_gated_merge(tmp_path, stub, capsys):
    archive(tmp_path, "r5-state-fx.1-completed.json")
    assert mc.hook(tmp_path, payload(f"gh pr merge 7 -R rsionnach/nthlayer --merge --match-head-commit {HEAD}")) == 0


def test_hook_refuses_when_any_merge_in_the_command_is_ungated(tmp_path, stub, capsys):
    archive(tmp_path, "r5-state-fx.1-completed.json")
    cmd = f"gh pr merge 7 -R rsionnach/nthlayer --match-head-commit {HEAD} && gh pr merge 8"
    assert mc.hook(tmp_path, payload(cmd)) == 2
    assert "pass -R" in capsys.readouterr().err


@pytest.mark.parametrize("raw", ["", "not json", json.dumps(["x"]), json.dumps({"tool_input": 5})])
def test_hook_lets_an_unreadable_payload_through(tmp_path, stub, raw):
    """Not a Bash payload it can read, and no merge in it."""
    assert mc.hook(tmp_path, raw) == 0


@pytest.mark.parametrize("raw", ['{"tool_input": "gh pr merge 5"}', 'gh pr merge 5 -R a/b',
                                 json.dumps({"tool_input": {"command": ["gh pr merge 5"]}})])
def test_hook_refuses_an_unreadable_payload_that_mentions_a_merge(tmp_path, stub, raw, capsys):
    """The module docstring: a merge it cannot judge is refused."""
    assert mc.hook(tmp_path, raw) == 2
    assert "unreadable" in capsys.readouterr().err


def test_the_hook_end_to_end_with_a_fake_gh(tmp_path):
    """The CLI as the PreToolUse shim runs it, with gh a script on PATH."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (tmp_path / "view.json").write_text(json.dumps(view()))
    fake = bin_dir / "gh"
    fake.write_text("#!/bin/sh\n"
                    f'if [ "$1" = pr ]; then cat "{tmp_path}/view.json"; '
                    f"else echo {TREE}; fi\n")
    fake.chmod(0o755)
    env = dict(os.environ, PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    run = lambda: subprocess.run(  # noqa: E731
        [sys.executable, str(SCRIPT), "hook", "--root", str(tmp_path)],
        input=payload(f"gh pr merge 7 -R {REPO} --merge --match-head-commit {HEAD}"), capture_output=True, text=True,
        env=env)
    refused = run()
    assert refused.returncode == 2 and "no archive" in refused.stderr
    archive(tmp_path, "r5-state-fx.1-completed.json")
    assert run().returncode == 0


@pytest.mark.parametrize("argv", [[], ["hook"], ["hook", "--root"], ["other", "--root", "x"],
                                  ["hook", "--root", "x", "y"], ["pr", "x"]])
def test_usage_exits_1(argv):
    out = subprocess.run([sys.executable, str(SCRIPT), *argv], capture_output=True, text=True,
                         input="")
    assert out.returncode == 1


def test_pr_with_no_pr_named_is_refused_not_a_usage_error():
    out = subprocess.run([sys.executable, str(SCRIPT), "pr", "--root", "x"],
                         capture_output=True, text=True)
    assert out.returncode == 2 and "name exactly one PR" in out.stderr


# ------------------------------------- edge-cases pass findings [6kqs.6]


@pytest.mark.parametrize("args,match", [
    (["--auto"] + BOUND, "--auto merges whatever head"),
    (["--auto=true"] + BOUND, "--auto merges whatever head"),
    (["--auto=1"] + BOUND, "--auto merges whatever head"),
    ([], f"add --match-head-commit {HEAD}"),
    (["--match-head-commit", "e" * 40], "got eeee"),
    (["--match-head-commit=" + HEAD[:12]], "got cccccccccccc"),
], ids=["auto", "auto-true", "auto-1", "unbound", "other-head", "short-head"])
def test_a_gated_merge_must_be_bound_to_the_head_judged(tmp_path, stub, args, match):
    """gh merges later than this check reads the head (much later with
    --auto): a push in between would merge a tree no verdict holds for."""
    archive(tmp_path, "r5-state-fx.1-completed.json")
    with pytest.raises(mc.Refused, match=match):
        mc.judge(tmp_path, REPO, "7", args)


@pytest.mark.parametrize("off", ["--auto=false", "--auto=False", "--auto=0"])
def test_auto_spelled_false_is_off(tmp_path, stub, off):
    archive(tmp_path, "r5-state-fx.1-completed.json")
    assert "verdict CLEAN" in mc.judge(tmp_path, REPO, "7", [off] + BOUND)


def test_the_equals_form_of_the_binding_is_read(tmp_path, stub):
    archive(tmp_path, "r5-state-fx.1-completed.json")
    assert "verdict CLEAN" in mc.judge(tmp_path, REPO, "7", [f"--match-head-commit={HEAD}"])


def test_an_exempt_pr_needs_no_binding(tmp_path, stub):
    stub["view"] = view(files=("CLAUDE.md",), subjects=("x",))
    assert "exempt" in mc.judge(tmp_path, REPO, "7", ["--auto"])


@pytest.mark.parametrize("name", ["r5-state-fx.1-common-completed.json",
                                  "r5-state-fx.1-frontdoor-completed.json"])
def test_a_second_archive_under_any_short_repo_name_is_read(tmp_path, stub, name):
    """Final step 3a names the second gate's archive by its repo, and the
    archives on disk use short names (zo0o-common, h0at-frontdoor)."""
    archive(tmp_path, "r5-state-fx.1-completed.json", repo="nthlayer-common")
    archive(tmp_path, name)
    assert name in mc.judge(tmp_path, REPO, "7", BOUND)


def test_a_numbered_archive_is_read(tmp_path, stub):
    """A third gate of a bead in one repo archives as -<repo>-2 (opensrm-m57x):
    the earlier gates' archives judge another tree; the numbered one is this
    PR's."""
    archive(tmp_path, "r5-state-fx.1-completed.json", tree="cd" * 20)
    archive(tmp_path, "r5-state-fx.1-nthlayer-completed.json", tree="cd" * 20)
    archive(tmp_path, "r5-state-fx.1-nthlayer-2-completed.json")
    assert "r5-state-fx.1-nthlayer-2-completed.json" in mc.judge(tmp_path, REPO, "7", BOUND)


def test_a_glob_match_of_another_bead_is_not_its_record(tmp_path, stub):
    """r5-state-fx-1-*-completed.json also matches bead fx.1.2's hyphenated
    archive: the record's target_bead decides."""
    archive(tmp_path, "r5-state-fx-1-2-completed.json", bead="opensrm-fx.1.2")
    with pytest.raises(mc.Refused, match="record of opensrm-fx.1.2, not opensrm-fx.1"):
        mc.judge(tmp_path, REPO, "7", BOUND)


@pytest.mark.parametrize("command,expected", [
    ("gh pr  merge 5 -R o/r", [["5", "-R", "o/r"]]),
    ("echo $(gh pr merge 5 -R o/r)", [["5", "-R", "o/r"]]),
    ("(gh pr merge 5 -R o/r)", [["5", "-R", "o/r"]]),
    ("echo `gh pr merge 5 -R o/r`", [["5", "-R", "o/r"]]),
    ("gh pr merge 5 \\\n  -R o/r", [["5", "-R", "o/r"]]),
    ("( gh pr merge 5 -R o/r )", [["5", "-R", "o/r"]]),
    ("echo $( gh pr merge 5 -R o/r )", [["5", "-R", "o/r"]]),
    ('gh pr merge 5 -t "" -R o/r', [["5", "-t", "", "-R", "o/r"]]),
], ids=["two-spaces", "dollar-paren", "subshell", "backticks", "continuation",
        "spaced-subshell", "spaced-dollar-paren", "empty-quoted-value"])
def test_merges_in_finds_the_shell_forms_edge_cases_named(command, expected):
    assert mc.merges_in(command) == expected


def test_a_code_file_renamed_to_a_doc_name_is_not_doc_only(tmp_path, stub):
    """gh pr view lists a rename by its new path only."""
    stub["view"] = view(files=("notes.md",), subjects=("x",))
    stub["renamed_from"] = ["scripts/x.py"]
    with pytest.raises(mc.Refused, match="no opensrm-<id>"):
        mc.judge(tmp_path, REPO, "7", BOUND)
    stub["renamed_from"] = ["old-notes.txt"]
    assert "exempt: doc-only" in mc.judge(tmp_path, REPO, "7", BOUND)




def test_a_newline_separates_two_merges():
    """Without the newline rule the second gh would read as the first's argument."""
    assert mc.merges_in("gh pr merge 1 -R a/b\ngh pr merge 2 -R a/c") == \
        [["1", "-R", "a/b"], ["2", "-R", "a/c"]]


def test_a_doc_only_pr_whose_renames_cannot_be_read_is_refused(tmp_path, stub):
    stub["view"] = view(files=("notes.md",), subjects=("x",))
    stub["renamed_from"] = mc.GhError("gh api --paginate repos: exit 1")
    with pytest.raises(mc.Refused, match="cannot read the renames"):
        mc.judge(tmp_path, REPO, "7", BOUND)


# ------------------------------------- docs-site static assets [opensrm-73q8]
#
# PR_302 is nthlayer#302's whole file list (gh pr view 302 --json files), the
# architecture hub merged by hand 2026-12-20 because this check refused it;
# mkdocs.yml's docs_dir is docs-site/. HUB is its docs-site/ part. The bead
# keeps mkdocs.yml out of the exemption (it changes the build), so #302 as a
# whole still needs a gate; a PR of only its docs-site/ files does not.

PR_302 = ("docs-site/architecture.md", "docs-site/architecture/breach-to-incident.html",
          "docs-site/architecture/fonts/LICENSE-OFL.txt",
          "docs-site/architecture/fonts/ibm-plex-sans-latin-var.woff2",
          "docs-site/architecture/fonts/instrument-serif-latin-400.woff2",
          "docs-site/architecture/fonts/jetbrains-mono-latin-var.woff2",
          "docs-site/architecture/index.html", "docs-site/architecture/inside-workers.html",
          "docs-site/architecture/manifest-to-outputs.html",
          "docs-site/architecture/system-map-dark.svg",
          "docs-site/architecture/system-map.html",
          "docs-site/architecture/verdict-lifecycle.html", "docs-site/commands/deps.md",
          "mkdocs.yml")
HUB = tuple(f for f in PR_302 if f.startswith("docs-site/"))


def test_pr_302_as_merged_still_needs_a_gate_for_its_mkdocs_yml(tmp_path, stub):
    stub["view"] = view(files=PR_302, subjects=("no bead here",))
    with pytest.raises(mc.Refused, match="no opensrm-<id>"):
        mc.judge(tmp_path, REPO, "7", BOUND)


@pytest.mark.parametrize("path", ["Docs-site/a.html", "DOCS-SITE/a.svg"],
                         ids=["capitalised", "upper"])
def test_the_docs_site_prefix_is_case_sensitive(tmp_path, stub, path):
    """git paths are case-sensitive: Docs-site/ is not mkdocs' docs_dir."""
    stub["view"] = view(files=(path,), subjects=("no bead here",))
    with pytest.raises(mc.Refused, match="no opensrm-<id>"):
        mc.judge(tmp_path, REPO, "7", BOUND)


@pytest.mark.parametrize("files", [HUB, ("docs-site/img/a.png", "docs-site/img/b.JPG",
                                         "docs-site/img/c.webp", "docs-site/img/d.gif")],
                         ids=["architecture-hub", "images"])
def test_static_assets_under_docs_site_are_doc_only(tmp_path, stub, files):
    stub["view"] = view(files=files, subjects=("no bead here",))
    assert "exempt: doc-only" in mc.judge(tmp_path, REPO, "7", BOUND)


@pytest.mark.parametrize("extra", ["demo/index.html", "test/fixtures/map.svg",
                                   "mkdocs.yml", "docs-site/extra.js",
                                   "docs-site-old/index.html", "site/index.html"],
                         ids=["html-in-demo", "svg-in-test", "mkdocs-yml", "js-in-docs-site",
                              "lookalike-dir", "built-site"])
def test_an_asset_outside_docs_site_or_another_type_is_not_doc_only(tmp_path, stub, extra):
    stub["view"] = view(files=HUB + (extra,), subjects=("no bead here",))
    with pytest.raises(mc.Refused, match="no opensrm-<id>"):
        mc.judge(tmp_path, REPO, "7", BOUND)


def test_a_docs_site_asset_list_that_is_truncated_is_not_doc_only(tmp_path, stub):
    stub["view"] = view(files=HUB, changed=len(HUB) + 1, subjects=("no bead here",))
    with pytest.raises(mc.Refused, match="no opensrm-<id>"):
        mc.judge(tmp_path, REPO, "7", BOUND)


@pytest.mark.parametrize("previous,exempt", [("scripts/render.py", False),
                                             ("demo/index.html", False),
                                             ("docs-site/old.html", True)],
                         ids=["from-py", "from-html-outside", "from-docs-site-html"])
def test_a_rename_into_docs_site_is_doc_only_only_from_a_doc(tmp_path, stub, previous, exempt):
    stub["view"] = view(files=("docs-site/architecture/index.html",), subjects=("x",))
    stub["renamed_from"] = [previous]
    if exempt:
        assert "exempt: doc-only" in mc.judge(tmp_path, REPO, "7", BOUND)
    else:
        with pytest.raises(mc.Refused, match="no opensrm-<id>"):
            mc.judge(tmp_path, REPO, "7", BOUND)


# --------------------------------- parse false positives [opensrm-6kqs.18]
#
# Bash's own grammar (bash(1), REDIRECTION and Here Documents) fixes every
# shape here: a heredoc body is data, not commands, up to a line holding only
# its delimiter (leading tabs stripped for <<-); a redirection is an optional
# fd number, an operator (<, >, >>, &>, >&, <&, <<<) and a target word, or
# &N / &- right after >& / <&. The two refusals that prompted the bead, a
# heredoc with an apostrophe in its body and "2>&1" after a merge, are the
# first cases.

HEREDOC_APOSTROPHE = ("cat >> plan.md <<'EOF'\n"
                      "the merge hook's fallback; gh is not run here\n"
                      "EOF\n"
                      "echo done")


def test_an_unparseable_heredoc_that_mentions_gh_and_merge_is_allowed():
    assert mc.merges_in(HEREDOC_APOSTROPHE) == []


def test_a_heredoc_body_line_that_reads_like_a_merge_is_not_one():
    cmd = "cat > notes.md <<EOF\ngh pr merge 5 -R a/b --merge\nEOF"
    assert mc.merges_in(cmd) == []


def test_a_merge_after_a_heredoc_is_still_seen():
    cmd = "cat > x <<'EOF'\nit's text\nEOF\ngh pr merge 5 -R a/b"
    assert mc.merges_in(cmd) == [["5", "-R", "a/b"]]


def test_a_dash_heredoc_ends_at_a_tab_indented_delimiter():
    cmd = "cat <<-END\n\tit's text\n\tEND\ngh pr merge 6 -R a/b"
    assert mc.merges_in(cmd) == [["6", "-R", "a/b"]]


def test_a_here_string_is_not_a_heredoc():
    cmd = "grep x <<< 'abc'\ngh pr merge 7 -R a/b"
    assert mc.merges_in(cmd) == [["7", "-R", "a/b"]]


@pytest.mark.parametrize("command", [
    "gh pr merge 208 -R a/b --merge 2>&1",
    "gh pr merge 208 -R a/b --merge 2>&1 | tail -2",
    "gh pr merge 208 -R a/b >/dev/null 2>&1",
    "gh pr merge 208 -R a/b > out.txt",
    "gh pr merge 208 -R a/b &> log",
    "gh pr merge 208 -R a/b 2> err.txt",
    "gh pr merge 208 -R a/b >> log 2>&-",
    "gh pr merge 208 < /dev/null -R a/b",
], ids=["2>&1", "2>&1-pipe", "devnull", "stdout-file", "both", "stderr-file",
        "append-close", "stdin"])
def test_redirections_are_not_arguments(command):
    args = ["208", "-R", "a/b"] + (["--merge"] if "--merge" in command else [])
    assert mc.merges_in(command) == [args]


def test_a_quoted_redirection_stays_an_argument():
    """Inside quotes, > is text: a --body value keeps it."""
    assert mc.merges_in('gh pr merge 5 -R a/b --body "x > y"') == \
        [["5", "-R", "a/b", "--body", "x > y"]]


def test_a_pr_number_before_a_spaced_redirect_is_kept():
    """A digit word is an fd number only when the operator touches it."""
    assert mc.merges_in("gh pr merge 208 > out") == [["208"]]


def test_an_unparseable_command_with_the_merge_words_is_still_refused():
    with pytest.raises(mc.Refused, match="cannot parse"):
        mc.merges_in("gh pr merge 5 -R a/b --body \"it's")


@pytest.mark.parametrize("command", [
    'echo "the gh tool can merge; it' + "'s fine",
    "echo 'merge it' \"and gh",
], ids=["gh-and-merge-in-prose", "split-words"])
def test_an_unparseable_command_without_the_merge_words_is_allowed(command):
    assert mc.merges_in(command) == []


def test_the_hook_allows_the_heredoc_that_prompted_the_bead(tmp_path, stub):
    assert mc.hook(tmp_path, payload(HEREDOC_APOSTROPHE)) == 0
    assert stub["calls"] == []


# --------------------------------- correctness pass findings [6kqs.18]


@pytest.mark.parametrize("command", [
    "n=$((1<<2))\ngh pr merge 5 -R o/r",
    'git commit -m "shift x<<y"\ngh pr merge 5 -R o/r',
    "echo 'a<<b'\ngh pr merge 5 -R o/r",
    "((x<<=1))\ngh pr merge 5 -R o/r",
], ids=["arithmetic", "double-quoted", "single-quoted", "arith-command"])
def test_a_shift_or_quoted_double_angle_hides_no_later_merge(command):
    """A << that is no heredoc operator opens no body: a merge after it is seen."""
    assert mc.merges_in(command) == [["5", "-R", "o/r"]]


def test_an_unclosed_heredoc_body_is_kept():
    """A body that never reaches its delimiter was no heredoc: nothing is hidden."""
    assert mc.merges_in("cat <<EOF\ngh pr merge 5 -R o/r") == [["5", "-R", "o/r"]]


def test_a_closed_heredoc_still_hides_its_body_after_an_arithmetic_shift():
    cmd = "n=$((1<<2)); cat <<EOF\ngh pr merge 9 -R o/r\nEOF\ngh pr merge 5 -R o/r"
    assert mc.merges_in(cmd) == [["5", "-R", "o/r"]]


@pytest.mark.parametrize("command", [
    "\"gh\" pr merge 5 -R o/r\necho it's",
    "gh 'pr' \"merge\" 5 -R o/r\necho it's",
], ids=["quoted-gh", "quoted-pr-merge"])
def test_an_unparseable_command_with_quoted_merge_words_is_refused(command):
    with pytest.raises(mc.Refused, match="cannot parse"):
        mc.merges_in(command)


def test_a_file_target_after_dup_operator_is_not_an_argument():
    assert mc.merges_in("gh pr merge 5 -R o/r >&log") == [["5", "-R", "o/r"]]
    assert mc.merges_in("gh pr merge 5 -R o/r >& log") == [["5", "-R", "o/r"]]



@pytest.mark.parametrize("command", [
    'echo "a\nx <<EOF"\ngh pr merge 5 -R o/r\nEOF',
    "# see x <<EOF\ngh pr merge 5 -R o/r\nEOF",
    "echo hi # x <<EOF\ngh pr merge 5 -R o/r\nEOF",
], ids=["multi-line-quote", "comment-line", "trailing-comment"])
def test_a_double_angle_in_a_multi_line_quote_or_a_comment_opens_no_body(command):
    """Correctness verify (6kqs.18): quote state spans lines; a comment is text."""
    assert ["5", "-R", "o/r"] in mc.merges_in(command)


def test_a_hash_inside_a_word_is_not_a_comment():
    cmd = "cat a#b <<EOF\ngh pr merge 9 -R o/r\nEOF\ngh pr merge 5 -R o/r"
    assert mc.merges_in(cmd) == [["5", "-R", "o/r"]]


@pytest.mark.parametrize("command", ["gh pr merge 5 -R o/r >&2x", "gh pr merge 5 -R o/r >&2",
                                     "gh pr merge 5 -R o/r 2>&-", "gh pr merge 5 -R o/r 1>&2-"],
                         ids=["file-2x", "dup-2", "close", "move-2"])
def test_a_dup_target_is_a_number_or_dash_or_else_a_file(command):
    assert mc.merges_in(command) == [["5", "-R", "o/r"]]



# Edge-cases pass findings (6kqs.18), each checked against bash itself.
@pytest.mark.parametrize("command", [
    "echo \\<<EOF\ngh pr merge 5 -R o/r\nEOF",
    "echo $'a\\'b <<EOF'\ngh pr merge 5 -R o/r\nEOF",
], ids=["escaped-angle", "ansi-c-quote"])
def test_an_escaped_or_ansi_c_quoted_double_angle_hides_no_later_merge(command):
    """Seen, or refused because shlex cannot read $'...': never allowed unseen."""
    try:
        assert ["5", "-R", "o/r"] in mc.merges_in(command)
    except mc.Refused as exc:
        assert "cannot parse" in str(exc)


def test_a_real_heredoc_after_an_ansi_c_string_still_hides_its_body():
    cmd = "echo $'ab'; cat <<EOF\ngh pr merge 9 -R o/r\nEOF\ngh pr merge 5 -R o/r"
    assert mc.merges_in(cmd) == [["5", "-R", "o/r"]]


def test_an_unterminated_quote_in_a_target_swallows_no_later_merge():
    """Seen or refused; before the fix the target ran to the end and hid it."""
    cmd = "cat <<\"EOF\ngh pr merge 5 -R o/r"
    try:
        assert mc.merges_in(cmd) == [["5", "-R", "o/r"]]
    except mc.Refused as exc:
        assert "cannot parse" in str(exc)


def test_a_redirection_target_with_an_escaped_space_is_one_word():
    assert mc.merges_in("gh pr merge 5 -R o/r > a\\ b") == [["5", "-R", "o/r"]]



# ----------------------------- provenance pass findings [6kqs.18]
#
# Each fixture is a bash(1) shape (REDIRECTION, Here Documents, QUOTING) that
# tells a surviving mutant from the code: what bash would run, the check sees.


def test_the_fallback_reads_the_command_with_its_redirections_removed():
    """gh 2>/dev/null pr merge runs gh pr merge; unparseable, it is refused."""
    with pytest.raises(mc.Refused, match="cannot parse"):
        mc.merges_in("gh 2>/dev/null pr merge 5 it's")


@pytest.mark.parametrize("command", ["gh pr merge 5 >&2 -R o/r",
                                     "gh pr merge 5 2>&1 -R o/r",
                                     "gh pr merge 5 1>&- -R o/r"],
                         ids=["dup-2", "dup-2-to-1", "close-1"])
def test_a_dup_redirection_mid_command_takes_only_its_fd(command):
    assert mc.merges_in(command) == [["5", "-R", "o/r"]]


def test_digits_ending_a_word_are_not_an_fd_number():
    """bash(1): the fd number is a word of its own; o/r2>&1 is the word o/r2."""
    assert mc.merges_in("gh pr merge 5 -R o/r2>&1") == [["5", "-R", "o/r2"]]


def test_a_here_string_word_on_a_later_line_closes_no_body():
    cmd = "cat <<< abc\ngh pr merge 7 -R a/b\nabc"
    assert mc.merges_in(cmd) == [["7", "-R", "a/b"]]


@pytest.mark.parametrize("command", ['gh pr merge 5 -R o/r > "a b"',
                                     "gh pr merge 5 -R o/r > 'a b'",
                                     'gh pr merge 5 -R o/r 2>"x y"'],
                         ids=["double", "single", "touching"])
def test_a_quoted_redirection_target_is_one_word(command):
    assert mc.merges_in(command) == [["5", "-R", "o/r"]]


@pytest.mark.parametrize("command", ["sigh pr merge it's", "gh pr merged it's",
                                     "my-gh pr merge it's"],
                         ids=["sigh", "merged", "hyphen-gh"])
def test_the_fallback_needs_whole_words(command):
    assert mc.merges_in(command) == []


def test_two_heredocs_on_one_line_hide_both_bodies():
    cmd = ("cat <<A <<B\na\nA\ngh pr merge 9 -R o/r\nB\n"
           "gh pr merge 5 -R o/r")
    assert mc.merges_in(cmd) == [["5", "-R", "o/r"]]


def test_a_tab_indented_delimiter_closes_only_a_dash_heredoc():
    """Plain << needs the delimiter alone on its line; a tab before it is body."""
    cmd = "cat <<EOF\n\tEOF\ngh pr merge 9 -R o/r\nEOF\ngh pr merge 5 -R o/r"
    assert mc.merges_in(cmd) == [["5", "-R", "o/r"]]


def test_a_backslash_inside_single_quotes_escapes_nothing():
    """'a\\' is a complete string, so the << after it is a real heredoc."""
    cmd = "echo 'a\\'<<EOF\ngh pr merge 9 -R o/r\nEOF\ngh pr merge 5 -R o/r"
    assert mc.merges_in(cmd) == [["5", "-R", "o/r"]]


@pytest.mark.parametrize("command,expected", [
    ("gh pr merge 5 -R o/r --body \\>x", ["5", "-R", "o/r", "--body", ">x"]),
    ('gh pr merge 5 -R o/r --body "a\\" > b"', ["5", "-R", "o/r", "--body", 'a" > b']),
], ids=["escaped-angle", "escaped-quote-in-double"])
def test_an_escaped_or_quoted_angle_is_text_not_a_redirection(command, expected):
    assert mc.merges_in(command) == [expected]


def test_an_angle_inside_ansi_c_quotes_is_text_and_the_merge_is_read():
    """$'a\\' > b' is one string in bash (QUOTING, ANSI-C): its \\' is a quote
    and its > is text. shlex could not read $'...', so the merge used to fail
    closed; the shared scanner reads it (opensrm-o930)."""
    cmd = "gh pr merge 5 -R o/r --body $'a\\' > b'"
    assert mc.merges_in(cmd) == [["5", "-R", "o/r", "--body", "a' > b"]]


# ------------------------------------------------ shared scanner [o930]
#
# Each command below was read differently by the merge check's old shlex
# tokenizer and r5_state's scanner; the shell_scan reading is bash(1)'s.


@pytest.mark.parametrize("command", ['echo "$(gh pr merge 5 -R o/r)"',
                                     'echo "`gh pr merge 5 -R o/r`"',
                                     'x="a $(echo "$(gh pr merge 5 -R o/r)")"'],
                         ids=["dollar-paren-in-quotes", "backticks-in-quotes", "nested"])
def test_a_merge_in_a_quoted_substitution_is_seen(command):
    """bash(1), Command Substitution: a quoted $(...) still runs its body.
    shlex kept the quoted word whole, so this merge went unjudged."""
    assert mc.merges_in(command) == [["5", "-R", "o/r"]]


@pytest.mark.parametrize("operator", ["&>", "&>>", "&> ", "&>> "],
                         ids=["both", "both-append", "both-spaced", "both-append-spaced"])
def test_arguments_after_a_both_streams_redirection_are_still_the_merges(operator):
    """bash(1), REDIRECTION: &>word and &>>word redirect stdout and stderr;
    the words after the target are still gh's (correctness, opensrm-o930).
    Read as a command separator, the --auto after it went unseen."""
    args = mc.merges_in(f"gh pr merge 5 -R o/r --match-head-commit abc {operator}log --auto")
    assert args == [["5", "-R", "o/r", "--match-head-commit", "abc", "--auto"]]
    assert mc.binding_of(args[0]) == (True, "abc")


@pytest.mark.parametrize("substitution", ["$(echo x)", "<(echo x)", ">(cat)", "$((1+2))",
                                          "a$(echo x)b"],
                         ids=["command", "process-in", "process-out", "arithmetic", "mid-word"])
def test_arguments_after_an_unquoted_substitution_are_still_the_merges(substitution):
    """bash(1), Command and Process Substitution: the substitution is part of
    its word, and the words after it are still gh's (edge cases, opensrm-o930):
    f --body $(echo x) --auto runs f with [--body][x][--auto]."""
    cmd = f"gh pr merge 5 -R o/r --match-head-commit abc --body {substitution} --auto"
    (args,) = mc.merges_in(cmd)
    assert args[-1] == "--auto"
    assert mc.binding_of(args) == (True, "abc")


def test_a_hash_right_after_a_substitution_is_no_comment():
    """bash(1): $(true)# is one word, '#'; the next command still runs."""
    assert mc.merges_in("echo $(true)#; gh pr merge 5 -R o/r --auto") == \
        [["5", "-R", "o/r", "--auto"]]


def test_a_trailing_comment_is_not_arguments():
    """bash(1), COMMENTS: # at a word's start runs to the line's end."""
    assert mc.merges_in("gh pr merge 5 -R o/r # then tidy up") == [["5", "-R", "o/r"]]
    assert mc.merges_in("# gh pr merge 5 -R o/r") == []


def test_a_hash_inside_a_word_is_an_argument():
    assert mc.merges_in("gh pr merge 5 -R o/r --body a#b") == \
        [["5", "-R", "o/r", "--body", "a#b"]]


def test_an_unclosed_quote_holding_the_merge_words_is_still_refused():
    """The text as written: an unclosed string that holds gh pr merge in a
    row may be one the shell reads otherwise, so it is not judged allowed."""
    with pytest.raises(mc.Refused, match="cannot parse"):
        mc.merges_in('echo "gh pr merge 5 -R o/r')



def test_a_backslash_inside_single_quotes_does_not_hide_a_redirection():
    """bash(1) QUOTING: no backslash escapes inside '...', so 'a\\' closes the
    string and the > after it is a redirection, stripped."""
    assert mc.merges_in("gh pr merge 5 -R o/r --body 'a\\' > b") == \
        [["5", "-R", "o/r", "--body", "a\\"]]


# ------------------------------------------- archive-format bootstrap (pu5l)
#
# opensrm-pu5l: the hook judges with main's r5_record.py, so a PR that changes
# the archive format has its own gate record refused by main's builder
# (nthlayer#246: "record_refused: bad_preflight_event"). Rob's ruling
# 2026-12-01, option (b): still refused, but the refusal names the case.
# The fixture is that failure's shape: a round0_completed event in a format
# main does not know. r5_record's _preflight_round reads exactly one of
# "steps" (v1.16) or "results" (before 6kqs.20); a later format carrying a
# new key in their place is "carries neither", bad_preflight_event.
READER = "scripts/r5_record.py"


def future_format_archive(root: Path, name: str = "r5-state-fx.1-completed.json") -> Path:
    path = archive(root, name)
    rec = json.loads(path.read_text())
    rec["audit_trail"].insert(0, {"ts": "2026-11-14T10:05:00+00:00",
                                  "event": "round0_completed", "probes": []})
    path.write_text(json.dumps(rec))
    return path


def test_the_future_format_fixture_is_refused_by_main_s_builder(tmp_path):
    """The fixture must be what main cannot read, or every test below
    passes for the wrong reason."""
    rec = json.loads(future_format_archive(tmp_path).read_text())
    result = mc.r5_record.check(rec, TREE)
    assert (result["ok"], result["reason"]) == (False, "record_refused")
    assert "bad_preflight_event" in result["detail"]


@pytest.mark.parametrize("reader", [READER, "scripts/r5_findings.py"])
def test_a_pr_changing_the_reader_whose_record_main_refuses_names_the_bootstrap(
        tmp_path, stub, reader):
    """r5_findings.py counts: r5_record builds with its LENSES and schema_lens."""
    future_format_archive(tmp_path)
    stub["view"] = view(files=(reader, "test/test_r5_record.py"))
    with pytest.raises(mc.Refused) as caught:
        mc.judge(tmp_path, REPO, "7", BOUND)
    assert caught.value.bootstrap == "changes"
    assert "record_refused" in str(caught.value) and "opensrm-pu5l" in str(caught.value)


def test_a_covered_bead_s_unreadable_record_is_not_the_bootstrap(tmp_path, stub):
    """fx.1's plain record is in a future format main refuses, but its second
    archive is CLEAN for the tree: the refusal is fx.2's, which has no archive,
    and the bootstrap note must not blame a record format."""
    future_format_archive(tmp_path)
    archive(tmp_path, "r5-state-fx.1-frontdoor-completed.json")
    stub["view"] = view(files=(READER,), subjects=TWO_BEADS)
    with pytest.raises(mc.Refused) as caught:
        mc.judge(tmp_path, REPO, "7", BOUND)
    assert caught.value.bootstrap is None
    assert "opensrm-fx.2: no archive" in str(caught.value)
    assert "record_refused" not in str(caught.value)


def test_a_truncated_file_list_may_hide_the_reader(tmp_path, stub):
    """gh lists at most 100 files; past that the reader may be among the rest."""
    future_format_archive(tmp_path)
    stub["view"] = view(files=("scripts/x.py",), changed=150)
    with pytest.raises(mc.Refused) as caught:
        mc.judge(tmp_path, REPO, "7", BOUND)
    assert caught.value.bootstrap == "may change"


def test_a_refused_record_with_the_reader_untouched_is_not_the_bootstrap(tmp_path, stub):
    """Main's reader is the PR's reader here: an unreadable record is broken."""
    future_format_archive(tmp_path)
    with pytest.raises(mc.Refused) as caught:
        mc.judge(tmp_path, REPO, "7", BOUND)
    assert caught.value.bootstrap is None
    assert "record_refused" in str(caught.value)


@pytest.mark.parametrize("state,tree,why", [
    ("ESCALATED", TREE, "not_clean"),
    ("CLEAN", OTHER_TREE, "tree_mismatch"),
], ids=["not-clean", "tree-mismatch"])
def test_a_record_main_can_read_is_never_the_bootstrap(tmp_path, stub, state, tree, why):
    """A verdict main reads is judged as read: the PR's format explains nothing."""
    archive(tmp_path, "r5-state-fx.1-completed.json", state=state, tree=tree)
    stub["view"] = view(files=(READER,))
    with pytest.raises(mc.Refused) as caught:
        mc.judge(tmp_path, REPO, "7", BOUND)
    assert caught.value.bootstrap is None
    assert why in str(caught.value)


def test_no_archive_is_never_the_bootstrap(tmp_path, stub):
    stub["view"] = view(files=(READER,))
    with pytest.raises(mc.Refused) as caught:
        mc.judge(tmp_path, REPO, "7", BOUND)
    assert caught.value.bootstrap is None


def test_the_reader_path_in_another_repo_is_not_the_front_door_s_reader(
        tmp_path, stub, monkeypatch):
    """Only the front door's scripts are the reader the hook runs."""
    other = "rsionnach/nthlayer-common"
    future_format_archive(tmp_path)
    stub["view"] = view(files=(READER,))
    inner = mc.gh  # the stub answers for REPO's paths
    monkeypatch.setattr(mc, "gh", lambda args: inner([a.replace(other, REPO) for a in args]))
    with pytest.raises(mc.Refused) as caught:
        mc.judge(tmp_path, other, "7", BOUND)
    assert caught.value.bootstrap is None


def test_the_bootstrap_still_exits_2_through_the_hook(tmp_path, stub, capsys):
    """Named, not let through: head code never judges (Rob, 2026-12-01)."""
    future_format_archive(tmp_path)
    stub["view"] = view(files=(READER,))
    assert mc.hook(tmp_path, payload(f"gh pr merge 7 -R {REPO} --match-head-commit {HEAD}")) == 2
    assert "opensrm-pu5l" in capsys.readouterr().err


# ------------------------------------------------------------ grouped gate
# opensrm-thm6.4, grouped-gate.md item 8: "one CLEAN archive for its head tree,
# in its repository, covers every bead id in its commit subjects (members,
# dropped members and the batch itself)". The batch archive is named for the
# batch bead (item 1), and its record carries members and dropped (thm6.3).

BATCH = "opensrm-fx"
GROUPED = ("feat: first change [opensrm-fx.1]", "fix: second change [opensrm-fx.2]",
           "r5(correctness): 1 finding \u00b7 opensrm-fx")


def batch(root, name="r5-state-fx-completed.json", members=("opensrm-fx.1", "opensrm-fx.2"),
          **kw) -> Path:
    return archive(root, name, bead=BATCH, members=list(members), **kw)


def test_one_batch_archive_covers_its_members_and_itself(tmp_path, stub):
    stub["view"] = view(subjects=GROUPED)
    batch(tmp_path)
    out = mc.judge(tmp_path, REPO, "7", BOUND)
    assert "from batch opensrm-fx (r5-state-fx-completed.json)" in out
    assert "opensrm-fx.1, opensrm-fx.2, opensrm-fx" in out


def test_a_batch_is_found_when_no_subject_names_it(tmp_path, stub):
    """A gate with no findings makes no r5 commit naming the batch: found by
    scan, not by name."""
    stub["view"] = view(subjects=GROUPED[:2])
    batch(tmp_path, name="r5-state-anything-completed.json")
    assert "from batch opensrm-fx" in mc.judge(tmp_path, REPO, "7", BOUND)


def test_a_bead_outside_the_batch_refuses(tmp_path, stub):
    stub["view"] = view(subjects=GROUPED + ("fix: stray [opensrm-zz.9]",))
    batch(tmp_path)
    with pytest.raises(mc.Refused, match=r"not gated for this tree: .*opensrm-zz\.9") as e:
        mc.judge(tmp_path, REPO, "7", BOUND)
    assert "batch opensrm-fx does not cover opensrm-zz.9" in str(e.value)


def test_a_dropped_member_s_revert_is_covered(tmp_path, stub):
    stub["view"] = view(subjects=GROUPED + ('Revert "feat: third [opensrm-fx.3]"',))
    batch(tmp_path, members=("opensrm-fx.1", "opensrm-fx.2", "opensrm-fx.3"),
          dropped=("opensrm-fx.3",))
    assert "from batch opensrm-fx" in mc.judge(tmp_path, REPO, "7", BOUND)


def test_of_two_batch_archives_the_clean_one_covers(tmp_path, stub):
    stub["view"] = view(subjects=GROUPED)
    batch(tmp_path, name="r5-state-fx-completed.json", state="ESCALATED")
    batch(tmp_path, name="r5-state-fx-nthlayer-completed.json")
    assert "(r5-state-fx-nthlayer-completed.json)" in mc.judge(tmp_path, REPO, "7", BOUND)


def test_two_batch_archives_neither_clean_for_the_tree_refuses(tmp_path, stub):
    stub["view"] = view(subjects=GROUPED)
    batch(tmp_path, name="r5-state-fx-completed.json", state="ESCALATED")
    batch(tmp_path, name="r5-state-fx-nthlayer-completed.json", tree="cd" * 20)
    with pytest.raises(mc.Refused) as e:
        mc.judge(tmp_path, REPO, "7", BOUND)
    msg = str(e.value)
    assert "r5-state-fx-completed.json: batch opensrm-fx: not_clean" in msg
    assert "r5-state-fx-nthlayer-completed.json: batch opensrm-fx: tree_mismatch" in msg


def test_a_batch_gated_in_another_repo_refuses(tmp_path, stub):
    stub["view"] = view(subjects=GROUPED[:2])
    batch(tmp_path, repo="nthlayer-common")
    with pytest.raises(mc.Refused, match="batch opensrm-fx gated repo nthlayer-common, not nthlayer"):
        mc.judge(tmp_path, REPO, "7", BOUND)


def test_a_batch_never_tops_up_per_bead_verdicts(tmp_path, stub):
    """fx.1 gated alone, fx.2 in a batch without fx.1: neither covers the PR."""
    stub["view"] = view(subjects=GROUPED[:2])
    archive(tmp_path, "r5-state-fx.1-completed.json")
    batch(tmp_path, members=("opensrm-fx.2", "opensrm-fx.3"))
    with pytest.raises(mc.Refused, match=r"not gated for this tree: opensrm-fx\.2 "
                                         r"\(gated: opensrm-fx\.1\)") as e:
        mc.judge(tmp_path, REPO, "7", BOUND)
    assert "batch opensrm-fx does not cover opensrm-fx.1" in str(e.value)


def test_a_batch_naming_none_of_the_beads_is_not_a_reason(tmp_path, stub):
    archive(tmp_path, "r5-state-fx.1-completed.json", state="ESCALATED")
    archive(tmp_path, "r5-state-yy-completed.json", bead="opensrm-yy",
            members=["opensrm-yy.1", "opensrm-yy.2"])
    with pytest.raises(mc.Refused) as e:
        mc.judge(tmp_path, REPO, "7", BOUND)
    assert "opensrm-yy" not in str(e.value)


def test_a_batch_main_refuses_names_the_bootstrap(tmp_path, stub):
    """A batch record main's builder refuses (here a duplicate member) is
    unreadable, so a PR changing the readers gets the hand-merge note."""
    stub["view"] = view(files=("scripts/r5_record.py",), subjects=GROUPED[:2])
    batch(tmp_path, members=("opensrm-fx.1", "opensrm-fx.1", "opensrm-fx.2"))
    with pytest.raises(mc.Refused) as e:
        mc.judge(tmp_path, REPO, "7", BOUND)
    assert "r5-state-fx-completed.json: batch record_refused: bad_batch_event" in str(e.value)
    assert e.value.bootstrap == "changes"


def test_an_unreadable_archive_does_not_stop_the_scan(tmp_path, stub):
    """One corrupt archive anywhere in .claude/ must not crash the check for
    every PR: the batch that covers this one still allows it."""
    stub["view"] = view(subjects=GROUPED)
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "r5-state-zz-completed.json").write_text("{not json")
    batch(tmp_path)
    assert "from batch opensrm-fx" in mc.judge(tmp_path, REPO, "7", BOUND)


def test_a_refused_batch_naming_none_of_the_beads_is_ignored(tmp_path, stub):
    """An unrelated broken batch adds no reason and no hand-merge note."""
    stub["view"] = view(files=("scripts/r5_record.py",))
    archive(tmp_path, "r5-state-yy-completed.json", bead="opensrm-yy",
            members=["opensrm-yy.1", "opensrm-yy.1"])
    with pytest.raises(mc.Refused) as e:
        mc.judge(tmp_path, REPO, "7", BOUND)
    assert "opensrm-yy" not in str(e.value) and e.value.bootstrap is None


def test_a_refused_batch_with_a_malformed_target_is_a_reason_not_a_crash(tmp_path, stub):
    stub["view"] = view(subjects=GROUPED[:2])
    path = batch(tmp_path, members=("opensrm-fx.1", "opensrm-fx.1"))
    rec = json.loads(path.read_text())
    path.write_text(json.dumps(dict(rec, target_bead=[BATCH])))
    with pytest.raises(mc.Refused, match="r5-state-fx-completed.json: batch record_refused"):
        mc.judge(tmp_path, REPO, "7", BOUND)


@pytest.mark.parametrize("members", ["opensrm-fx.1", 5, {"opensrm-fx.1": 1}])
def test_a_refused_batch_named_only_by_its_batch_bead_is_a_reason(tmp_path, stub, members):
    """A PR whose subjects name only the batch (an r5 fix commit) still hears
    why its batch's record was refused, and gets the hand-merge note, whatever
    malformed value the declared members hold (a string, a non-iterable, a
    mapping: thm6.3's builder refuses each)."""
    stub["view"] = view(files=("scripts/r5_record.py",), subjects=GROUPED[2:])
    path = batch(tmp_path)
    rec = json.loads(path.read_text())
    rec["audit_trail"][0]["members"] = members
    path.write_text(json.dumps(rec))
    with pytest.raises(mc.Refused, match="r5-state-fx-completed.json: batch record_refused") as e:
        mc.judge(tmp_path, REPO, "7", BOUND)
    assert e.value.bootstrap == "changes"


# ------------------------------------------------------------- merge queue
# opensrm-d7ky.8: the branch merged main after its gate, so its head tree is
# not the verdict's; a merge_verified record for that head covers it.

STEP = {"name": "pytest", "argv": ["pytest"], "exit": 0, "duration_s": 1.0,
        "output_tail": "ok", "output_bytes": 2}


VERIFIED_MAIN = "f" * 40


def merge_verified(root: Path, *, bead="opensrm-fx.1", head=HEAD, head_tree=OTHER_TREE,
                   gated_tree=TREE, identical=True, exits=(0,), repo="nthlayer", **extra) -> Path:
    rec = {"event": "merge_verified", "bead": bead, "repo": repo, "head_sha": head,
           "head_tree": head_tree, "gated_tree": gated_tree, "gated_head": "e" * 40,
           "main": VERIFIED_MAIN, "old_base": "1" * 40,
           "comparison": {"identical": identical},
           "steps": [dict(STEP, name=f"s{i}", exit=e) for i, e in enumerate(exits)]}
    rec.update(extra)
    path = root / ".claude" / "r5-merge-verified" / bead / f"{head}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rec))
    return path


def test_a_merge_verified_head_allows_a_verdict_on_the_gated_tree(tmp_path, stub):
    archive(tmp_path, "r5-state-fx.1-completed.json")
    merge_verified(tmp_path)
    stub["tree"] = OTHER_TREE
    assert "merged with main" in mc.judge(tmp_path, REPO, "7", BOUND)
    assert ["api", f"repos/{REPO}/compare/main...{HEAD}", "--jq", ".status"] in stub["calls"]


@pytest.mark.parametrize("status", ["identical", "ahead"])
def test_main_still_an_ancestor_allows(tmp_path, stub, status):
    archive(tmp_path, "r5-state-fx.1-completed.json")
    merge_verified(tmp_path)
    stub["tree"], stub["compare"] = OTHER_TREE, status
    assert "merged with main" in mc.judge(tmp_path, REPO, "7", BOUND)


@pytest.mark.parametrize("status", ["behind", "diverged"])
def test_main_moved_after_the_merge_refuses(tmp_path, stub, status):
    archive(tmp_path, "r5-state-fx.1-completed.json")
    merge_verified(tmp_path)
    stub["tree"], stub["compare"] = OTHER_TREE, status
    with pytest.raises(mc.Refused, match="moved since the merge was verified"):
        mc.judge(tmp_path, REPO, "7", BOUND)


@pytest.mark.parametrize("status", ["behind", "diverged"])
def test_a_verified_main_that_is_not_on_the_base_refuses(tmp_path, stub, status):
    # verify run with --main at a commit nobody reviewed on top of main: the
    # updated diff left that commit's change out (security review)
    archive(tmp_path, "r5-state-fx.1-completed.json")
    merge_verified(tmp_path)
    stub["tree"], stub["main_on_base"] = OTHER_TREE, status
    with pytest.raises(mc.Refused, match="is not on main"):
        mc.judge(tmp_path, REPO, "7", BOUND)


@pytest.mark.parametrize("change, match", [
    ({"main": "f" * 12}, "not a full SHA"),
    ({"exits": (0, 1)}, "red"),
    ({"exits": ()}, "round 0"),
    ({"identical": False}, "identical comparison"),
    ({"gated_tree": "ef" * 20}, "gated_tree"),
    ({"head_tree": "aa" * 20}, "head_tree"),
    ({"repo": "nthlayer-common"}, "repo"),
    ({"event": "something_else"}, "event"),
])
def test_a_merge_verified_record_that_does_not_hold_refuses(tmp_path, stub, change, match):
    archive(tmp_path, "r5-state-fx.1-completed.json")
    merge_verified(tmp_path, **change)
    stub["tree"] = OTHER_TREE
    with pytest.raises(mc.Refused, match=match):
        mc.judge(tmp_path, REPO, "7", BOUND)


def test_no_merge_verified_still_refuses_a_commit_after_the_gate(tmp_path, stub):
    archive(tmp_path, "r5-state-fx.1-completed.json")
    stub["tree"] = OTHER_TREE
    with pytest.raises(mc.Refused, match="no merge_verified"):
        mc.judge(tmp_path, REPO, "7", BOUND)
    assert not any(c[1].startswith(f"repos/{REPO}/compare/") for c in stub["calls"]
                   if c[0] == "api")


def test_a_merge_verified_record_for_another_head_does_not_count(tmp_path, stub):
    archive(tmp_path, "r5-state-fx.1-completed.json")
    merge_verified(tmp_path, head="9" * 40)
    stub["tree"] = OTHER_TREE
    with pytest.raises(mc.Refused, match="no merge_verified"):
        mc.judge(tmp_path, REPO, "7", BOUND)


@pytest.mark.parametrize("state", ["ESCALATED", "BUDGET"])
def test_a_not_clean_verdict_is_never_rescued_by_merge_verified(tmp_path, stub, state):
    # a verdict state r5_record builds (spec section 6) that is not CLEAN,
    # with a tree, so the refusal is not_clean and not a tree mismatch
    archive(tmp_path, "r5-state-fx.1-completed.json", state=state)
    merge_verified(tmp_path)
    stub["tree"] = OTHER_TREE
    with pytest.raises(mc.Refused, match="not_clean"):
        mc.judge(tmp_path, REPO, "7", BOUND)
    # only a tree_mismatch on a CLEAN verdict looks for merge_verified at all
    assert not any(c[0] == "api" and c[1].startswith(f"repos/{REPO}/compare/")
                   for c in stub["calls"])


def test_a_batch_verdict_merged_with_main_covers_its_members(tmp_path, stub):
    archive(tmp_path, "r5-state-fx-completed.json", bead="opensrm-fx", members=["opensrm-fx.1"])
    merge_verified(tmp_path, bead="opensrm-fx")
    stub["tree"] = OTHER_TREE
    assert "merged with main" in mc.judge(tmp_path, REPO, "7", BOUND)


# ------------------------------------------- lock refreshes [opensrm-hecqw]
# docs/superpowers/decisions/consumer-lock-refresh.md: a consumer's weekly job
# keeps one PR on the branch lock-refresh that changes only uv.lock. It is
# judged by its files, since a fix pushed to the branch needs a gate. GitHub's
# "List pull requests files" gives each file a status: added, removed,
# modified, renamed, copied, changed, unchanged. nthlayer-bench#104, the first
# such PR, reads "modified uv.lock"; its subject names no bead.

LOCK_SUBJECT = "chore(deps): refresh uv.lock"


def _lock_pr(stub, files=("uv.lock",), statuses=("modified uv.lock",), subject=LOCK_SUBJECT,
             **kw):
    stub["view"] = view(files=files, subjects=(subject,), **kw)
    stub["statuses"] = list(statuses) if not isinstance(statuses, Exception) else statuses


@pytest.mark.parametrize("branch", ["lock-refresh", "any-other-branch"])
@pytest.mark.parametrize("subject", [LOCK_SUBJECT, "chore: refresh uv.lock (opensrm-hecqw)"])
def test_a_pr_that_only_modifies_uv_lock_is_exempt(tmp_path, stub, branch, subject):
    _lock_pr(stub, branch=branch, subject=subject)
    assert "exempt: lock refresh" in mc.judge(tmp_path, REPO, "7", BOUND)


@pytest.mark.parametrize("files,changed", [
    (("uv.lock", "pyproject.toml"), None),   # a floor bump
    (("uv.lock", "src/x.py"), None),         # a fix pushed to the branch
    (("uv.lock",), 2),                       # a truncated file list
    (("sub/uv.lock",), None), (("uv.lock.py",), None), (("poetry.lock",), None),
])
def test_a_lock_refresh_branch_with_anything_else_needs_a_gate(tmp_path, stub, files, changed):
    _lock_pr(stub, files=files, changed=changed, branch="lock-refresh",
             statuses=[f"modified {f}" for f in files])
    with pytest.raises(mc.Refused, match="no opensrm-<id>"):
        mc.judge(tmp_path, REPO, "7", BOUND)


@pytest.mark.parametrize("statuses", [
    ["added uv.lock"], ["removed uv.lock"], ["renamed uv.lock"], [],
    ["modified uv.lock", "modified src/x.py"],
])
def test_a_lock_not_simply_modified_is_not_a_refresh(tmp_path, stub, statuses):
    _lock_pr(stub, statuses=statuses)
    with pytest.raises(mc.Refused, match="no opensrm-<id>"):
        mc.judge(tmp_path, REPO, "7", BOUND)


def test_a_lock_refresh_whose_files_cannot_be_read_is_refused(tmp_path, stub):
    _lock_pr(stub, statuses=mc.GhError("gh api --paginate repos: exit 1"))
    with pytest.raises(mc.Refused, match="cannot read the files"):
        mc.judge(tmp_path, REPO, "7", BOUND)


@pytest.mark.parametrize("args,match", [
    ([], "bind the merge"),
    (["--match-head-commit", "9" * 40], "bind the merge"),
    ([*BOUND, "--auto"], "--auto merges whatever head"),
])
def test_a_lock_refresh_must_be_bound_to_the_head_judged(tmp_path, stub, args, match):
    _lock_pr(stub)
    with pytest.raises(mc.Refused, match=match):
        mc.judge(tmp_path, REPO, "7", args)


def test_the_status_filter_reads_githubs_file_list(tmp_path, monkeypatch):
    """The --jq program itself, run by gh's own jq dialect's reference (jq)."""
    seen = []
    monkeypatch.setattr(mc, "gh", lambda args: seen.append(args) or "modified uv.lock\n")
    facts = {"files": ["uv.lock"], "changed": 1}
    assert mc.lock_refresh(REPO, "7", facts) is True
    program = seen[0][seen[0].index("--jq") + 1]
    page = json.dumps([{"filename": "uv.lock", "status": "modified", "sha": "a" * 40},
                       {"filename": "b.py", "status": "renamed", "previous_filename": "a.py"}])
    out = subprocess.run(["jq", "-r", program], input=page, capture_output=True, text=True,
                         check=True).stdout
    assert out == "modified uv.lock\nrenamed b.py\n"


def test_a_dependabot_lock_bump_keeps_its_own_exemption(tmp_path, stub):
    """As nthlayer-common#257: both rules match it, and only a lock refresh
    needs its merge bound."""
    _lock_pr(stub, branch="dependabot/uv/pytest-9.0.2")
    assert "dependabot" in mc.judge(tmp_path, REPO, "7", [])

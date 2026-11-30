"""Tests for scripts/three_tier_refs.py (opensrm-1uth).

Sources for every input and expected value, never the script:

- Rob's ruling of 2026-11-29 on the bead: a ``main`` leg and a ``released``
  leg; "latest" is the newest published release, prereleases excluded; the
  released leg reports, per component, the tag, its commit and how many
  commits ``main`` is ahead of it; a ``refs`` override on workflow_dispatch.
- GitHub's REST shapes, as read with ``gh api`` on 2026-11-29:
  ``GET /repos/{o}/{r}/releases`` gives objects with ``tag_name``, ``draft``,
  ``prerelease``, ``published_at`` (ISO 8601, ``Z``; null for a draft); ``GET
  /repos/{o}/{r}/commits/{ref}`` gives ``sha``; ``GET
  /repos/{o}/{r}/compare/{base}...{head}`` gives ``ahead_by`` (commits head
  has that base lacks) and ``behind_by`` (the reverse). Real values
  then: nthlayer-common v5.13.1 (2026-11-29T08:34:42Z) over v5.13.0
  (2026-11-28T20:53:46Z); nthlayer-workers v4.4.0 with main 21 ahead, 0 behind.
- ``GET /repos/{o}/{r}/git/matching-refs/{tags|heads}/{name}`` gives a list
  of ``{"ref": "refs/tags/...", ...}`` matching by PREFIX (read 2026-11-29:
  ``tags/v4.3`` on nthlayer-workers lists ``refs/tags/v4.3.0``; an unknown
  name gives ``[]``).
- The CodeQL ruling of 2026-11-29: an override names an existing tag or
  branch of the component's own repo, never a SHA or a ``refs/`` path.
- GitHub Actions: ``$GITHUB_OUTPUT`` takes ``name=value`` lines;
  ``$GITHUB_STEP_SUMMARY`` takes Markdown, appended.

Run: uv run --no-project --with pytest pytest -q test/test_three_tier_refs.py
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "scripts" / "three_tier_refs.py"
_spec = importlib.util.spec_from_file_location("three_tier_refs", SCRIPT)
assert _spec is not None and _spec.loader is not None, SCRIPT
refs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(refs)

SHA_MAIN = {r: c * 40 for r, c in (("common", "a"), ("core", "b"), ("workers", "c"), ("bench", "d"))}
SHA_TAG = {r: c * 40 for r, c in (("common", "1"), ("core", "2"), ("workers", "3"), ("bench", "4"))}
TAGS = {"common": "v5.13.1", "core": "v4.0.12", "workers": "v4.4.0", "bench": "v1.7.19"}
AHEAD = {"common": 0, "core": 0, "workers": 21, "bench": 0}
BEHIND = {"common": 0, "core": 0, "workers": 0, "bench": 0}
# What each repo's matching-refs lists: its release tags plus v4.3.0 for
# workers (run 46273727570's override), and the branches main and feature/x_y.
REAL_TAGS = {**{n: [t] for n, t in TAGS.items()}, "workers": [TAGS["workers"], "v4.3.0"]}
REAL_HEADS = ["main", "feature/x_y"]
# A name that is both a tag and a branch, in one test only (monkeypatched).


def _release(tag, published, draft=False, prerelease=False):
    return {"tag_name": tag, "draft": draft, "prerelease": prerelease, "published_at": published}


def _api(releases=None, calls=None):
    """A gh stand-in answering the three endpoints the script uses."""
    releases = releases or {}

    def fake(path):
        if calls is not None:
            calls.append(path)
        repo, _, rest = path.partition("/nthlayer-")
        name, _, endpoint = rest.partition("/")
        if endpoint.startswith("git/matching-refs/"):
            kind, _, prefix = endpoint[len("git/matching-refs/"):].partition("/")
            names = REAL_TAGS[name] if kind == "tags" else REAL_HEADS
            return [{"ref": f"refs/{kind}/{n}"} for n in names if n.startswith(prefix)]
        if endpoint.startswith("releases"):
            return releases.get(name, [_release(TAGS[name], "2026-11-01T00:00:00Z")])
        if endpoint.startswith("commits/"):
            ref = endpoint.split("/", 1)[1]
            return {"sha": SHA_MAIN[name] if ref == "main" else SHA_TAG[name]}
        if endpoint.startswith("compare/"):
            base = endpoint.split("/", 1)[1].split("...")[0]
            on_main = base == SHA_MAIN[name]
            return {"ahead_by": 0 if on_main else AHEAD[name],
                    "behind_by": 0 if on_main else BEHIND[name]}
        raise AssertionError(f"unexpected gh api {path}")

    return fake


@pytest.fixture
def api(monkeypatch):
    def install(**kw):
        monkeypatch.setattr(refs, "gh", _api(**kw))
    install()
    return install


def _run(capsys, argv, env=None, monkeypatch=None):
    if env and monkeypatch:
        for k, v in env.items():
            monkeypatch.setenv(k, v)
    code = refs.main(argv)
    out, err = capsys.readouterr()
    return code, out, err


# --- the two legs -----------------------------------------------------------

def test_main_leg_checks_out_each_component_at_main(api, capsys):
    code, out, _ = _run(capsys, ["--leg", "main", "--components", "common,core,workers,bench"])
    assert code == 0
    assert out.splitlines() == [f"{n}={SHA_MAIN[n]}" for n in ("common", "core", "workers", "bench")]


def test_released_leg_checks_out_each_latest_release(api, capsys):
    code, out, _ = _run(capsys, ["--leg", "released", "--components", "common,core,workers"])
    assert code == 0
    assert out.splitlines() == [f"{n}={SHA_TAG[n]}" for n in ("common", "core", "workers")]


# --- "latest": newest published, prereleases and drafts excluded -------------

LATEST_CASES = [
    # (releases as the API lists them, the tag that must be chosen)
    ([_release("v5.13.1", "2026-11-29T08:34:42Z"), _release("v5.13.0", "2026-11-28T20:53:46Z")], "v5.13.1"),
    ([_release("v5.13.0", "2026-11-28T20:53:46Z"), _release("v5.13.1", "2026-11-29T08:34:42Z")], "v5.13.1"),
    ([_release("v6.0.0rc1", "2026-11-30T00:00:00Z", prerelease=True),
      _release("v5.13.1", "2026-11-29T08:34:42Z")], "v5.13.1"),
    ([_release("v5.14.0", None, draft=True),
      _release("v5.13.1", "2026-11-29T08:34:42Z")], "v5.13.1"),
    # Newest by publication, not by version: a backport published last wins.
    ([_release("v5.13.1", "2026-11-29T08:34:42Z"), _release("v4.9.9", "2026-11-29T09:00:00Z")], "v4.9.9"),
]


@pytest.mark.parametrize(("listed", "chosen"), LATEST_CASES)
def test_latest_is_the_newest_published_non_prerelease(listed, chosen, monkeypatch):
    assert len(LATEST_CASES) == 5
    monkeypatch.setattr(refs, "gh", lambda path: listed)
    assert refs.latest_release("rsionnach/nthlayer-common") == chosen


@pytest.mark.parametrize("listed", [
    [],
    [_release("v1.0.0rc1", "2026-11-01T00:00:00Z", prerelease=True)],
    [_release("v1.0.0", None, draft=True)],
])
def test_no_published_release_is_refused_not_defaulted(listed, api, capsys):
    api(releases={"core": listed})
    code, out, err = _run(capsys, ["--leg", "released", "--components", "core"])
    assert code == 2 and out == ""
    assert "no published release" in err


# --- the summary: tag, commit, main ahead by, and what a red leg means ----

def test_released_summary_names_tag_commit_and_main_ahead(api, capsys, monkeypatch, tmp_path):
    summary = tmp_path / "summary.md"
    summary.write_text("earlier step\n")
    code, _, _ = _run(capsys, ["--leg", "released", "--components", "common,workers"],
                      env={"GITHUB_STEP_SUMMARY": str(summary)}, monkeypatch=monkeypatch)
    assert code == 0
    text = summary.read_text()
    assert text.startswith("earlier step\n")  # appended, not overwritten
    assert f"| common | `v5.13.1` | latest release | `{SHA_TAG['common'][:12]}` | 0 | 0 |" in text
    assert f"| workers | `v4.4.0` | latest release | `{SHA_TAG['workers'][:12]}` | 21 | 0 |" in text
    assert "main is ahead in workers, so a release may be owed" in text


def test_summary_says_broken_combination_when_nothing_is_ahead(api, capsys, monkeypatch, tmp_path):
    summary = tmp_path / "summary.md"
    _run(capsys, ["--leg", "released", "--components", "common,core"],
         env={"GITHUB_STEP_SUMMARY": str(summary)}, monkeypatch=monkeypatch)
    assert "this combination is broken" in summary.read_text()


def test_summary_names_a_ref_off_main_instead_of_calling_it_broken(capsys, monkeypatch, tmp_path):
    """A release tagged on a hotfix branch: main is 0 ahead but the tag has
    commits main lacks (compare ahead_by 0, behind_by 2)."""
    monkeypatch.setitem(AHEAD, "core", 0)
    monkeypatch.setitem(BEHIND, "core", 2)
    monkeypatch.setattr(refs, "gh", _api())
    summary = tmp_path / "summary.md"
    _run(capsys, ["--leg", "released", "--components", "common,core"],
         env={"GITHUB_STEP_SUMMARY": str(summary)}, monkeypatch=monkeypatch)
    text = summary.read_text()
    assert f"| core | `v4.0.12` | latest release | `{SHA_TAG['core'][:12]}` | 0 | 2 |" in text
    assert "the ref of core has commits main lacks" in text
    assert "this combination is broken" not in text


def test_an_overridden_component_is_not_read_as_a_release_owed(api, capsys, monkeypatch, tmp_path):
    """Run 46273727570 (refs=workers=v4.3.0): main is ahead of the pinned tag,
    but the leg failed because 4.3.0 predates a flag the harness passes."""
    summary = tmp_path / "summary.md"
    _run(capsys, ["--leg", "released", "--components", "common,workers",
                  "--overrides", "workers=v4.3.0"],
         env={"GITHUB_STEP_SUMMARY": str(summary)}, monkeypatch=monkeypatch)
    text = summary.read_text()
    assert "| workers | `v4.3.0` | override |" in text
    assert "workers was pinned by `refs`" in text
    assert "so a release may be owed" not in text
    assert "this combination is broken" not in text


def test_main_leg_reports_zero_ahead_from_the_api(capsys, monkeypatch):
    calls = []
    monkeypatch.setattr(refs, "gh", _api(calls=calls))
    rows = refs.resolve("main", ["workers"], {})
    assert rows == [("workers", "main", "main", SHA_MAIN["workers"], 0, 0)]
    assert f"repos/rsionnach/nthlayer-workers/compare/{SHA_MAIN['workers']}...main" in calls


# --- overrides ------------------------------------------------------------

def test_override_applies_on_top_of_either_leg(api, capsys):
    for leg in ("main", "released"):
        code, out, _ = _run(capsys, ["--leg", leg, "--components", "core,workers",
                                     "--overrides", "workers=v4.3.0"])
        assert code == 0
        lines = dict(line.split("=") for line in out.splitlines())
        assert lines["workers"] == SHA_TAG["workers"]  # a tag, whatever the leg
        assert lines["core"] == (SHA_MAIN["core"] if leg == "main" else SHA_TAG["core"])


def test_an_override_may_name_an_existing_branch(api, capsys):
    code, out, _ = _run(capsys, ["--leg", "released", "--components", "core",
                                 "--overrides", "core=feature/x_y"])
    assert code == 0 and out == f"core={SHA_TAG['core']}\n"


NOT_A_TAG_OR_BRANCH = [
    # A commit SHA: GitHub serves a fork PR's commits from the base repo.
    ("workers", "a" * 40),
    ("workers", "f738d1b"),
    # matching-refs matches by prefix: v4.3 lists v4.3.0 but is not a tag.
    ("workers", "v4.3"),
    ("core", "v9.9.9"),
]


@pytest.mark.parametrize(("component", "ref"), NOT_A_TAG_OR_BRANCH)
def test_an_override_that_is_not_a_tag_or_branch_is_refused(component, ref, api, capsys):
    assert len(NOT_A_TAG_OR_BRANCH) == 4
    code, out, err = _run(capsys, ["--leg", "main", "--components", component,
                                   "--overrides", f"{component}={ref}"])
    assert code == 2 and out == ""
    assert f"override {component}={ref}: not a tag or branch" in err


def test_an_override_that_is_both_a_tag_and_a_branch_is_refused(api, capsys, monkeypatch):
    monkeypatch.setitem(REAL_TAGS, "core", [TAGS["core"], "feature/x_y"])
    code, out, err = _run(capsys, ["--leg", "main", "--components", "core",
                                   "--overrides", "core=feature/x_y"])
    assert code == 2 and out == ""
    assert "override core=feature/x_y: both a tag and a branch" in err


def test_override_for_a_component_the_job_lacks_is_ignored(api, capsys):
    # The thresholds job has no bench; one workflow input feeds both jobs.
    code, out, _ = _run(capsys, ["--leg", "main", "--components", "common,core,workers",
                                 "--overrides", "bench=v1.7.18"])
    assert code == 0 and [line.split("=")[0] for line in out.splitlines()] == ["common", "core", "workers"]


REFUSED = [
    (["--leg", "nightly", "--components", "core"], "--leg must be one of"),
    (["--leg", "main", "--components", "core,ui"], "unknown component 'ui'"),
    (["--leg", "main", "--components", ""], "--components is empty"),
    (["--leg", "main", "--components", "core,core"], "names a component twice"),
    (["--leg", "main", "--components", "core", "--overrides", "core"], "is not component=ref"),
    (["--leg", "main", "--components", "core", "--overrides", "ui=main"], "unknown component 'ui'"),
    (["--leg", "main", "--components", "core", "--overrides", "core=a core=b"], "names 'core' twice"),
    (["--leg", "main", "--components", "core", "--overrides", "core=../../orgs/x"], "not a plain ref"),
    (["--leg", "main", "--components", "core", "--overrides", "core=v1?per_page=1"], "not a plain ref"),
    (["--leg", "main", "--components", "core", "--overrides", "core=-main"], "not a plain ref"),
    (["--leg", "main", "--components", "core", "--overrides", "core=main/"], "not a plain ref"),
    (["--leg", "main", "--components", "core", "--overrides", "core="], "not a plain ref"),
    (["--leg", "main", "--components", "core", "--overrides", "core=refs/pull/5/head"], "not a plain ref"),
    (["--leg", "main", "--components", "core", "--overrides", "core=/main"], "not a plain ref"),
]


@pytest.mark.parametrize(("argv", "reason"), REFUSED)
def test_bad_input_is_refused_with_exit_2(argv, reason, api, capsys):
    assert len(REFUSED) == 14
    code, out, err = _run(capsys, argv)
    assert code == 2 and out == ""
    assert reason in err


def test_accepted_refs():
    for ref in ("main", "v4.0.12", "release-please--branches--main", "feature/x_y", "a" * 40):
        assert refs.check_ref(ref) == ref


def test_missing_flag_value_is_a_usage_error(api, capsys):
    code, out, err = _run(capsys, ["--leg"])
    assert code == 1 and out == "" and "usage: three_tier_refs.py --leg main|released" in err


# --- gh itself ------------------------------------------------------------

def test_a_gh_failure_is_a_refusal(tmp_path, monkeypatch, capsys):
    """Through the real ``gh`` subprocess path, with a stand-in on PATH."""
    stub = tmp_path / "gh"
    stub.write_text("#!/bin/sh\necho 'HTTP 404: Not Found' >&2\nexit 1\n")
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    code, out, err = _run(capsys, ["--leg", "main", "--components", "core"])
    assert code == 2 and out == ""
    assert "HTTP 404" in err


def test_the_script_runs_as_a_program(tmp_path):
    stub = tmp_path / "gh"
    stub.write_text(
        "#!/bin/sh\ncase \"$2\" in\n"
        "  */commits/*) echo '{\"sha\": \"" + "e" * 40 + "\"}' ;;\n"
        "  */compare/*) echo '{\"ahead_by\": 0, \"behind_by\": 0}' ;;\n"
        "esac\n"
    )
    stub.chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"}
    env.pop("GITHUB_STEP_SUMMARY", None)
    proc = subprocess.run([sys.executable, str(SCRIPT), "--leg", "main", "--components", "bench"],
                          capture_output=True, text=True, env=env)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == f"bench={'e' * 40}\n"

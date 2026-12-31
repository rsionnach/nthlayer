"""The actions the workflows run, and what may change them [opensrm-zfji3].

Copied from nthlayer-generate (opensrm-r7pu5), and nthlayer-core before it. The
lists of jobs are this repo's, and so is reading action.yml: the GitHub Action
published from here runs its own `uses` in other people's workflows.

A tag or a branch can be moved to other code, and some of these jobs publish to
PyPI or are given the release App's key. So an action from outside GitHub is
pinned to a commit, and the commit is only changed by a merge someone made.

No test here can tell that a commit is the version its comment names: whoever
merges a new pin checks it (`gh api repos/<owner>/<repo>/commits/<tag>`).
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
WORKFLOWS = REPO / ".github" / "workflows"

# The version is what a reader checks, and what Dependabot moves with the commit.
PINNED = re.compile(r"[\w.-]+/[\w./-]+@[0-9a-f]{40} # v\d+\.\d+\.\d+")
GITHUBS_OWN = re.compile(r"(actions|github)/[\w./-]+@v\d+")
THIS_REPOS_OWN = "./"  # action.yml, as checked out


def _workflows() -> dict[str, str]:
    files = [p for p in WORKFLOWS.iterdir() if p.suffix in (".yml", ".yaml")]
    return {path.name: path.read_text(encoding="utf-8") for path in files}


def _files() -> dict[str, str]:
    """The workflows and the published action."""
    return {**_workflows(), "action.yml": (REPO / "action.yml").read_text(encoding="utf-8")}


def _parts(text: str) -> list[dict]:
    """Each job and each step: what may have a `uses`."""
    parsed = yaml.safe_load(text)
    jobs = parsed["jobs"].values() if "jobs" in parsed else [parsed["runs"]]
    return [part for job in jobs for part in (job, *job.get("steps", []))]


def _uses_lines(text: str) -> list[str]:
    """Each `uses:` value as written, its comment included, which YAML drops."""
    return [
        line.split("uses:", 1)[1].strip()
        for line in text.splitlines()
        if re.match(r"\s*(- )?uses:", line)
    ]


def test_an_action_from_outside_github_is_pinned_to_a_commit():
    for name, text in _files().items():
        for uses in _uses_lines(text):
            assert (
                uses == THIS_REPOS_OWN or GITHUBS_OWN.fullmatch(uses) or PINNED.fullmatch(uses)
            ), (name, uses)


def test_every_action_that_is_run_is_one_of_those_lines():
    """So a `uses` written another way, or a reusable workflow, is not missed."""
    for name, text in _files().items():
        run = [part["uses"] for part in _parts(text) if "uses" in part]
        assert run == [uses.split(" #")[0] for uses in _uses_lines(text)], name


def test_each_action_is_pinned_to_one_commit_everywhere():
    pins: dict[str, set[str]] = {}
    for text in _files().values():
        for uses in _uses_lines(text):
            pins.setdefault(uses.partition("@")[0], set()).add(uses.partition("@")[2])
    assert {
        "astral-sh/setup-uv",
        "googleapis/release-please-action",
        "pypa/gh-action-pypi-publish",
    } <= pins.keys()
    assert {action: refs for action, refs in pins.items() if len(refs) > 1} == {}


def _commands(text: str) -> list[str]:
    """Each step's `run` on one line: a backslash at a line's end joins it to
    the next, as in the shell, and other line breaks become spaces."""
    return [
        re.sub(r"\s+", " ", part["run"].replace("\\\n", ""))
        for part in _parts(text)
        if "run" in part
    ]


def test_no_workflow_merges_a_pull_request():
    """An update that merges unread moves a pin as a tag would move.

    This knows the plain ways to write a merge, and reads comments too: word
    one differently if it trips this. A new job or step is caught by
    the list of privileged jobs below, however it merges. What it cannot see is
    a step already on that list whose script merges in some other way, say
    through a variable or a file it calls: that is left to review."""
    merges = re.compile(
        r"\bgh\b.*\bpr\b.*\bmerge\b|pulls/\S+/merge|pulls\.merge"
        r"|auto-?merge|mergePullRequest",
        re.IGNORECASE,
    )
    for name, text in _workflows().items():
        found = [
            match.group() for part in (text, *_commands(text)) if (match := merges.search(part))
        ]
        assert found == [], name


def _permissions(workflow: dict, job: dict):
    """A job's own `permissions` replace its workflow's, never add to them."""
    return job.get("permissions", workflow.get("permissions"))


def _is_privileged(workflow: dict, job: dict) -> bool:
    """It may write to the repo, ask for the identity PyPI trusts, or read a
    secret. In doubt it is: with no `permissions` a repo setting decides, and
    any mention of secrets counts, since GitHub reads the name in any case and
    anywhere in an expression."""
    permissions = _permissions(workflow, job)
    granted = permissions.values() if isinstance(permissions, dict) else [permissions]
    return (
        any(level not in ("read", "read-all", "none") for level in granted)
        or "secrets" in f"{job} {workflow.get('env')}".lower()
    )


def _privileged_jobs() -> dict[tuple[str, str], dict]:
    """(file, job id) to job."""
    workflows = {name: yaml.safe_load(text) for name, text in _workflows().items()}
    return {
        (name, job_id): job
        for name, workflow in workflows.items()
        for job_id, job in workflow["jobs"].items()
        if _is_privileged(workflow, job)
    }


def test_the_privileged_jobs_and_their_steps_are_these():
    """A new job, or a new step in one of these, is added here on purpose: it
    could merge, publish, or restore a cache that other jobs write."""
    steps = {
        key: [
            step["uses"].partition("@")[0] if "uses" in step else step["name"]
            for step in job.get("steps", [])
        ]
        for key, job in _privileged_jobs().items()
    }
    assert steps == {
        ("release-please.yml", "release-please"): [
            "actions/create-github-app-token",
            "googleapis/release-please-action",
            "Release summary",
        ],
        ("release.yml", "publish"): [
            "actions/checkout",
            "astral-sh/setup-uv",
            "Set up Python",
            "Build meta-package",
            "Verify package",
            "pypa/gh-action-pypi-publish",
        ],
        ("canary-watch.yml", "watch"): [
            "actions/checkout",
            "Watch the consumer canaries and floor scripts",
        ],
        ("docs.yml", "build"): [
            "actions/checkout",
            "actions/setup-python",
            "Install MkDocs dependencies",
            "Build site",
            "actions/upload-pages-artifact",
        ],
        ("docs.yml", "deploy"): ["actions/deploy-pages"],
    }


def test_the_privileged_jobs_are_granted_no_more_than_this():
    """What GITHUB_TOKEN may do in each, from the job or else its workflow."""
    granted = {
        (name, job_id): _permissions(yaml.safe_load(_workflows()[name]), job)
        for (name, job_id), job in _privileged_jobs().items()
    }
    pages = {"contents": "read", "pages": "write", "id-token": "write"}
    assert granted == {
        ("release-please.yml", "release-please"): {"contents": "write", "pull-requests": "write"},
        ("release.yml", "publish"): {"id-token": "write"},
        ("canary-watch.yml", "watch"): {"contents": "read", "actions": "read", "issues": "write"},
        ("docs.yml", "build"): pages,
        ("docs.yml", "deploy"): pages,
    }


def test_the_privileged_jobs_keep_no_cache():
    """setup-uv caches by default on GitHub's runners, and other jobs write it.
    setup-python does when asked; a step that is all cache is a new step above."""
    asked = [
        (*key, step["uses"].partition("@")[0], name, value)
        for key, job in _privileged_jobs().items()
        for step in job.get("steps", [])
        if "uses" in step
        for name, value in step.get("with", {}).items()
        if "cache" in name
    ]
    assert asked == [("release.yml", "publish", "astral-sh/setup-uv", "enable-cache", False)]

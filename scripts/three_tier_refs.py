#!/usr/bin/env python3
"""Component refs for one leg of integration-three-tier.yml [opensrm-1uth].

The nightly integration jobs run twice: a ``main`` leg, every component at its
``main``, and a ``released`` leg, every component at its latest published
release. This resolves, for one leg, the commit each component is checked out
at, and says how far ``main`` is ahead of it.

    three_tier_refs.py --leg main|released --components common,core,... [--overrides "core=v4.0.12 ..."]

Prints ``<component>=<40-hex SHA>`` lines (for ``$GITHUB_OUTPUT``) on stdout,
and appends a table to ``$GITHUB_STEP_SUMMARY`` when that is set. Exit 0:
resolved. Exit 2: refused, the reason on stderr (an unknown component, a ref
that is not a plain ref, a repo with no published release, a gh failure).
Exit 1: usage (a flag without its value, or an unknown flag).

"Latest release" is the newest ``published_at`` among releases that are
neither drafts nor prereleases (Rob's ruling, 2026-11-29). It is filtered here
from ``GET /repos/{repo}/releases`` rather than read from ``/releases/latest``,
so the rule stated is the rule run.

``--overrides`` takes space-separated ``component=ref`` pairs (the workflow's
``refs`` input) and applies them on top of either leg. An override for a
component the job does not check out is ignored, since one input feeds jobs
with different component lists. The ref is passed to the API as a path
segment, so it is checked character by character first, and it must then be
the exact name of a tag or a branch of that component's own repository: never
a commit SHA or a ``refs/...`` path. GitHub serves a fork pull request's
commits from the base repository, so an override that could name any commit
could run a stranger's code in this job (CodeQL
actions/cache-poisoning/poisonable-step; Rob's ruling, 2026-11-29).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

OWNER = "rsionnach"
# Component -> repository. The only names --components and --overrides accept.
REPOS = {
    "common": f"{OWNER}/nthlayer-common",
    "core": f"{OWNER}/nthlayer-core",
    "workers": f"{OWNER}/nthlayer-workers",
    "bench": f"{OWNER}/nthlayer-bench",
}
LEGS = ("main", "released")
USAGE = "three_tier_refs.py --leg main|released --components common,core,... [--overrides 'core=v4.0.12 ...']"
# Characters a branch, tag or SHA may use here. Anything else (spaces, "..",
# "?", "#", "%") could change the API path the ref is placed in.
_REF_CHARS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-/")


class Refused(Exception):
    """A reason to stop, printed on stderr with exit 2."""


def gh(path: str):
    """``gh api <path>``, parsed. A failure is a refusal, never a default."""
    proc = subprocess.run(["gh", "api", path], capture_output=True, text=True)
    if proc.returncode != 0:
        raise Refused(f"gh api {path} failed: {proc.stderr.strip() or proc.returncode}")
    return json.loads(proc.stdout)


def check_ref(ref: str) -> str:
    if not ref or ref.startswith(("-", "/", "refs/")) or ref.endswith("/") or ".." in ref:
        raise Refused(f"not a plain ref: {ref!r}")
    bad = sorted(set(ref) - _REF_CHARS)
    if bad:
        raise Refused(f"not a plain ref: {ref!r} (characters {bad!r})")
    return ref


def parse_components(text: str) -> list:
    names = [n for n in text.split(",") if n]
    if not names:
        raise Refused("--components is empty")
    for name in names:
        if name not in REPOS:
            raise Refused(f"unknown component {name!r}; known: {', '.join(REPOS)}")
    if len(set(names)) != len(names):
        raise Refused(f"--components names a component twice: {text!r}")
    return names


def parse_overrides(text: str) -> dict:
    overrides = {}
    for pair in text.split():
        name, sep, ref = pair.partition("=")
        if not sep:
            raise Refused(f"override {pair!r} is not component=ref")
        if name not in REPOS:
            raise Refused(f"override names unknown component {name!r}; known: {', '.join(REPOS)}")
        if name in overrides:
            raise Refused(f"override names {name!r} twice")
        overrides[name] = check_ref(ref)
    return overrides


def latest_release(repo: str) -> str:
    """The tag of the newest published, non-prerelease release."""
    releases = gh(f"repos/{repo}/releases?per_page=100")
    published = [r for r in releases if not r.get("draft") and not r.get("prerelease")]
    if not published:
        raise Refused(f"{repo} has no published release (drafts and prereleases excluded)")
    return max(published, key=lambda r: r["published_at"])["tag_name"]


def ref_kinds(repo: str, ref: str) -> list:
    """Which of "tags" and "heads" of *repo* have *ref* as an exact name. The
    matching-refs endpoint matches by prefix, so the name is compared whole."""
    return [
        kind
        for kind in ("tags", "heads")
        if any(r["ref"] == f"refs/{kind}/{ref}"
               for r in gh(f"repos/{repo}/git/matching-refs/{kind}/{ref}"))
    ]


def resolve(leg: str, components: list, overrides: dict) -> list:
    """One row per component: (component, ref, how it was chosen, sha, main ahead by,
    commits the ref has that main lacks). The last is non-zero for a ref off main, such
    as a release tagged on a hotfix branch."""
    rows = []
    for name in components:
        repo = REPOS[name]
        if name in overrides:
            ref, source = overrides[name], "override"
            kinds = ref_kinds(repo, ref)
            if not kinds:
                raise Refused(f"override {name}={ref}: not a tag or branch of {repo}")
            if len(kinds) > 1:
                # A bare name would resolve to whichever GitHub picks, and an
                # override cannot say which: refs/ paths are refused above.
                raise Refused(f"override {name}={ref}: both a tag and a branch of {repo}")
        elif leg == "main":
            ref, source = "main", "main"
        else:
            ref, source = latest_release(repo), "latest release"
        sha = gh(f"repos/{repo}/commits/{ref}")["sha"]
        compare = gh(f"repos/{repo}/compare/{sha}...main")
        rows.append((name, ref, source, sha, compare["ahead_by"], compare["behind_by"]))
    return rows


def summary(leg: str, rows: list) -> str:
    lines = [
        f"### Component refs, `{leg}` leg",
        "",
        "| component | ref | chosen by | commit | main ahead by | not on main |",
        "|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {n} | `{ref}` | {src} | `{sha[:12]}` | {ahead} | {off} |"
        for n, ref, src, sha, ahead, off in rows
    ]
    main_ahead = [n for n, _ref, src, _sha, ahead, _off in rows if ahead and src != "override"]
    overridden = [n for n, _ref, src, _sha, _ahead, _off in rows if src == "override"]
    off_main = [n for n, _ref, _src, _sha, _ahead, off in rows if off]
    lines.append("")
    if main_ahead:
        lines.append(
            f"If this leg fails: main is ahead in {', '.join(main_ahead)},"
            " so a release may be owed."
        )
    if off_main:
        lines.append(
            f"If this leg fails: the ref of {', '.join(off_main)} has commits main lacks,"
            " so main's state says nothing about it."
        )
    if overridden:
        lines.append(
            f"If this leg fails: {', '.join(overridden)} was pinned by `refs`; an older ref can"
            " predate what the harness (at this workflow's ref) asserts."
        )
    if not main_ahead and not off_main and not overridden:
        lines.append(
            "If this leg fails: no component's main is ahead of its ref,"
            " so this combination is broken."
        )
    return "\n".join(lines) + "\n"


def main(argv: list) -> int:
    args = dict(leg=None, components=None, overrides="")
    it = iter(argv)
    for flag in it:
        key = {"--leg": "leg", "--components": "components", "--overrides": "overrides"}.get(flag)
        value = next(it, None)
        if key is None or value is None:
            print(f"usage: {USAGE}", file=sys.stderr)
            return 1
        args[key] = value
    try:
        if args["leg"] not in LEGS:
            raise Refused(f"--leg must be one of {', '.join(LEGS)}, got {args['leg']!r}")
        components = parse_components(args["components"] or "")
        overrides = parse_overrides(args["overrides"])
        rows = resolve(args["leg"], components, overrides)
    except Refused as exc:
        print(f"three_tier_refs: {exc}", file=sys.stderr)
        return 2
    for name, _ref, _src, sha, _ahead, _off in rows:
        print(f"{name}={sha}")
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a") as fh:
            fh.write(summary(args["leg"], rows))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

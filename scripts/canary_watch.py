#!/usr/bin/env python3
"""Watch every consumer's common-main canary and floor-tag script [opensrm-nzs2.10].

Implements docs/superpowers/decisions/canary-alerting-and-floor-script.md
(opensrm-nzs2.8, nzs2.9). Each consumer runs ``common-main-canary.yml``, its
suite against nthlayer-common ``main``, on a schedule; nobody hears about a red
one unless something reads it. This reads, for each consumer:

- **the canary**: the newest completed run of
  ``.github/workflows/common-main-canary.yml`` on ``main``. Red when it did not
  succeed, when none finished in the last 48 hours (GitHub turns a schedule off
  after 60 days without activity, and then nothing fails), or when the
  workflow file is missing (the decision fixes the name across consumers);
- **the floor script**: ``scripts/common_floor_tag.py`` on ``main``, which
  must be byte-identical to nthlayer-core's, the reference. Equal blob SHAs
  are equal bytes, so the git tree's SHAs are compared, never the contents.

    canary_watch.py [--issue] [--now <ISO 8601>]

Prints a Markdown report on stdout (and appends it to
``$GITHUB_STEP_SUMMARY`` when set). With ``--issue`` it also keeps ONE open
issue in the front door, titled ``ISSUE_TITLE``: opened or updated while
anything is red, closed when all is green. Exit 0: all green. Exit 2: red, or
a read that failed (a failed read is never read as green). Exit 1: usage.

Standard library and ``gh`` only. Tests: test/test_canary_watch.py.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from typing import NamedTuple

OWNER = "rsionnach"
FRONT_DOOR = f"{OWNER}/nthlayer"
REFERENCE = "nthlayer-core"
# The consumers the decision names, the reference first.
CONSUMERS = ("nthlayer-core", "nthlayer-workers", "nthlayer-bench",
             "nthlayer-override-adapter", "nthlayer-generate")
CANARY_FILE = "common-main-canary.yml"
CANARY = f".github/workflows/{CANARY_FILE}"
FLOOR_SCRIPT = "scripts/common_floor_tag.py"
MAX_AGE_HOURS = 48
MAX_AGE = timedelta(hours=MAX_AGE_HOURS)
ISSUE_TITLE = "Consumer canary red or stale (canary-watch)"
USAGE = "canary_watch.py [--issue] [--now <ISO 8601>]"


class ReadFailed(Exception):
    """A read that failed or answered in an unexpected shape (a gh error, non-JSON,
    a truncated tree); the consumer is red, never green."""


class Row(NamedTuple):
    """One consumer's verdict: its canary and its floor script, each ok or not."""

    repo: str
    canary_ok: bool
    canary: str
    floor_ok: bool
    floor: str

    @property
    def red(self) -> bool:
        return not (self.canary_ok and self.floor_ok)


def gh(args: list, payload=None):
    """``gh api <args>``, parsed. ``payload`` goes to stdin as JSON (``--input -``)."""
    argv = ["gh", "api", *args]
    if payload is not None:
        argv += ["--input", "-"]
    try:
        proc = subprocess.run(argv, capture_output=True, text=True,
                              input=None if payload is None else json.dumps(payload))
    except OSError as exc:  # gh not installed or not runnable
        raise ReadFailed(f"gh api {' '.join(args)}: cannot run gh: {exc}") from exc
    if proc.returncode != 0:
        raise ReadFailed(f"gh api {' '.join(args)}: {proc.stderr.strip() or proc.returncode}")
    try:
        return json.loads(proc.stdout) if proc.stdout.strip() else None
    except ValueError as exc:
        raise ReadFailed(f"gh api {' '.join(args)}: not JSON: {exc}") from exc


def parse_time(text: str) -> datetime:
    """An API timestamp (``2026-12-23T13:41:16Z``) as an aware datetime."""
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def tree_blobs(repo: str) -> dict:
    """Path -> blob SHA for every file on ``main``. A truncated tree is a failed read."""
    tree = gh([f"repos/{OWNER}/{repo}/git/trees/main?recursive=1"])
    try:
        if tree.get("truncated"):
            raise ReadFailed(f"{repo}: the git tree of main is truncated")
        return {e["path"]: e["sha"] for e in tree["tree"] if e.get("type") == "blob"}
    except (AttributeError, KeyError, TypeError) as exc:
        raise ReadFailed(f"{repo}: unexpected git tree answer: {exc!r}") from exc


def canary_state(repo: str, now: datetime) -> tuple:
    """(green, detail) for the newest completed canary run on main."""
    answer = gh([f"repos/{OWNER}/{repo}/actions/workflows/{CANARY_FILE}"
                 "/runs?branch=main&status=completed&per_page=1"])
    try:
        runs = answer["workflow_runs"]
        if not runs:
            return False, "no completed run on main"
        run = runs[0]
        finished = parse_time(run["updated_at"])
        conclusion, url, updated = run["conclusion"], run["html_url"], run["updated_at"]
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise ReadFailed(f"{repo}: unexpected workflow runs answer: {exc!r}") from exc
    age = now - finished
    link = f"[run]({url})"
    if conclusion != "success":
        return False, f"{conclusion} at {updated} {link}"
    if age > MAX_AGE:
        return False, f"stale: last success {updated}, over {MAX_AGE_HOURS}h ago {link}"
    return True, f"success at {updated} {link}"


def watch(now: datetime) -> list:
    """One Row per consumer, in CONSUMERS order."""
    blobs = {}
    for repo in CONSUMERS:
        try:
            blobs[repo] = tree_blobs(repo)
        except ReadFailed as exc:
            blobs[repo] = exc
    ref = blobs[REFERENCE]
    ref_sha = None if isinstance(ref, ReadFailed) else ref.get(FLOOR_SCRIPT)
    rows = []
    for repo in CONSUMERS:
        files = blobs[repo]
        if isinstance(files, ReadFailed):
            rows.append(Row(repo, False, f"could not read: {files}", False, "could not read"))
            continue
        if CANARY not in files:
            canary = (False, f"missing: no {CANARY} on main")
        else:
            try:
                canary = canary_state(repo, now)
            except ReadFailed as exc:
                canary = (False, f"could not read: {exc}")
        sha = files.get(FLOOR_SCRIPT)
        if ref_sha is None:
            floor = (False, f"no reference: {REFERENCE} has no readable {FLOOR_SCRIPT}")
        elif sha is None:
            floor = (False, f"missing: no {FLOOR_SCRIPT} on main")
        elif sha != ref_sha:
            floor = (False, f"differs from {REFERENCE}'s ({sha[:12]} vs {ref_sha[:12]})")
        else:
            floor = (True, f"identical to {REFERENCE}'s ({sha[:12]})")
        rows.append(Row(repo, *canary, *floor))
    return rows


def _cell(text: str) -> str:
    """One Markdown table cell: a multi-line gh error or a pipe would split the row."""
    return " ".join(text.split()).replace("|", "\\|")


def report(rows: list, now: datetime) -> str:
    """The Markdown report: a verdict line and a table."""
    red = [r.repo for r in rows if r.red]
    head = (f"**Red:** {', '.join(red)}." if red else "**All green.**")
    stamp = now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")  # noqa: UP017 (3.9)
    lines = [f"## Consumer canaries and floor scripts ({stamp})", "",
             head, "", "| consumer | canary | floor script |", "|---|---|---|"]
    mark = {True: "ok", False: "RED"}
    for r in rows:
        lines.append(f"| {r.repo} | {mark[r.canary_ok]}: {_cell(r.canary)} "
                     f"| {mark[r.floor_ok]}: {_cell(r.floor)} |")
    lines += ["", "From `scripts/canary_watch.py` (opensrm-nzs2.10); decision "
              "`docs/superpowers/decisions/canary-alerting-and-floor-script.md`."]
    return "\n".join(lines) + "\n"


def open_issue():
    """The open issue titled ISSUE_TITLE (not a pull request), or None."""
    issues = gh(["--paginate", "--slurp", f"repos/{FRONT_DOOR}/issues?state=open&per_page=100"])
    found = [i for page in issues for i in page
             if i.get("title") == ISSUE_TITLE and "pull_request" not in i]
    return found[0] if found else None


def sync_issue(red: bool, body: str) -> str:
    """Open or update the issue while red, close it when green. Returns what it did."""
    issue = open_issue()
    if red and issue is None:
        made = gh(["-X", "POST", f"repos/{FRONT_DOOR}/issues"], {"title": ISSUE_TITLE, "body": body})
        return f"opened #{made['number']}"
    if red:
        gh(["-X", "PATCH", f"repos/{FRONT_DOOR}/issues/{issue['number']}"], {"body": body})
        return f"updated #{issue['number']}"
    if issue is not None:
        gh(["-X", "PATCH", f"repos/{FRONT_DOOR}/issues/{issue['number']}"],
           {"body": body, "state": "closed", "state_reason": "completed"})
        return f"closed #{issue['number']}"
    return "no issue open"


def main(argv: list) -> int:
    # timezone.utc, not datetime.UTC (3.11+): ci.yml also runs the tests on 3.9.
    issue, now = False, datetime.now(timezone.utc)  # noqa: UP017
    args = list(argv)
    while args:
        flag = args.pop(0)
        if flag == "--issue":
            issue = True
        elif flag == "--now" and args:
            try:
                now = parse_time(args.pop(0))
            except ValueError as exc:
                print(f"canary_watch: bad --now: {exc}\n{USAGE}", file=sys.stderr)
                return 1
            if now.tzinfo is None:
                print(f"canary_watch: --now needs a zone (Z or +00:00)\n{USAGE}", file=sys.stderr)
                return 1
        else:
            print(f"canary_watch: unknown or incomplete argument {flag!r}\n{USAGE}", file=sys.stderr)
            return 1
    rows = watch(now)
    red = any(r.red for r in rows)
    text = report(rows, now)
    print(text, end="")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write(text)
    if issue:
        try:
            print(f"issue: {sync_issue(red, text)}")
        except ReadFailed as exc:
            print(f"canary_watch: issue not synced: {exc}", file=sys.stderr)
            return 2
    return 2 if red else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

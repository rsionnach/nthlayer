#!/usr/bin/env python3
"""Which files a new batch's branch shares with the branches already in flight
in its repo [opensrm-d7ky.9].

Decision: docs/superpowers/decisions/gate-folders.md, "Parallel gates, serial
merges": at lane kickoff and at gate start, list the files each in-flight
branch in the repo changes and report overlap with the new batch. Advisory
only: it steers batch formation away from collisions; the merge queue's diff
comparison (``r5_merge_queue.py``, opensrm-d7ky.8) is the guarantee.

    gate_overlap.py --root <eco> --repo <member> --branch <ref> [--json]

In flight, for the member's repository:

- every gate folder ``<eco>/.gates/*/inputs.json`` whose gated repo is the
  member and which is on a branch (a ``<batch>-merge`` folder, detached, is
  the merge queue's, not a batch in flight);
- each of the member's gate states ``<eco>/.claude/r5-active-<member>--<bead>.json``
  (one per gate, opensrm-d7ky.6), by its ``diff_range`` head, unless that head is a folder's tip or the new
  branch's, or an ancestor of one (the state's head lags its branch once fix
  commits land).

Each one's files are ``git diff --name-only <merge-base with main>..<tip>``,
read in the member's main checkout, ``main`` being ``main@{upstream}`` as
last fetched (fetch first; this tool never touches the network), else
``main``. The new branch is compared the same way, and an in-flight entry
whose tip is the new branch's is the new branch itself, so it is skipped.

Exit 0 whatever it finds (advisory), 2 usage, 3 could not run (the repo or a
ref cannot be read). Standard library and git only, Python 3.9 compatible.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

GATES_DIR = ".gates"


class OverlapError(Exception):
    """A repository or ref could not be read."""


def git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if check and proc.returncode != 0:
        raise OverlapError(f"git {' '.join(args)} in {repo}: {proc.stderr.strip()}")
    return proc


def commit_of(repo: Path, ref: str) -> str:
    proc = git(repo, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}", check=False)
    if proc.returncode != 0 or not proc.stdout.strip():
        raise OverlapError(f"{ref!r} is not a commit in {repo}")
    return proc.stdout.strip()


def main_of(repo: Path) -> str:
    for ref in ("main@{upstream}", "main"):
        proc = git(repo, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}", check=False)
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()
    raise OverlapError(f"{repo} has no main branch to compare from")


def files_changed(repo: Path, main: str, tip: str) -> list:
    base = git(repo, "merge-base", main, tip).stdout.strip()
    out = git(repo, "-c", "core.quotepath=off", "diff", "--name-only", "--no-renames",
              base, tip).stdout
    return sorted(line for line in out.splitlines() if line)


def in_flight(root: Path, member: str) -> list:
    """[(source, label, tip ref)] for the member's branches under gate."""
    out = []
    for inputs in sorted((root / GATES_DIR).glob("*/inputs.json")):
        try:
            data = json.loads(inputs.read_text(encoding="utf-8"))
            gated = data["gated"]
        except (OSError, ValueError, KeyError, TypeError):
            continue  # not a folder this can read; eco_gate verify reports it
        if not isinstance(gated, dict) or gated.get("repo") != member:
            continue
        branch = gated.get("branch")
        if not branch:
            continue  # a merge folder (build --at): the queue's, not a batch
        out.append((f"gate folder {inputs.parent.name}", branch,
                    str(root / GATES_DIR / inputs.parent.name / member)))
    # one state per gate [opensrm-d7ky.6]; "--" ends the repo name, so
    # nthlayer's glob never matches nthlayer-common's states
    for state in sorted((root / ".claude").glob(f"r5-active-{member}--*.json")):
        try:
            data = json.loads(state.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        span = (data.get("diff_range") or {}).get(member) or {}
        head = span.get("head") if isinstance(span, dict) else None
        if isinstance(head, str) and head:
            out.append((f"gate state {state.name}", f"{data.get('target_bead')} @ {head[:12]}",
                        head))
    return out


def overlap(root: Path, member: str, branch: str) -> dict:
    repo = root / member
    if not (repo / ".git").exists():
        raise OverlapError(f"{repo} is not a git checkout")
    main = main_of(repo)
    new_tip = commit_of(repo, branch)
    mine = set(files_changed(repo, main, new_tip))
    seen, entries = {new_tip}, []
    skipped = []
    for source, label, ref in in_flight(root, member):
        if source.startswith("gate folder") and not Path(ref).is_dir():
            # inputs.json outlived its worktree (an interrupted teardown)
            skipped.append(f"{source}: no worktree at {ref}")
            continue
        tip = (git(Path(ref), "rev-parse", "HEAD").stdout.strip() if Path(ref).is_dir()
               else commit_of(repo, ref))
        if tip in seen or (source.startswith("gate state") and any(
                git(repo, "merge-base", "--is-ancestor", tip, t, check=False).returncode == 0
                for t in seen)):
            # the new branch itself, or a state whose head a folder's branch
            # (or the new branch) has moved past with fix commits
            continue
        seen.add(tip)
        theirs = files_changed(repo, main, tip)
        entries.append({"source": source, "branch": label, "tip": tip, "files": theirs,
                        "overlap": sorted(mine & set(theirs))})
    return {"repo": member, "branch": branch, "tip": new_tip, "main": main,
            "files": sorted(mine), "in_flight": entries, "skipped": skipped,
            "overlap": sorted({f for e in entries for f in e["overlap"]})}


def main(argv: list) -> int:
    parser = argparse.ArgumentParser(prog="gate_overlap.py", description=__doc__.split("\n")[0])
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--repo", required=True, help="the member whose branches to compare")
    parser.add_argument("--branch", required=True, help="the new batch's branch (or commit)")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        report = overlap(args.root, args.repo, args.branch)
    except OverlapError as exc:
        print(f"gate_overlap: could not run: {exc}", file=sys.stderr)
        return 3
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0
    for note in report["skipped"]:
        print(f"SKIPPED  {note}")
    for entry in report["in_flight"]:
        if entry["overlap"]:
            print(f"OVERLAP  {entry['branch']} ({entry['source']}): "
                  + ", ".join(entry["overlap"]))
    n = len(report["in_flight"])
    print(f"gate_overlap: {args.branch} shares {len(report['overlap'])} file(s) with "
          f"{n} in-flight branch(es) in {args.repo}"
          + ("; advisory: a merge after theirs may need a re-gate" if report["overlap"] else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

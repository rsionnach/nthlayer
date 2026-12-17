#!/usr/bin/env python3
"""Guarded writes to a gate's state file, r5-active-<repo>.json [opensrm-flni].

A gate's state file sits beside the repo's supervisor lock in the ecosystem
root's ``.claude/``:

    <root>/.claude/r5-supervisor-<repo>.lock   the lock (r5-lock.sh)
    <root>/.claude/r5-active-<repo>.json       the gate's state

Supervisors used to write the state with jq, and nothing checked the lock
or whose gate the file held. On 2026-12-17 an intruding session, gating
another bead, created the nthlayer state file over the in-flight gate whose
lock it did not hold, and the in-flight gate's later appends landed in the
intruder's file. This tool is the only writer the supervisors use, and it
refuses both:

    init  --repo R --target B [--lock-target L] < state.json   create it
    write --repo R --target B [--lock-target L] < state.json   replace it
    path  --repo R                                              print its path

Both writes refuse (exit 2, the reason on stderr) unless the repo's lock is
held for the run writing: the lock file names ``repo`` R and ``target`` L.
L defaults to B. epic-executor passes ``--lock-target <epic-id>``, because it
holds the lock for the epic while it writes each task's state. The lock's
session id is not compared, because it has been seen to change inside one
session (opensrm-gamw), which is why r5-lock.sh keys ownership on the target
too. The new state must name ``target_bead`` B. ``init`` refuses when the
file exists. ``write`` refuses unless the file on disk names B, and unless
the new ``audit_trail`` begins with the old one: the trail is append-only.

The file is replaced through a temporary file in the same directory and a
rename, after reading the file again to check that it has not changed since
it was validated; a writer that slips into the moment between that read and
the rename is not detected. ``init`` creates the file exclusively.

Exit 0 written (or path printed), 2 refused, 1 usage error or unreadable
input. Standard library only, Python 3.9+, as the workspace shim
``.claude/bin/r5-state.sh`` runs it.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from pathlib import Path

_REPO_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class Refused(Exception):
    """A write the tool will not make; the message is the reason."""


class Unusable(Exception):
    """A usage error or input the tool cannot read (stdin, or a state file
    on disk that is not a state); exit 1. An unreadable lock is a refusal
    instead, exit 2: without a readable lock, no write is allowed."""


def state_path(root: Path, repo: str) -> Path:
    return root / ".claude" / f"r5-active-{repo}.json"


def lock_path(root: Path, repo: str) -> Path:
    return root / ".claude" / f"r5-supervisor-{repo}.lock"


def _check_repo(repo: str) -> None:
    if not _REPO_KEY.match(repo):
        raise Unusable(f"--repo must be a member repo name, got {repo!r}")


def check_lock(root: Path, repo: str, target: str) -> None:
    """Refuse unless the repo's lock is held for ``target``."""
    path = lock_path(root, repo)
    try:
        lock = json.loads(path.read_text())
    except FileNotFoundError:
        raise Refused(f"no lock for {repo}: acquire it first (r5-lock.sh acquire ... --repo {repo})") from None
    except (OSError, ValueError) as exc:
        raise Refused(f"lock {path} is unreadable: {exc}") from None
    if not isinstance(lock, dict):
        raise Refused(f"lock {path} is not a JSON object")
    if lock.get("repo") != repo:
        raise Refused(f"lock {path} names repo {lock.get('repo')!r}, not {repo!r}")
    if lock.get("target") != target:
        raise Refused(
            f"the {repo} lock is held for {lock.get('target')!r} "
            f"(supervisor {lock.get('supervisor')!r}), not {target!r}"
        )


def _parse_state(text: str, what: str) -> dict:
    try:
        state = json.loads(text)
    except ValueError as exc:
        raise Unusable(f"{what} is not JSON: {exc}") from None
    if not isinstance(state, dict):
        raise Unusable(f"{what} is not a JSON object")
    if not isinstance(state.get("audit_trail"), list):
        raise Unusable(f"{what} has no audit_trail list")
    return state


def _check_target(state: dict, target: str, what: str) -> None:
    if state.get("target_bead") != target:
        raise Refused(f"{what} names target_bead {state.get('target_bead')!r}, not {target!r}")


def _dump(state: dict) -> str:
    return json.dumps(state, indent=2) + "\n"


def init(root: Path, repo: str, target: str, text: str, lock_target: str | None = None) -> Path:
    _check_repo(repo)
    new = _parse_state(text, "the new state")
    check_lock(root, repo, lock_target or target)
    _check_target(new, target, "the new state")
    path = state_path(root, repo)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    except FileExistsError:
        raise Refused(f"{path} exists: another gate's state, or this one's (use write)") from None
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(_dump(new))
    except BaseException:
        # A half-written file would refuse every later init and write.
        os.unlink(path)
        raise
    return path


def write(root: Path, repo: str, target: str, text: str, lock_target: str | None = None) -> Path:
    _check_repo(repo)
    check_lock(root, repo, lock_target or target)
    path = state_path(root, repo)
    # Before the new state is parsed: after an archive removes the file, the
    # usual `jq ... "$(path)" | write` pipeline feeds an empty stdin, and that
    # must read as this refusal, not as unreadable input.
    try:
        before = path.read_text()
    except FileNotFoundError:
        raise Refused(f"{path} does not exist (archived, or use init)") from None
    new = _parse_state(text, "the new state")
    _check_target(new, target, "the new state")
    old = _parse_state(before, str(path))
    _check_target(old, target, str(path))
    old_trail, new_trail = old["audit_trail"], new["audit_trail"]
    if new_trail[: len(old_trail)] != old_trail:
        raise Refused(f"the new audit_trail does not begin with the {len(old_trail)} events in {path}: it is append-only")
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(_dump(new))
        try:
            now = path.read_text()
        except FileNotFoundError:
            raise Refused(f"{path} was removed while this write was checked") from None
        if now != before:
            raise Refused(f"{path} changed while this write was checked; read it again")
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="r5_state", description=__doc__.split("\n\n")[0])
    parser.add_argument("--root", default=os.environ.get("NTHLAYER_ECOSYSTEM_ROOT"),
                        help="ecosystem root (default: $NTHLAYER_ECOSYSTEM_ROOT)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("init", "write"):
        p = sub.add_parser(name)
        p.add_argument("--repo", required=True)
        p.add_argument("--target", required=True, help="the bead the state is for")
        p.add_argument("--lock-target", help="the lock's target, when it is not --target (an epic)")
    p = sub.add_parser("path")
    p.add_argument("--repo", required=True)
    args = parser.parse_args(argv)
    if not args.root:
        print("r5_state: pass --root or set NTHLAYER_ECOSYSTEM_ROOT", file=sys.stderr)
        return 1
    root = Path(args.root)
    try:
        if args.cmd == "path":
            _check_repo(args.repo)
            print(state_path(root, args.repo))
            return 0
        text = sys.stdin.read()
        fn = init if args.cmd == "init" else write
        print(fn(root, args.repo, args.target, text, args.lock_target))
        return 0
    except Refused as exc:
        print(f"r5_state: refused: {exc}", file=sys.stderr)
        return 2
    except Unusable as exc:
        print(f"r5_state: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

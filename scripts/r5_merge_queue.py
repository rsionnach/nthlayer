#!/usr/bin/env python3
"""The merge queue: merge a gated branch whose main moved, without a re-gate when
its own change came through the update unchanged [opensrm-d7ky.8].

Decision: docs/superpowers/decisions/gate-folders.md, "Parallel gates, serial
merges". Two branches gated against the same ``main`` can each pass and still
break once combined. When current ``main`` is not an ancestor of the gated
head, the batch merges ``main`` into its branch (a merge commit, never a
rebase) and this tool decides whether the batch's own change survived that
update unchanged:

    r5_merge_queue.py compare --repo <path> --old-base <sha> --gated-head <sha>
                              --main <sha> --updated-head <sha> [--json]
    r5_merge_queue.py --root <eco> verify --repo <path> --bead <id>
                              --head <updated head> --main <sha> --steps <file> [--json]
    r5_merge_queue.py --root <eco> lock acquire|release|status --repo <member>
                              (acquire again to refresh the lease)
                              [--session <id>]

The workspace shim ``.claude/bin/r5-merge-queue.sh`` passes ``--root``.

``compare``: the **gated diff** is old base..gated head (the gate's recorded
base and verdict head), the **updated diff** current main..updated head. Each
is ``git diff -U0`` with ``index`` lines removed (kept in a binary file's
block, where they are the only record of its content) and each hunk header
reduced to ``@@``. Byte-identical texts are identical. Otherwise two
exceptions, each checked, not assumed:

- a gated hunk may drop out of the updated diff only when ``main``'s own diff
  since the old base has a hunk with the same ``-``/``+`` lines in the same
  file at the same pre-image line (text that appears elsewhere does not count);
- a lockfile (any path named ``uv.lock``) is compared by what it resolves:
  each package table by name, version and the digest of its whole content
  (source, hashes, dependencies), and the lines outside the tables as one more
  entry. The updated delta must be the gated delta less changes ``main``'s own
  lock delta also made; a table that changed at the same version counts.

Anything else, a conflict resolution, a re-indent, a dropped line of main's,
differs, and the batch is re-gated. Not ``git patch-id``: it ignores
whitespace and hashes context. Exit 0 identical, 1 differs, 2 usage, 3 could
not run (a git command failed).

``verify`` writes ``merge_verified`` once round 0 has run green on the updated
tree (in a ``<batch>-merge`` gate folder, ``eco_gate.py build --at``): it reads
the bead's gate archive (its CLEAN verdict's head and tree, and the gate's
base), requires the gated head and ``--main`` to be ancestors of ``--head``,
runs ``compare``, requires every round 0 step in ``--steps`` (a JSON list of
``r5_record.py step`` objects) to have exited 0, and writes
``<eco>/.claude/r5-merge-verified/<bead>/<head>.json``, never over an existing
one. ``r5_merge_check.py`` accepts that record for the PR head in place of a
verdict on its tree. Exit 0 written, 1 refused (with the reason), 2 usage,
3 could not run.

``lock``: the per-repo merge lock, ``<eco>/.claude/r5-merge-<repo>.lock``,
held from the comparison to the merge so two batches never verify against
the same ``main`` at once. Created exclusively; a lease older than
``LEASE_SECONDS`` is reclaimed; only its holder releases it. The manual
escape is ``rm`` of the file. It is not the guarantee: the merge check is.

Standard library and git only, Python 3.9 compatible.
"""

from __future__ import annotations

import argparse
import datetime
import fcntl
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import r5_merge_check  # noqa: E402  (sibling script)
import r5_record  # noqa: E402  (sibling script)

UTC = datetime.timezone.utc  # noqa: UP017  (datetime.UTC is 3.11+)
LOCKFILE_NAMES = ("uv.lock",)
LEASE_SECONDS = 900
VERIFIED_DIR = r5_merge_check.MERGE_VERIFIED_DIR


class QueueError(Exception):
    """A git command failed, or an input could not be read: could not run."""


class Refused(Exception):
    """The merge may not go ahead on this record."""


def now() -> str:
    # timezone.utc, not datetime.UTC (3.11+): the shim runs the system python3.
    return datetime.datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if check and proc.returncode != 0:
        raise QueueError(f"git {' '.join(args)}: {proc.stderr.strip() or proc.returncode}")
    return proc


def commit_of(repo: Path, ref: str) -> str:
    proc = git(repo, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}", check=False)
    sha = proc.stdout.strip()
    if proc.returncode != 0 or not r5_record._full_sha(sha):
        raise QueueError(f"{ref!r} is not a commit in {repo}")
    return sha


def is_ancestor(repo: Path, older: str, newer: str) -> bool:
    proc = git(repo, "merge-base", "--is-ancestor", older, newer, check=False)
    if proc.returncode not in (0, 1):
        raise QueueError(f"git merge-base --is-ancestor {older} {newer}: {proc.stderr.strip()}")
    return proc.returncode == 0


# ------------------------------------------------------------------ the diff


def raw_diff(repo: Path, base: str, head: str) -> str:
    return git(repo, "-c", "core.quotepath=off", "diff", "-U0", "--no-color", "--no-ext-diff",
               "--no-renames", "--no-textconv", "--src-prefix=a/", "--dst-prefix=b/",
               base, head).stdout


def _path_of(header: str) -> str:
    # "diff --git a/<p> b/<p>": with --no-renames both sides name one path
    rest = header[len("diff --git a/"):]
    half = (len(rest) - len(" b/")) // 2
    return rest[:half]


def parse(diff: str) -> dict:
    """Path to {"header": [lines], "hunks": [(pre-image start, body text)],
    "binary": bool}, in diff order."""
    files: dict = {}
    current = None
    hunk = None
    for line in diff.split("\n"):
        if line.startswith("diff --git "):
            current = {"header": [line], "hunks": [], "binary": False}
            files[_path_of(line)] = current
            hunk = None
        elif current is None:
            continue
        elif line.startswith("@@ "):
            start = line.split(" ")[1].lstrip("-").split(",")[0]
            hunk = [int(start), []]
            current["hunks"].append(hunk)
        elif hunk is not None:
            hunk[1].append(line)
        else:
            current["header"].append(line)
            if line.startswith("Binary files ") or line == "GIT binary patch":
                current["binary"] = True
    for entry in files.values():
        entry["hunks"] = [(start, "\n".join(body).rstrip("\n")) for start, body in entry["hunks"]]
        if not entry["binary"]:
            entry["header"] = [h for h in entry["header"] if not h.startswith("index ")]
        while entry["header"] and entry["header"][-1] == "":
            entry["header"].pop()
    return files


def is_lockfile(path: str) -> bool:
    return path.rsplit("/", 1)[-1] in LOCKFILE_NAMES


def normalized(files: dict) -> str:
    out = []
    for path, entry in files.items():
        if is_lockfile(path):
            continue
        out += entry["header"]
        for _, body in entry["hunks"]:
            out.append("@@")
            if body:
                out.append(body)
    return "\n".join(out) + ("\n" if out else "")


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _compare_file(path: str, gated: dict | None, updated: dict | None,
                  main: dict | None) -> tuple:
    """(None, dropped hunk starts) when the updated file is the gated file less
    hunks main already made, else (reason, [])."""
    main_hunks = set(main["hunks"]) if main else set()
    if gated is None:
        return f"{path}: changed by the update, not by the gated diff", []
    if updated is None and (main is None or main["header"] != gated["header"]):
        # a file may leave the updated diff only when main made the same change
        # to it: same header (mode, creation, deletion, binary blobs) and every hunk
        return f"{path}: dropped from the updated diff, and main did not make the change", []
    if updated is not None and updated["header"] != gated["header"]:
        return f"{path}: file header differs ({gated['header']} vs {updated['header']})", []
    if gated["binary"]:
        # identical headers hold a binary file's blobs; dropped, main made it
        return None, (["binary"] if updated is None else [])
    rest = list(updated["hunks"]) if updated else []
    dropped = []
    for hunk in gated["hunks"]:
        if rest and rest[0][1] == hunk[1]:
            rest.pop(0)
        elif hunk in main_hunks:
            dropped.append(hunk[0])
        else:
            return (f"{path}: the gated hunk at line {hunk[0]} is not in the updated diff, "
                    "and main did not make it"), []
    if rest:
        return f"{path}: the updated diff has a hunk the gate never saw (line {rest[0][0]})", []
    if updated is None and not dropped and gated["hunks"]:
        return f"{path}: dropped from the updated diff", []
    return None, dropped or (["header"] if updated is None else [])


# --------------------------------------------------------------- lockfiles


def lock_packages(text: str) -> set:
    """What a uv.lock resolves: one entry per ``[[package]]`` table, its
    ``name``, ``version`` and a digest of the whole table (source, hashes,
    dependencies), plus one entry for everything outside the package tables
    (``version``, ``requires-python``, ``[manifest]``, ``[options]``). A table
    whose source or hashes change at the same version is a change, so an update
    cannot swap what a pin fetches (a package with no version, a virtual root,
    counts with version None). Read line by line: no TOML parser on 3.9."""
    out = set()
    top: list = []
    block = None  # [name, version, lines] of the [[package]] being read
    for raw in text.splitlines() + ["[end]"]:
        line = raw.rstrip()
        stripped = line.strip()
        if stripped.startswith("[") and not stripped.startswith("[package."):
            # a new top-level table ends the package being read; a
            # [package.<sub>] table (sdist, wheels, metadata) belongs to it
            if block is not None and block[0] is not None:
                out.add((block[0], block[1], sha256("\n".join(block[2]))[:16]))
            block = [None, None, [line]] if stripped == "[[package]]" else None
            if block is None and stripped != "[end]":
                top.append(line)
            continue
        if block is not None:
            block[2].append(line)
            if stripped.startswith("name = ") and block[0] is None:
                block[0] = json.loads(stripped[len("name = "):])
            elif stripped.startswith("version = ") and block[1] is None:
                block[1] = json.loads(stripped[len("version = "):])
        else:
            top.append(line)
    out.add(("<outside the package tables>", None,
             sha256("\n".join(top).strip("\n"))[:16]))
    return out


def lock_at(repo: Path, sha: str, path: str) -> set:
    proc = git(repo, "show", f"{sha}:{path}", check=False)
    return lock_packages(proc.stdout) if proc.returncode == 0 else set()


def lock_delta(before: set, after: set) -> set:
    return {("-", *p) for p in before - after} | {("+", *p) for p in after - before}


def _show(changes) -> str:
    return ", ".join(f"{s}{n}=={v} ({d})" for s, n, v, d in sorted(changes, key=str))


# ----------------------------------------------------------------- compare


def compare(repo: Path, old_base: str, gated_head: str, main: str, updated_head: str) -> dict:
    gated_raw = raw_diff(repo, old_base, gated_head)
    updated_raw = raw_diff(repo, main, updated_head)
    gated, updated = parse(gated_raw), parse(updated_raw)
    g_text, u_text = normalized(gated), normalized(updated)
    out = {"identical": True, "reason": None, "gated_diff_sha256": sha256(g_text),
           "updated_diff_sha256": sha256(u_text), "dropped_hunks": {},
           "dropped_lock_changes": {}}
    reasons = []
    if g_text != u_text:
        main_files = parse(raw_diff(repo, old_base, main))
        paths = [p for p in dict.fromkeys([*gated, *updated]) if not is_lockfile(p)]
        for path in paths:
            reason, dropped = _compare_file(path, gated.get(path), updated.get(path),
                                            main_files.get(path))
            if reason:
                reasons.append(reason)
            elif dropped:
                out["dropped_hunks"][path] = dropped
    for path in dict.fromkeys(p for p in [*gated, *updated] if is_lockfile(p)):
        g = lock_delta(lock_at(repo, old_base, path), lock_at(repo, gated_head, path))
        u = lock_delta(lock_at(repo, main, path), lock_at(repo, updated_head, path))
        m = lock_delta(lock_at(repo, old_base, path), lock_at(repo, main, path))
        if not u <= g:
            reasons.append(f"{path}: the update changed packages the gate never saw: "
                           + _show(u - g))
        elif not (g - u) <= m:
            reasons.append(f"{path}: the update dropped the batch's own lock changes: "
                           + _show((g - u) - m))
        elif g - u:
            out["dropped_lock_changes"][path] = sorted(["".join(map(str, c)) for c in g - u])
    if reasons:
        out.update(identical=False, reason="; ".join(reasons))
    return out


# ------------------------------------------------------------------ verify


def gated_record(root: Path, bead: str, repo_name: str, repo: Path = None,
                 head: str = None) -> tuple:
    """(archive path, built record) of the bead's CLEAN gate in this repo.

    With ``repo`` and ``head``, the gate that covers ``head`` now: of the CLEAN
    records whose verdict head is an ancestor of ``head``, the one whose
    verdict head descends from every other's, so a re-gate (archived under a
    numbered name) supersedes the gate it replaced."""
    reasons, found = [], []
    for path in r5_merge_check.archives_for(root, bead, repo_name):
        if path.name == "verdict.json":
            continue  # an epic run's bare verdict names no base to compare from
        try:
            built = r5_record.build(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError) as exc:
            reasons.append(f"{path.name}: {exc}")
            continue
        verdict = built.get("verdict") or {}
        if built.get("bead") != bead or built.get("repo") != repo_name:
            continue
        if verdict.get("state") != "CLEAN" or not r5_record._full_sha(built.get("base")):
            reasons.append(f"{path.name}: verdict {verdict.get('state')}, base {built.get('base')}")
            continue
        if repo is None:
            return path, built
        gated = verdict.get("head_sha")
        if not (isinstance(gated, str) and r5_record._full_sha(gated)
                and git(repo, "cat-file", "-e", f"{gated}^{{commit}}",
                        check=False).returncode == 0):
            # an old gate whose branch was deleted and collected: skip it,
            # never let it stop the queue reaching a newer one
            reasons.append(f"{path.name}: the gated head {str(gated)[:12]} is not a commit "
                           f"in {repo_name}")
            continue
        if not is_ancestor(repo, gated, head):
            reasons.append(f"{path.name}: the gated head {str(gated)[:12]} is not in "
                           f"{head[:12]}: the update must merge main into the gated branch, "
                           "never rebase it")
            continue
        found.append((path, built))
    for path, built in reversed(found):
        mine = built["verdict"]["head_sha"]
        if all(is_ancestor(repo, b["verdict"]["head_sha"], mine) for _, b in found):
            return path, built
    if found:
        raise Refused(f"{bead}: the CLEAN gates in {repo_name} that {head[:12]} contains do "
                      "not descend from one another: " + ", ".join(p.name for p, _ in found))
    raise Refused(f"{bead}: no CLEAN gate record in {repo_name} to compare from"
                  + (f" ({'; '.join(reasons)})" if reasons else ""))


def main_tip(repo: Path) -> str:
    """``main@{upstream}`` as last fetched, else the local ``main``."""
    for ref in ("main@{upstream}", "main"):
        proc = subprocess.run(["git", "-C", str(repo), "rev-parse", "--verify", "--quiet",
                               f"{ref}^{{commit}}"], capture_output=True, text=True)
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()
    raise QueueError(f"{repo} has no main branch to check --main against")


def verify(root: Path, repo: Path, bead: str, head: str, main: str, steps_file: Path) -> dict:
    name = repo_name(repo)
    head = commit_of(repo, head)
    main = commit_of(repo, main)
    tip = main_tip(repo)
    if not is_ancestor(repo, main, tip):
        # a commit nobody reviewed, passed off as main, would leave its own
        # change out of the updated diff (security review)
        raise Refused(f"main {main[:12]} is not on main ({tip[:12]}): pass the main you "
                      "merged in, as fetched")
    path, built = gated_record(root, bead, name, repo, head)
    verdict = built["verdict"]
    gated_head = commit_of(repo, verdict["head_sha"])
    if not is_ancestor(repo, gated_head, head):
        raise Refused(f"the gated head {gated_head[:12]} is not in {head[:12]}: the update "
                      "must merge main into the gated branch, never rebase it")
    if not is_ancestor(repo, main, head):
        raise Refused(f"main {main[:12]} is not an ancestor of {head[:12]}: merge it in first")
    try:
        steps = json.loads(steps_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise QueueError(f"cannot read the round 0 steps {steps_file}: {exc}") from exc
    problems = r5_record._step_problems(steps)
    if problems:
        raise Refused("round 0 steps: " + "; ".join(problems))
    red = [s["name"] for s in steps if s["exit"] != 0]
    if red:
        raise Refused(f"round 0 on the updated tree is red: {', '.join(red)}; fix and re-gate")
    result = compare(repo, built["base"], gated_head, main, head)
    if not result["identical"]:
        raise Refused(f"the batch's change differs after the update, so it is re-gated: "
                      f"{result['reason']}")
    record = {
        "event": "merge_verified", "ts": now(), "bead": bead, "repo": name,
        "archive": path.name, "old_base": built["base"], "gated_head": gated_head,
        "gated_tree": verdict["tree_sha"], "main": main, "head_sha": head,
        "head_tree": git(repo, "rev-parse", f"{head}^{{tree}}").stdout.strip(),
        "comparison": result,
        "steps": steps,
    }
    out = root / ".claude" / VERIFIED_DIR / bead / f"{head}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    # written whole to a temp file, then linked into place: os.link never
    # replaces, and a write that fails leaves no half record to block a retry
    tmp = out.with_name(f".{out.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.link(tmp, out)
    except FileExistsError as exc:
        raise Refused(f"{out} exists already; it is never overwritten") from exc
    finally:
        tmp.unlink(missing_ok=True)
    record["path"] = str(out)
    return record


def repo_name(repo: Path) -> str:
    """The member a checkout or worktree belongs to: its common dir's parent."""
    common = git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()
    return Path(common).parent.name


# -------------------------------------------------------------------- lock


def lock_path(root: Path, repo: str) -> Path:
    return root / ".claude" / f"r5-merge-{repo}.lock"


def _age(data: dict) -> float:
    try:
        then = datetime.datetime.strptime(data["refreshed_at"], "%Y-%m-%dT%H:%M:%SZ")
    except (KeyError, TypeError, ValueError):
        return float("inf")
    return (datetime.datetime.now(UTC) - then.replace(tzinfo=UTC)).total_seconds()


def _write_lock(path: Path, data: dict) -> None:
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(tmp, path)


def lock(root: Path, action: str, repo: str, session: str | None) -> str:
    """acquire, release or status of the repo's merge lock. Every read and
    write happens under an exclusive ``flock`` on ``<lock>.mutex``, so two
    sessions reclaiming one lapsed lease cannot both win. A holder refreshes
    its lease by acquiring again; nothing else does."""
    path = lock_path(root, repo)
    if action != "status" and not session:
        raise Refused("--session is required (or $CLAUDE_CODE_SESSION_ID)")
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.with_name(path.name + ".mutex"), "a", encoding="utf-8") as mutex:
        fcntl.flock(mutex, fcntl.LOCK_EX)
        try:
            held = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            held = None
        except (OSError, ValueError):
            held = {}
        if held is not None and not isinstance(held, dict):
            held = {}  # not a lock this wrote: treated as unreadable, so lapsed
        if action == "status":
            return json.dumps(held) if held is not None else f"no merge lock for {repo}"
        if action == "release":
            if held is None:
                return f"no merge lock for {repo}"
            if held.get("session") != session:
                raise Refused(f"the merge lock for {repo} is held by {held.get('session')}, "
                              "not you")
            path.unlink()
            return f"released the merge lock for {repo}"
        # acquire: free, ours (a refresh) or a lapsed lease
        if held and held.get("session") != session and _age(held) <= LEASE_SECONDS:
            raise Refused(f"the merge lock for {repo} is held by {held.get('session')} "
                          f"since {held.get('acquired_at')}; wait, or rm {path} if it is stale")
        stamp = now()
        acquired = (held.get("acquired_at", stamp) if held and held.get("session") == session
                    else stamp)
        _write_lock(path, {"repo": repo, "session": session, "acquired_at": acquired,
                           "refreshed_at": stamp})
        return f"holding the merge lock for {repo}"


# --------------------------------------------------------------------- CLI


def main(argv: list) -> int:
    parser = argparse.ArgumentParser(prog="r5_merge_queue.py", description=__doc__.split("\n")[0])
    parser.add_argument("--root", type=Path,
                        help="the ecosystem root (verify, lock); the shim passes it")
    sub = parser.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("compare", help="compare the gated diff with the updated diff")
    c.add_argument("--repo", required=True, type=Path)
    for flag in ("--old-base", "--gated-head", "--main", "--updated-head"):
        c.add_argument(flag, required=True)
    c.add_argument("--json", action="store_true")
    v = sub.add_parser("verify", help="record merge_verified for an updated head")
    v.add_argument("--repo", required=True, type=Path)
    v.add_argument("--bead", required=True)
    v.add_argument("--head", required=True)
    v.add_argument("--main", required=True)
    v.add_argument("--steps", required=True, type=Path)
    v.add_argument("--json", action="store_true")
    k = sub.add_parser("lock", help="the per-repo merge lock")
    k.add_argument("action", choices=("acquire", "release", "status"))
    k.add_argument("--repo", required=True)
    k.add_argument("--session", default=os.environ.get("CLAUDE_CODE_SESSION_ID"))
    args = parser.parse_args(argv)
    if args.cmd != "compare" and args.root is None:
        parser.error(f"{args.cmd} needs --root")
    try:
        if args.cmd == "compare":
            repo = args.repo
            result = compare(repo, commit_of(repo, args.old_base), commit_of(repo, args.gated_head),
                             commit_of(repo, args.main), commit_of(repo, args.updated_head))
            if args.json:
                print(json.dumps(result, indent=2, sort_keys=True))
            else:
                print("identical" if result["identical"] else f"differs: {result['reason']}")
            return 0 if result["identical"] else 1
        if args.cmd == "verify":
            record = verify(args.root, args.repo, args.bead, args.head, args.main, args.steps)
            print(json.dumps(record, indent=2, sort_keys=True) if args.json
                  else f"merge_verified: {record['path']}")
            return 0
        print(lock(args.root, args.action, args.repo, args.session))
        return 0
    except Refused as exc:
        print(f"r5_merge_queue: refused: {exc}", file=sys.stderr)
        return 1
    except QueueError as exc:
        print(f"r5_merge_queue: could not run: {exc}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

"""Build, verify, re-pin and tear down a gate folder [opensrm-d7ky.1].

A gate folder is ``<eco>/.gates/<batch>/``: the gated repo as a worktree on its
branch, and every other member the gate reads as a DETACHED worktree at a
recorded SHA. Relative reads (``../nthlayer-common``, ``../opensrm``,
``parents[2] / "opensrm"``) then resolve inside the folder, to pinned inputs,
instead of to main checkouts another session can move mid-gate. The decision
and its reasons: ``docs/superpowers/decisions/gate-folders.md``.

Absolute roots do not follow the folder by themselves, so ``inputs.json``
records the environment a gate runs under, and ``env`` prints it as ``export``
lines.

Run through the workspace shim, which always passes ``--root``:

    .claude/bin/eco-gate.sh build <batch> --repo <member> --branch <branch> [--create-from <ref>]
                                  [--pin <member>=<sha>]... [--with <member>]... [--json]
    .claude/bin/eco-gate.sh build <batch>-merge --repo <member> --at <sha> [--pin ...]... [--json]
    .claude/bin/eco-gate.sh verify <batch> [--json]
    .claude/bin/eco-gate.sh env <batch>
    .claude/bin/eco-gate.sh repin <batch> <member> <sha> [--json]
    .claude/bin/eco-gate.sh scratch <batch>
    .claude/bin/eco-gate.sh scratch-remove <batch>
    .claude/bin/eco-gate.sh postcheck <batch> --head <sha> [--json]
    .claude/bin/eco-gate.sh teardown <batch>

The provenance pass mutates code to run its kill checks. It does that in a
scratch copy, ``scratch``: a throwaway detached worktree of the gated head at
``<folder>/<repo>.scratch``, a sibling of the pinned inputs, so its relative
reads resolve inside the folder as the gate worktree's do. ``scratch-remove``
throws it away, mutations and all, and ``postcheck`` then confirms the gate
worktree is on its branch, at the gated head, clean, and the scratch copy gone
(opensrm-d7ky.4; opensrm-boar left the gate worktree detached, and the next
commit missed the branch).

``build --at <sha>`` makes the merge queue's folder (opensrm-d7ky.8): the gated
repo detached at a commit, the updated head of a branch that merged ``main``,
since the branch itself stays checked out in the gate's folder and git checks a
branch out in one worktree only. ``verify`` then checks ``gated-at`` in place of
``gated-branch``, and ``postcheck`` refuses it: there is no branch to be on.

An input with no ``--pin`` is pinned at its main checkout's upstream
(``main@{upstream}``) as last fetched: fetch first, this tool does not touch
the network.

Standard library only, Python 3.9+ (the shim runs the system ``python3``), so
``pyproject.toml`` is read line by line rather than with ``tomllib``.

Exit codes: 0 ok, 1 a verify check failed, 2 usage error, 3 refused (a
precondition did not hold, or a git step failed). A refused precondition
changes nothing, since every command checks before it acts, and a build that
fails part-way removes the worktrees it made. A git step failing in the
middle of ``teardown`` or ``repin`` can leave the folder half-changed: re-run
the command, which takes it from where it stopped.
A crash is a traceback and exit 1, never 3, so a test can tell a refusal from
a crash.
"""

from __future__ import annotations

import argparse
import datetime
import fcntl
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

EXIT_OK = 0
EXIT_FAIL = 1
EXIT_USAGE = 2
EXIT_REFUSED = 3

GATES_DIR = ".gates"
INPUTS_FILE = "inputs.json"
INPUTS_VERSION = 1
SCRATCH_SUFFIX = ".scratch"

# What a gate in each member reads from other members, from the inputs table
# in gate-folders.md. The front door is an input everywhere because the gate
# tooling (the .claude/bin shims) runs from it.
INPUTS = {
    "opensrm": ["nthlayer-common", "nthlayer"],
    "nthlayer-common": ["opensrm", "nthlayer"],
    "nthlayer-generate": ["nthlayer-common", "opensrm", "nthlayer"],
    "nthlayer-core": ["nthlayer-common", "opensrm", "nthlayer"],
    "nthlayer-workers": ["nthlayer-common", "opensrm", "nthlayer"],
    "nthlayer-bench": ["nthlayer-common", "opensrm", "nthlayer"],
    "nthlayer-override-adapter": ["nthlayer-common", "opensrm", "nthlayer"],
    "nthlayer": [
        "nthlayer-core",
        "nthlayer-workers",
        "nthlayer-bench",
        "nthlayer-generate",
        "nthlayer-common",
        "opensrm",
        # test/test_jmy18_smoke.py imports it; override-binding-smoke.yml
        # installs ../nthlayer-override-adapter
        "nthlayer-override-adapter",
    ],
}
MEMBERS = tuple(INPUTS)

# The examples the schema-vs-parser seam test reads; an opensrm pin without
# them would make that test error at collection.
SPEC_EXAMPLES = ("spec", "v2", "examples", "services")


class GateError(Exception):
    """A refusal or failed step, reported as one ``eco-gate:`` line."""


def git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(
        ["git", "-C", str(cwd), *args], capture_output=True, text=True
    )
    if check and proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip().splitlines()
        raise GateError(f"git {' '.join(args)} in {cwd}: {detail[-1] if detail else 'failed'}")
    return proc


def now() -> str:
    # timezone.utc, not datetime.UTC (3.11+): the shim runs the system python3.
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: UP017


def check_batch(batch: str) -> str:
    allowed = set("abcdefghijklmnopqrstuvwxyz0123456789.-_")
    if not batch or batch[0] in ".-" or not set(batch) <= allowed:
        raise GateError(f"batch {batch!r}: use lowercase letters, digits, '.', '-', '_'")
    return batch


def check_member(name: str) -> str:
    if name not in MEMBERS:
        raise GateError(f"{name!r} is not a member ({', '.join(MEMBERS)})")
    return name


def folder_of(root: Path, batch: str) -> Path:
    return root / GATES_DIR / check_batch(batch)


def read_inputs(folder: Path) -> dict:
    path = folder / INPUTS_FILE
    try:
        data = json.loads(path.read_text())
    except FileNotFoundError:
        raise GateError(f"{path} does not exist: not a gate folder") from None
    except json.JSONDecodeError as exc:
        raise GateError(f"{path} is not valid JSON: {exc}") from None
    gated = data.get("gated") if isinstance(data, dict) else None
    if (not isinstance(gated, dict) or not {"repo", "branch"} <= set(gated)
            or not isinstance(data.get("inputs"), dict)
            or not isinstance(data.get("history", []), list)):
        raise GateError(f"{path} is not an inputs.json this tool wrote")
    return data


def write_inputs(folder: Path, data: dict) -> None:
    path = folder / INPUTS_FILE
    tmp = folder / f".{INPUTS_FILE}.{os.getpid()}.tmp"  # unique per writer
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    tmp.replace(path)


def resolve_commit(repo: Path, ref: str) -> str:
    proc = git(repo, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}", check=False)
    if proc.returncode != 0:
        raise GateError(f"{ref!r} is not a commit in {repo} (fetch first?)")
    return proc.stdout.strip()


def default_pin(repo: Path) -> tuple:
    """(sha, source): the main checkout's upstream as last fetched, else its
    local main, which may hold unpushed work, so that fallback is said aloud."""
    proc = git(repo, "rev-parse", "--verify", "--quiet", "main@{upstream}^{commit}", check=False)
    if proc.returncode == 0:
        return proc.stdout.strip(), "upstream"
    print(f"eco-gate: {repo.name} main has no upstream; pinning local main", file=sys.stderr)
    return resolve_commit(repo, "main"), "local-main"


def names_folder(state: Path, folder: Path) -> bool:
    """Whether a gate state file names the folder or a path inside it.

    The folder's own spelling anywhere in the text matches (states name paths
    inside command strings too), and every absolute path string in the JSON is
    also resolved, so a spelling through a symlinked root matches. A string
    that cannot be resolved counts as a match: refusing is the safe side."""
    text = state.read_text(errors="replace")
    if f'"{folder}"' in text or f"{folder}/" in text:
        return True
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return False
    stack = [data]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
        elif isinstance(item, str) and item.startswith("/"):
            try:
                path = Path(item).resolve()
            except (OSError, ValueError, RuntimeError):
                return True
            if path == folder or folder in path.parents:
                return True
    return False


def gate_env(folder: Path, members: list) -> dict:
    env = {"NTHLAYER_ECOSYSTEM_ROOT": str(folder)}
    if "opensrm" in members:
        env["OPENSRM_SPEC_DIR"] = str(folder / "opensrm")
    if "nthlayer" in members:
        env["NTHLAYER_FRONT_DOOR"] = str(folder / "nthlayer")
    return env


def pyproject_reads(pyproject: Path) -> tuple:
    """(sibling path sources, opensrm_spec_dir values) declared in a pyproject.

    Line-based, because the shim's Python may predate tomllib. A source is any
    ``path = "../<name>"``; the spec dir is ``opensrm_spec_dir = "<value>"``.
    """
    sources, spec_dirs = [], []
    if not pyproject.is_file():
        return sources, spec_dirs
    for raw in pyproject.read_text().splitlines():
        line = raw.split("#", 1)[0]
        marker = 'path = "../'
        if marker in line:
            rest = line.split(marker, 1)[1]
            sources.append(rest.split('"', 1)[0].rstrip("/"))
        key, sep, value = line.partition("=")
        if sep and key.strip() == "opensrm_spec_dir":
            spec_dirs.append(value.strip().strip('"'))
    return sources, spec_dirs


# --- verify ---------------------------------------------------------------


def verify(root: Path, batch: str, as_json: bool = False) -> int:
    """Check the folder against inputs.json. Each check has a stable id, which
    ``--json`` reports as ``{"ok": bool, "checks": [{"id", "ok", "detail"}]}``."""
    folder = folder_of(root, batch)
    data = read_inputs(folder)
    gated = data["gated"]["repo"]
    branch = data["gated"]["branch"]
    inputs = data["inputs"]
    pinned = set(inputs) | {gated}
    checks = []

    def record(check_id: str, passed: bool, detail: str) -> None:
        checks.append({"id": check_id, "ok": passed, "detail": detail})
        if not as_json:
            print(f"  {'ok  ' if passed else 'FAIL'}  {detail}",
                  file=sys.stdout if passed else sys.stderr)

    head = git(folder / gated, "symbolic-ref", "--quiet", "--short", "HEAD", check=False)
    if branch is None:
        # a merge folder (build --at): the gated repo detached at a commit
        want = data["gated"].get("at")
        actual = git(folder / gated, "rev-parse", "HEAD", check=False).stdout.strip()
        at = head.returncode != 0 and actual == want
        record("gated-at", at, f"{gated} is detached at {str(want)[:12]}" if at else
               f"{gated} is not detached at {str(want)[:12]} (HEAD: "
               f"{head.stdout.strip() or actual[:12] or '?'})")
    else:
        on_branch = head.stdout.strip() == branch
        record("gated-branch", on_branch, f"{gated} is on {branch}" if on_branch else
               f"{gated} is not on {branch} (HEAD: {head.stdout.strip() or 'detached'})")

    for member, sha in sorted(inputs.items()):
        if not (folder / member).is_dir():
            record(f"input:{member}", False, f"{member} is missing from the folder")
            continue
        actual = git(folder / member, "rev-parse", "HEAD", check=False).stdout.strip()
        attached = git(folder / member, "symbolic-ref", "--quiet", "HEAD", check=False)
        if actual != sha:
            record(f"input:{member}", False,
                   f"{member} is at {actual[:12] or '?'}, inputs.json pins {sha[:12]}")
        elif attached.returncode == 0:
            record(f"input:{member}", False, f"{member} is on a branch; an input must be detached")
        else:
            record(f"input:{member}", True, f"{member} pinned at {sha[:12]}")

    sources, spec_dirs = pyproject_reads(folder / gated / "pyproject.toml")
    for name in sources:
        resolved = name in pinned and (folder / name).is_dir()
        record(f"source:{name}", resolved, f"../{name} resolves to the folder's {name}"
               if resolved else f"../{name} is read by {gated} but not pinned in the folder")
    for value in spec_dirs:
        target = (folder / gated / value).resolve()
        inside = target == (folder / "opensrm").resolve() and "opensrm" in pinned
        record(f"spec-dir:{value}", inside, f"opensrm_spec_dir {value} resolves to the folder's opensrm"
               if inside else f"opensrm_spec_dir {value} resolves to {target}, not the folder's opensrm")

    if "opensrm" in pinned:
        examples = folder.joinpath("opensrm", *SPEC_EXAMPLES)
        # the archetype test reads .yaml and .yml (test_manifest_v2_archetypes.py)
        present = examples.is_dir() and any(
            p.suffix in (".yaml", ".yml") for p in examples.iterdir())
        record("spec-examples", present, "the pinned opensrm has the v2 service examples"
               if present else f"{examples} has no *.yaml or *.yml: the archetype test would not collect")

    env = data.get("env", {})
    for key, value in sorted(env.items()):
        inside = Path(value) == folder or folder in Path(value).parents
        record(f"env:{key}", inside and Path(value).exists(), f"{key}={value}")

    failed = [c for c in checks if not c["ok"]]
    if as_json:
        print(json.dumps({"ok": not failed, "checks": checks}, indent=2))
    elif failed:
        print(f"eco-gate: {folder} FAILED {len(failed)} check(s)", file=sys.stderr)
    return EXIT_FAIL if failed else EXIT_OK


# --- build ----------------------------------------------------------------


def build(root: Path, args: argparse.Namespace) -> int:
    folder = folder_of(root, args.batch)
    gated = check_member(args.repo)
    pins = {}
    for item in args.pin:
        member, sep, ref = item.partition("=")
        if not sep or not ref:
            raise GateError(f"--pin {item!r}: expected <member>=<sha>")
        pins[check_member(member)] = ref
    wanted = list(INPUTS[gated])
    for extra in args.with_:
        if check_member(extra) not in wanted and extra != gated:
            wanted.append(extra)
    stray = set(pins) - set(wanted)
    if stray:
        raise GateError(f"--pin names {', '.join(sorted(stray))}, not an input of {gated}")
    for member in [gated, *wanted]:
        if not (root / member / ".git").exists():
            raise GateError(f"{root / member} is not a git checkout")
    if folder.exists():
        raise GateError(f"{folder} already exists; tear it down first")
    if args.at is not None and args.create_from:
        raise GateError("--create-from goes with --branch, not --at")
    at = resolve_commit(root / gated, args.at) if args.at is not None else None

    shas, sources = {}, {}
    for member in wanted:
        repo = root / member
        if member in pins:
            shas[member], sources[member] = resolve_commit(repo, pins[member]), "pin"
        else:
            shas[member], sources[member] = default_pin(repo)

    (root / GATES_DIR).mkdir(exist_ok=True)
    try:
        folder.mkdir()  # not exist_ok: a concurrent build of the same batch loses here
    except FileExistsError:
        raise GateError(f"{folder} already exists; tear it down first") from None
    created = []  # (main checkout, worktree path), for rollback
    try:
        gated_repo = root / gated
        has_branch = args.branch is not None and git(
            gated_repo, "rev-parse", "--verify", "--quiet",
            f"refs/heads/{args.branch}", check=False).returncode == 0
        if args.at is not None:
            # the merge queue's folder: the updated head detached, since the
            # branch stays checked out in the gate's own folder (opensrm-d7ky.8)
            git(gated_repo, "worktree", "add", "--quiet", "--detach", str(folder / gated), at)
        elif has_branch:
            git(gated_repo, "worktree", "add", "--quiet", str(folder / gated), args.branch)
        elif args.create_from:
            git(gated_repo, "worktree", "add", "--quiet", "-b", args.branch,
                str(folder / gated), args.create_from)
        else:
            raise GateError(f"branch {args.branch} does not exist in {gated}; "
                            "pass --create-from <ref> to create it")
        created.append((gated_repo, folder / gated))
        for member in wanted:
            git(root / member, "worktree", "add", "--quiet", "--detach",
                str(folder / member), shas[member])
            created.append((root / member, folder / member))
        write_inputs(folder, {
            "version": INPUTS_VERSION,
            "batch": args.batch,
            "folder": str(folder),
            "created": now(),
            "gated": ({"repo": gated, "branch": None, "at": at} if args.at is not None
                      else {"repo": gated, "branch": args.branch}),
            "inputs": shas,
            "pin_sources": sources,
            "env": gate_env(folder, [gated, *wanted]),
            "history": [],
        })
    except BaseException:
        for repo, path in reversed(created):
            git(repo, "worktree", "remove", "--force", str(path), check=False)
        (folder / INPUTS_FILE).unlink(missing_ok=True)
        if folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()
        raise

    print(f"eco-gate: built {folder}", file=sys.stderr)
    return verify(root, args.batch, args.json)


# --- env, repin, teardown ---------------------------------------------------


def print_env(root: Path, batch: str) -> int:
    data = read_inputs(folder_of(root, batch))
    for key, value in sorted(data.get("env", {}).items()):
        print(f"export {key}={shlex.quote(value)}")
    return EXIT_OK


def repin(root: Path, batch: str, member: str, ref: str, as_json: bool = False) -> int:
    folder = folder_of(root, batch)
    data = read_inputs(folder)
    if member not in data["inputs"]:
        raise GateError(f"{member} is not a pinned input of {batch} "
                        f"(inputs: {', '.join(sorted(data['inputs']))})")
    # one repin at a time per folder: the read-modify-write of inputs.json
    lock = os.open(folder, os.O_RDONLY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return _repin_locked(root, batch, folder, member, ref, as_json)
    finally:
        os.close(lock)


def _repin_locked(root: Path, batch: str, folder: Path, member: str, ref: str,
                  as_json: bool) -> int:
    data = read_inputs(folder)
    worktree = folder / member
    if git(worktree, "status", "--porcelain").stdout.strip():
        raise GateError(f"{worktree} has uncommitted changes; refusing to move it")
    sha = resolve_commit(worktree, ref)
    previous = data["inputs"][member]
    git(worktree, "checkout", "--quiet", "--detach", sha)
    data["inputs"][member] = sha
    data.setdefault("history", []).append({"at": now(), "member": member, "from": previous, "to": sha})
    write_inputs(folder, data)
    print(f"eco-gate: {member} re-pinned {previous[:12]} -> {sha[:12]}; re-run round 0",
          file=sys.stderr)
    return verify(root, batch, as_json)


def scratch_path(folder: Path, gated: str) -> Path:
    return folder / f"{gated}{SCRATCH_SUFFIX}"


def make_scratch(root: Path, batch: str) -> int:
    """Create the scratch copy and print its path on stdout."""
    folder = folder_of(root, batch)
    lock = os.open(folder if folder.is_dir() else root, os.O_RDONLY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = read_inputs(folder)
        gated = data["gated"]["repo"]
        path = scratch_path(folder, gated)
        if data.get("scratch") is not None or path.exists():
            raise GateError(f"{path} already exists; scratch-remove it first")
        worktree = folder / gated
        if git(worktree, "status", "--porcelain").stdout.strip():
            raise GateError(f"{worktree} has uncommitted changes; the scratch copy is made "
                            "from a commit, so commit first")
        head = resolve_commit(worktree, "HEAD")
        git(root / gated, "worktree", "add", "--quiet", "--detach", str(path), head)
        data["scratch"] = {"path": str(path), "head": head, "created": now()}
        try:
            write_inputs(folder, data)
        except BaseException:
            git(root / gated, "worktree", "remove", "--force", str(path), check=False)
            raise
    finally:
        os.close(lock)
    print(f"eco-gate: scratch copy of {gated} at {head[:12]}", file=sys.stderr)
    print(path)
    return EXIT_OK


def remove_scratch(root: Path, batch: str) -> int:
    """Throw the scratch copy away. Dirt there is the point of it, so --force."""
    folder = folder_of(root, batch)
    lock = os.open(folder if folder.is_dir() else root, os.O_RDONLY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = read_inputs(folder)
        gated = data["gated"]["repo"]
        path = scratch_path(folder, gated)
        if data.get("scratch") is None and not path.exists():
            print(f"eco-gate: {batch} has no scratch copy", file=sys.stderr)
            return EXIT_OK
        _drop_scratch(root, gated, path)
        data.pop("scratch", None)
        write_inputs(folder, data)
    finally:
        os.close(lock)
    print(f"eco-gate: removed {path}", file=sys.stderr)
    return EXIT_OK


def _drop_scratch(root: Path, gated: str, path: Path) -> None:
    if path.exists():
        git(root / gated, "worktree", "remove", "--force", str(path), check=False)
    if path.exists():
        # not a registered worktree (a copy someone made by hand): refuse
        # rather than rm -rf a directory this tool cannot vouch for
        raise GateError(f"{path} is not a worktree of {gated}; remove it by hand")
    git(root / gated, "worktree", "prune")


def postcheck(root: Path, batch: str, head: str, as_json: bool = False) -> int:
    """After the provenance pass: the gate worktree on its branch at the gated
    head and clean, and the scratch copy gone. Same report shape as verify."""
    folder = folder_of(root, batch)
    data = read_inputs(folder)
    gated = data["gated"]["repo"]
    branch = data["gated"]["branch"]
    if branch is None:
        raise GateError(f"{folder} is a merge folder (build --at): it has no branch to check")
    worktree = folder / gated
    checks = []

    def record(check_id: str, passed: bool, detail: str) -> None:
        checks.append({"id": check_id, "ok": passed, "detail": detail})
        if not as_json:
            print(f"  {'ok  ' if passed else 'FAIL'}  {detail}",
                  file=sys.stdout if passed else sys.stderr)

    want = resolve_commit(root / gated, head)
    ref = git(worktree, "symbolic-ref", "--quiet", "HEAD", check=False).stdout.strip()
    record("gated-on-branch", ref == f"refs/heads/{branch}",
           f"{gated} is on {branch}" if ref == f"refs/heads/{branch}"
           else f"{gated} is not on {branch} (HEAD: {ref or 'detached'})")
    actual = git(worktree, "rev-parse", "HEAD", check=False).stdout.strip()
    record("gated-at-head", actual == want, f"{gated} is at {actual[:12] or '?'}"
           + ("" if actual == want else f", the gated head is {want[:12]}"))
    dirty = git(worktree, "status", "--porcelain", check=False).stdout.strip()
    record("gated-clean", not dirty, f"{gated} is clean" if not dirty
           else f"{gated} has changes: {' '.join(dirty.split())[:200]}")
    path = scratch_path(folder, gated)
    gone = data.get("scratch") is None and not path.exists()
    record("scratch-gone", gone, "no scratch copy" if gone
           else f"{path} is still there; scratch-remove it")

    failed = [c for c in checks if not c["ok"]]
    if as_json:
        print(json.dumps({"ok": not failed, "checks": checks}, indent=2))
    elif failed:
        print(f"eco-gate: {folder} postcheck FAILED {len(failed)} check(s)", file=sys.stderr)
    return EXIT_FAIL if failed else EXIT_OK


def teardown(root: Path, batch: str) -> int:
    """Remove the folder's worktrees and the folder.

    Every check runs before anything is removed, so a refusal leaves the folder
    as it was. A folder with no inputs.json (a build interrupted before it
    wrote one) is recovered from the member worktrees it holds."""
    folder = folder_of(root, batch)
    if not folder.is_dir():
        raise GateError(f"{folder} does not exist")
    if (folder / INPUTS_FILE).exists():
        data = read_inputs(folder)
        members = [data["gated"]["repo"], *sorted(data["inputs"])]
    else:
        members = sorted(p.name for p in folder.iterdir() if p.name in MEMBERS)
    scratches = {scratch_path(folder, m).name: m for m in members}
    for state in sorted((root / ".claude").glob("r5-active-*.json")):
        if names_folder(state, folder):
            raise GateError(f"{state} names {folder}; archive that gate first")
    # a crashed write_inputs leaves its .inputs.json.<pid>.tmp: ours, removable
    ours = {INPUTS_FILE, *members, *scratches}
    stale = [p for p in folder.iterdir()
             if p.name.startswith(f".{INPUTS_FILE}.") and p.name.endswith(".tmp")]
    leftover = sorted(p.name for p in folder.iterdir()
                      if p.name not in ours and p not in stale)
    if leftover:
        raise GateError(f"{folder} also holds {', '.join(leftover)}, which this tool "
                        "did not make; remove them, then tear down")
    for member in members:
        path = folder / member
        if path.is_dir() and git(path, "status", "--porcelain").stdout.strip():
            raise GateError(f"{path} has uncommitted changes; commit or discard them first")
    for name, member in scratches.items():
        _drop_scratch(root, member, folder / name)  # throwaway by design: --force
    for member in members:
        path = folder / member
        if path.is_dir():
            git(root / member, "worktree", "remove", str(path))
        # a worktree whose directory is already gone is still registered;
        # prune it, or the next build of this batch is refused
        git(root / member, "worktree", "prune")
    for tmp in stale:
        tmp.unlink()
    (folder / INPUTS_FILE).unlink(missing_ok=True)
    folder.rmdir()
    print(f"eco-gate: removed {folder}", file=sys.stderr)
    return EXIT_OK


# --- CLI ------------------------------------------------------------------


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="eco-gate", description=__doc__.split("\n\n")[0])
    p.add_argument("--root", required=True, type=Path, help="the ecosystem root")
    p.add_argument("--json", action="store_true",
                   help="build, verify, repin and postcheck report their checks as JSON on "
                        "stdout (also accepted after the subcommand)")
    sub = p.add_subparsers(dest="command", required=True)

    def json_flag(cmd: argparse.ArgumentParser) -> None:
        # SUPPRESS: unset here leaves the top-level value standing, so
        # `--json build` and `build --json` both work
        cmd.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                         help="report the checks as JSON on stdout")

    b = sub.add_parser("build", help="create the folder, write inputs.json, verify")
    b.add_argument("batch")
    json_flag(b)
    b.add_argument("--repo", required=True, help="the gated member")
    where = b.add_mutually_exclusive_group(required=True)
    where.add_argument("--branch", help="the branch under gate")
    where.add_argument("--at", metavar="SHA",
                       help="the gated repo detached at this commit instead: the merge "
                            "queue's <batch>-merge folder (opensrm-d7ky.8)")
    b.add_argument("--create-from", help="create --branch from this ref if it does not exist")
    b.add_argument("--pin", action="append", default=[], metavar="MEMBER=SHA")
    b.add_argument("--with", dest="with_", action="append", default=[], metavar="MEMBER",
                   help="pin another member beyond the gated repo's inputs")

    json_flag(sub.add_parser("verify", help="re-check the folder against inputs.json"))
    sub.choices["verify"].add_argument("batch")
    for name, text in (("env", "print the gate's environment as export lines"),
                       ("scratch", "make a throwaway copy of the gated head for mutations"),
                       ("scratch-remove", "throw the scratch copy away"),
                       ("teardown", "remove the folder's worktrees and the folder")):
        sub.add_parser(name, help=text).add_argument("batch")

    c = sub.add_parser("postcheck", help="after provenance: the gate worktree on its "
                       "branch at the gated head and clean, the scratch copy gone")
    c.add_argument("batch")
    json_flag(c)
    c.add_argument("--head", required=True, help="the commit the gate is at")

    r = sub.add_parser("repin", help="move one input to another commit")
    r.add_argument("batch")
    r.add_argument("member")
    r.add_argument("sha")
    json_flag(r)
    return p


def main(argv: list = None) -> int:
    args = parser().parse_args(argv)
    root = args.root.resolve()
    commands = {
        "build": lambda: build(root, args),
        "verify": lambda: verify(root, args.batch, args.json),
        "env": lambda: print_env(root, args.batch),
        "repin": lambda: repin(root, args.batch, args.member, args.sha, args.json),
        "scratch": lambda: make_scratch(root, args.batch),
        "scratch-remove": lambda: remove_scratch(root, args.batch),
        "postcheck": lambda: postcheck(root, args.batch, args.head, args.json),
        "teardown": lambda: teardown(root, args.batch),
    }
    if args.command not in commands:  # a parser entry with no handler
        raise AssertionError(f"eco-gate: no handler for {args.command!r}")
    try:
        return commands[args.command]()
    except GateError as exc:
        print(f"eco-gate: {exc}", file=sys.stderr)
        return EXIT_REFUSED


if __name__ == "__main__":
    sys.exit(main())

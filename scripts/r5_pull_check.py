#!/usr/bin/env python3
"""Refuse moving a main checkout that another session's live gate reads [opensrm-pt22].

CLAUDE.md ("Parallel lanes") says to pull a member's main checkout only
between gates. That rule was advisory: on 2026-12-18 a lane pulled the opensrm
main checkout while another session's gate held the opensrm lock, the lock
listing in the same command as the pull and nothing making the pull wait on
it. A pull can also change ANOTHER repo's gate inputs: consumers import
``../nthlayer-common`` from its main checkout, nthlayer-common's tests read the
spec from ``../opensrm``, and every gate runs ``nthlayer/scripts/*.py`` from
the front door's main checkout. A gate whose inputs move under it produces a
clean record for a tree it never tested (the opensrm-p3bm failure mode).

The workspace's PreToolUse hook ``.claude/hooks/r5-pull-gate.sh`` runs
``hook``; like the merge hook (``r5_merge_check.py``) it guards against a
mistake, not a deliberate act.

What it refuses: a ``git`` command whose subcommand moves a checkout (``pull``,
``merge``, ``rebase``, ``reset``, ``checkout``, ``switch``) aimed at a member's
MAIN checkout, while a live lock held by another session belongs to a repo
whose gate reads that checkout. A sibling worktree is never guarded, and
neither is a directory outside the ecosystem.

- **Which directory.** ``git -C <dir>`` (cumulative, as git applies it), else
  the session's cwd from the hook payload, changed by each ``cd``, ``pushd``
  and ``popd`` before the command in the same line, in order. A subshell's ``cd`` is read as if it
  stayed in force: a miss is possible after ``(cd x); git pull``, a false
  refusal after ``(cd main); cd worktree``. A directory it cannot know (a
  ``$VAR``, ``--git-dir``/``--work-tree``) is refused whenever any foreign
  live lock exists.
- **Which command.** ``git`` bare or after assignments; behind a known
  wrapper (``WRAPPERS``: ``env``, ``sudo``, ``timeout`` ...), its directory
  UNKNOWN when the wrapper has options (``env -C dir`` moves it); named later
  in any other command, UNKNOWN; the command line a shell's ``-c`` or
  ``eval`` runs, read as a line of its own, wrapped or not (``_nested``);
  and, last, any word that holds ``git`` and a moving subcommand
  (``ssh host 'git pull'``), UNKNOWN (``_names_a_move``), except in the
  arguments of ``PROSE_COMMANDS`` (``bd``, ``gh`` and search tools such as
  ``grep`` and ``rg``), which name git without running it.
- **Main checkout.** Its top level sits directly under the ecosystem root and
  its ``.git`` is a directory (a linked worktree has a ``.git`` file).
- **Which gates read it** (``reads``), derived from the repos, never a hand
  list: the gated repo itself; the front door, because every gate runs its
  scripts through ``.claude/bin`` shims (``FRONT_DOOR_FORMS``);
  every member a ``"../<member>"`` path names in the gated repo's
  ``pyproject.toml`` (uv path sources) or any of its ``conftest.py`` files
  (nthlayer-common's ``opensrm_spec_dir`` default); and every member when its
  tests read ``NTHLAYER_ECOSYSTEM_ROOT`` (the front door's seam tests read the
  siblings' main checkouts). A repo whose files cannot be read reads
  everything.
- **Live.** A lock counts until ``r5-lock.sh``'s absolute TTL
  (``ABSOLUTE_TTL_SECONDS``), not only its lease: a reviewer often runs longer
  than the 15-minute lease without a refresh, so a lease-stale lock is still,
  most often, a gate in flight. A dead supervisor's lock is cleared by the
  owner (``rm .claude/r5-supervisor-<repo>.lock``). A lock, a timestamp or a
  constant that cannot be read counts as live: a guard that fails open is the
  pull it exists to stop.
- **Another session.** The lock's ``session_id`` differs from the payload's.
  With no session id in the payload, every lock is another session's.

Remaining race: a lock taken between this check and the pull (seconds).

Standard library only, like the other R5 scripts; it reads commands with
``shell_scan.py``.
"""
from __future__ import annotations

import datetime
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import shell_scan  # noqa: E402  (sibling script)

MOVING_SUBCOMMANDS = ("pull", "merge", "rebase", "reset", "checkout", "switch")
# git's global options that take the next word as their value (git(1)).
VALUE_OPTIONS = ("-C", "-c", "--git-dir", "--work-tree", "--namespace",
                 "--exec-path", "--config-env", "--super-prefix")
# Options that point git at another repository: the target cannot be known.
ELSEWHERE_OPTIONS = ("--git-dir", "--work-tree")
# Commands that run the command after them (and their options).
WRAPPERS = ("env", "sudo", "command", "builtin", "time", "timeout", "nice", "nohup",
            "exec", "xargs", "stdbuf", "ionice", "chrt", "doas")
# Commands whose arguments are prose (bead notes, PR bodies), never run.
PROSE_COMMANDS = ("bd", "gh", "grep", "egrep", "fgrep", "rg", "ag", "ack")
# Shells whose -c argument is a command line of its own (bash(1), OPTIONS).
SHELLS = ("bash", "sh", "dash", "zsh", "ksh")
LOCK_PREFIX = "r5-supervisor-"
LOCK_SUFFIX = ".lock"
NAME_CHARS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_.")
UNKNOWN = None  # a target directory the check cannot resolve
# How a .claude/bin shim names the front door's scripts: "$ROOT/nthlayer/scripts/"
# or, overridable, "${NTHLAYER_FRONT_DOOR:-$ROOT/nthlayer}/scripts/".
FRONT_DOOR_FORMS = ("/nthlayer/scripts/", "/nthlayer}/scripts/")


# ------------------------------------------------------------ commands

def _resolve(base: Path | None, word: str, logical: bool = False) -> Path | None:
    """A directory word resolved against ``base``, or UNKNOWN. ``logical``
    folds ``..`` textually, as bash's ``cd`` does (bash(1), cd: ``-L`` is the
    default); ``git -C`` changes directory physically, so it does not."""
    if base is UNKNOWN or "$" in word or "`" in word:
        return UNKNOWN
    path = Path(os.path.expanduser(word))
    path = path if path.is_absolute() else base / path
    return Path(os.path.normpath(path)) if logical else path


def _cd_target(here: Path | None, args: list) -> Path | None:
    """Where ``cd`` (args[0] onwards) goes: its options (``-L``, ``-P``, ``-e``,
    ``-@``) and ``--`` skipped; ``cd -`` (OLDPWD) and a ``-P`` (physical) cd
    are UNKNOWN, since the check sees neither OLDPWD nor symlinks; no
    directory means HOME."""
    words = args[1:]
    physical = False
    while words and words[0].startswith("-") and words[0] != "-":
        physical = physical or words[0] != "--" and "P" in words[0]
        done = words[0] == "--"
        words = words[1:]
        if done:
            break
    if words and words[0] == "-":
        return UNKNOWN
    target = _resolve(here, words[0] if words else "~", logical=not physical)
    return UNKNOWN if physical else target


def _is_assignment(word: str) -> bool:
    """A ``NAME=value`` word (bash(1), PARAMETERS)."""
    name, eq, _ = word.partition("=")
    return bool(eq) and bool(name) and (name[0].isalpha() or name[0] == "_") and \
        all(c.isalnum() or c == "_" for c in name)


def git_at(args: list) -> tuple[int, bool] | None:
    """Where ``git`` starts in a simple command's arguments, and whether its
    directory can be trusted, or None when the command names no git.

    - Bare, or after leading assignments (``PYTHONDONTWRITEBYTECODE=1 git``):
      exact.
    - Behind a run of known wrappers (``WRAPPERS``): the first word named
      ``git`` after them, exact only when no word between starts with ``-``.
      A wrapper option can take a value (``sudo -u rob``) or change the
      directory (GNU ``env -C dir``, ``sudo -D dir``), which no list here can
      know, so a wrapper with options makes the directory UNKNOWN.
    - Anywhere later in any other command (an unknown wrapper, or ``echo git
      pull``): UNKNOWN. That refuses ``echo git pull`` while a foreign lock
      lives, which is cheaper than missing an unlisted wrapper.

    A quoted ``'git pull'`` is one word, named ``git pull``, and runs no git."""
    i = 0
    while i < len(args) and _is_assignment(args[i]):
        i += 1
    if i < len(args) and Path(args[i]).name == "git":
        return i, True
    gits = [j for j in range(i + 1, len(args)) if Path(args[j]).name == "git"]
    if not gits:
        return None
    j = gits[0]
    if i < len(args) and Path(args[i]).name in WRAPPERS:
        return j, not any(w.startswith("-") for w in args[i:j])
    return j, False


def _nested(args: list) -> tuple[str, bool] | None:
    """The command line a shell's ``-c`` (bash(1), OPTIONS) or ``eval`` runs,
    and whether its directory can be trusted, or None.

    The shell or ``eval`` may stand after leading assignments and known
    wrappers (``FOO=1 sudo bash -c``); behind a wrapper with options the
    directory is UNKNOWN, as in ``git_at``. ``-c`` may be clustered with other
    short options (``bash -lc``, ``sh -ec``); the line is the first word after
    the options, ``--`` skipped."""
    i = 0
    while i < len(args) and _is_assignment(args[i]):
        i += 1
    exact = True
    if i < len(args) and Path(args[i]).name in WRAPPERS:
        shells = [k for k in range(i + 1, len(args))
                  if Path(args[k]).name in SHELLS or args[k] == "eval"]
        if not shells:
            return None
        exact = not any(w.startswith("-") for w in args[i:shells[0]])
        i = shells[0]
    if i >= len(args):
        return None
    if args[i] == "eval":
        return " ".join(args[i + 1:]), exact
    if Path(args[i]).name not in SHELLS:
        return None
    seen_c = False
    for word in args[i + 1:]:
        if word == "--":
            continue
        if word.startswith("-") and len(word) > 1 and not word.startswith("--"):
            seen_c = seen_c or "c" in word[1:]
            continue
        if word.startswith("--"):
            continue
        return (word, exact) if seen_c else None
    return None


def _names_a_move(args: list) -> bool:
    """Whether any word, split on whitespace, holds a word named ``git`` with a
    moving subcommand after it: the last net for a git this module cannot
    place (``ssh host 'git pull'``, a shell form ``_nested`` does not read).
    ``PROSE_COMMANDS`` are skipped: ``bd`` and ``gh`` arguments are bead notes
    and PR bodies, and a search tool's are patterns, text that names git pull
    without running it."""
    if args and Path(args[0]).name in PROSE_COMMANDS:
        return False
    for word in args:
        tokens = word.split()
        for k, token in enumerate(tokens):
            if Path(token).name == "git" and set(tokens[k + 1:]) & set(MOVING_SUBCOMMANDS):
                return True
    return False


def moves_in(command: str, cwd: Path | None) -> list[tuple[str, Path | None]]:
    """``(subcommand, directory)`` for each checkout-moving git command in a
    command line, the directory UNKNOWN when it cannot be resolved. Raises
    ValueError for a line the scanner cannot read."""
    moves = []
    here = cwd
    pushed: list = []
    for words in shell_scan.commands_in(command):
        args = shell_scan.arguments(words)
        if not args:
            continue
        if args[0] == "cd":
            here = _cd_target(here, args)
            continue
        if args[0] in ("pushd", "popd"):  # bash(1) DIRECTORY STACK
            # Only a plain ``pushd <dir>`` and a bare ``popd`` are followed;
            # -n (no cd) or a +N/-N rotation reads as UNKNOWN.
            plain = all(not w.startswith(("-", "+")) for w in args[1:])
            if args[0] == "pushd" and plain and len(args) == 2:
                pushed.append(here)
                here = _resolve(here, args[1], logical=True)
            elif args[0] == "popd" and len(args) == 1 and pushed:
                here = pushed.pop()
            else:
                here = UNKNOWN
            continue
        nested = _nested(args)
        if nested is not None:
            line, exact = nested
            try:
                moves += moves_in(line, here if exact else UNKNOWN)
            except ValueError as exc:
                if "git" in line:
                    moves.append((f"git (unparseable inside {args[0]}: {exc})", UNKNOWN))
            continue
        found = git_at(args)
        if found is None:
            if _names_a_move(args):
                moves.append((f"git named inside {args[0]}", UNKNOWN))
            continue
        start, exact = found
        target, elsewhere, i = (here if exact else UNKNOWN), False, start + 1
        while i < len(args) and args[i].startswith("-"):
            opt = args[i]
            name = opt.split("=", 1)[0]
            if name in ELSEWHERE_OPTIONS:
                elsewhere = True
            if opt == "-C" and i + 1 < len(args):
                target = _resolve(target, args[i + 1])
            if opt in VALUE_OPTIONS and "=" not in opt:
                i += 1
            i += 1
        if i < len(args) and args[i] in MOVING_SUBCOMMANDS:
            moves.append((args[i], UNKNOWN if elsewhere else target))
    return moves


# ------------------------------------------------------------ the workspace

def main_checkout(root: Path, directory: Path) -> str | None:
    """The member whose MAIN checkout holds ``directory``, else None (a sibling
    worktree, a directory outside the ecosystem, or not a checkout)."""
    if not directory.is_dir():
        return None
    out = subprocess.run(["git", "-C", str(directory), "rev-parse", "--show-toplevel"],
                         capture_output=True, text=True, check=False)
    if out.returncode != 0 or not out.stdout.strip():
        return None
    top = Path(out.stdout.strip()).resolve()
    if top.parent != root.resolve() or not (top / ".git").is_dir():
        return None
    return top.name


def members(root: Path) -> list[str]:
    """The member repos: main checkouts directly under the root."""
    return sorted(p.name for p in root.iterdir() if (p / ".git").is_dir())


def _named_paths(text: str, names: list[str]) -> set[str]:
    """Each name in ``names`` that ``text`` spells as ``../<name>`` followed by
    something that cannot continue a name (so ``../nthlayer`` is not
    ``../nthlayer-common``)."""
    found = set()
    for name in names:
        needle = "../" + name
        start = text.find(needle)
        while start != -1:
            end = start + len(needle)
            if end == len(text) or text[end] not in NAME_CHARS:
                found.add(name)
                break
            start = text.find(needle, end)
    return found


def _texts(paths) -> list[str]:
    return [p.read_text(encoding="utf-8", errors="replace") for p in paths]


def reads(root: Path, repo: str, names: list[str]) -> set[str]:
    """The main checkouts a gate in ``repo`` reads (module docstring)."""
    read = {repo}
    if not (root / repo).is_dir():
        return set(names) | read  # a repo it cannot read reads everything
    try:
        shims = _texts(sorted((root / ".claude" / "bin").glob("*.sh")))
        if any(form in text for text in shims for form in FRONT_DOOR_FORMS):
            read.add("nthlayer")
        checkout = root / repo
        config = _texts([checkout / "pyproject.toml"] if (checkout / "pyproject.toml").exists()
                        else [])
        config += _texts(p for p in checkout.rglob("conftest.py") if ".venv" not in p.parts)
        for text in config:
            read |= _named_paths(text, names)
        tests = [p for d in ("test", "tests") if (checkout / d).is_dir()
                 for p in (checkout / d).rglob("*.py")]
        if any("NTHLAYER_ECOSYSTEM_ROOT" in text for text in _texts(tests)):
            read |= set(names)
    except OSError:
        return set(names)
    return read


# ------------------------------------------------------------ locks

def _constant(root: Path, name: str) -> int | None:
    """An integer ``NAME=<n>`` assignment from r5-lock.sh, or None."""
    try:
        lines = (root / ".claude" / "hooks" / "r5-lock.sh").read_text().splitlines()
    except OSError:
        return None
    for line in lines:
        if line.startswith(name + "="):
            value = line[len(name) + 1:].split("#", 1)[0].strip()
            return int(value) if value.isdigit() else None
    return None


def _age(stamp, now: datetime.datetime) -> float | None:
    try:
        then = datetime.datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError):
        return None
    return (now - then.replace(tzinfo=datetime.timezone.utc)).total_seconds()  # noqa: UP017 (3.9: the hook runs the system python3)


def foreign_locks(root: Path, session: str | None, now: datetime.datetime) -> list[dict]:
    """The live locks another session holds: ``{repo, target, why}``."""
    ttl = _constant(root, "ABSOLUTE_TTL_SECONDS")
    held = []
    for path in sorted((root / ".claude").glob(LOCK_PREFIX + "*" + LOCK_SUFFIX)):
        # The file name is the lock's key (r5-lock.sh _set_paths), so it, not
        # the "repo" field, names the gated repo.
        repo = path.name[len(LOCK_PREFIX):-len(LOCK_SUFFIX)]
        try:
            lock = json.loads(path.read_text())
            if not isinstance(lock, dict):
                raise ValueError("not an object")
        except FileNotFoundError:
            continue  # released between the glob and the read
        except (OSError, ValueError) as exc:
            held.append({"repo": repo, "target": "?", "why": f"unreadable lock ({exc})"})
            continue
        if session and lock.get("session_id") == session:
            continue
        age = _age(lock.get("acquired_at"), now)
        if ttl is not None and age is not None and age > ttl:
            continue
        held.append({"repo": repo, "target": lock.get("target", "?"),
                     "why": f"held by session {lock.get('session_id', '?')}"})
    return held


# ------------------------------------------------------------ the check

def refusals(root: Path, command: str | None, cwd: Path | None, session: str | None,
             now: datetime.datetime) -> list[str]:
    """Why each move in ``command`` is refused; empty when it may go ahead.
    ``command`` None is a payload that could not be read but names git and a
    moving subcommand: a move to an unknown checkout."""
    if command is None:
        moves = [("git (unreadable hook payload)", UNKNOWN)]
    elif "git" not in command:
        return []
    else:
        moves = _moves_or_unknown(command, cwd)
    if not moves:
        return []
    return _judge(root, moves, session, now)


def _moves_or_unknown(command: str, cwd: Path | None) -> list:
    try:
        return moves_in(command, cwd)
    except ValueError as exc:
        words = shell_scan.commands_in(command, strict=False)
        if not any((git_at(w) is not None and set(w) & set(MOVING_SUBCOMMANDS))
                   or _names_a_move(w)
                   for w in map(shell_scan.arguments, words) if w):
            return []
        return [(f"git (unparseable: {exc})", UNKNOWN)]


def _judge(root: Path, moves: list, session: str | None, now: datetime.datetime) -> list[str]:
    locks = foreign_locks(root, session, now)
    if not locks:
        return []
    names = members(root)
    found = []
    for sub, directory in moves:
        if directory is UNKNOWN:
            found.append(f"{sub}: cannot tell which checkout it moves, and "
                         + "; ".join(f"{lk['repo']} ({lk['target']}, {lk['why']})" for lk in locks)
                         + " is live")
            continue
        repo = main_checkout(root, directory)
        if repo is None:
            continue
        for lk in locks:
            if repo in reads(root, lk["repo"], names):
                found.append(f"git {sub} in the {repo} main checkout: the {lk['repo']} gate "
                             f"({lk['target']}, {lk['why']}) reads it")
    return found


def hook(root: Path, payload: str, now: datetime.datetime | None = None) -> int:
    now = now or datetime.datetime.now(datetime.timezone.utc)  # noqa: UP017 (3.9: the hook runs the system python3)
    try:
        data = json.loads(payload)
        command = data.get("tool_input", {}).get("command", "")
        cwd = data.get("cwd")
        session = data.get("session_id")
    except (ValueError, AttributeError):
        data = None
    if data is None or not isinstance(command, str):
        if "git" not in payload or not any(s in payload for s in MOVING_SUBCOMMANDS):
            return 0
        command, cwd, session = None, None, None
    found = refusals(root, command, Path(cwd) if isinstance(cwd, str) else UNKNOWN,
                     session if isinstance(session, str) else None, now)
    if not found:
        return 0
    for why in found:
        print(f"r5-pull-check: refused [opensrm-pt22]: {why}.", file=sys.stderr)
    print("r5-pull-check: wait for that gate to finish, or work in a sibling worktree "
          "(.claude/bin/eco-worktree.sh). A dead supervisor's lock is cleared by the "
          "owner: rm .claude/r5-supervisor-<repo>.lock.", file=sys.stderr)
    return 2


def main(argv: list) -> int:
    usage = "usage: r5_pull_check.py hook --root <dir>  (payload on stdin)"
    if argv[:2] != ["hook", "--root"] or len(argv) != 3:
        print(usage, file=sys.stderr)
        return 1
    return hook(Path(argv[2]), sys.stdin.read())


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

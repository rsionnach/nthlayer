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

``init``, ``write`` and ``path`` exit 0 written (or path printed), 2 refused,
1 usage error or unreadable input. Standard library only, Python 3.9+, as the
workspace shim ``.claude/bin/r5-state.sh`` runs it.

    hook < payload.json                                         PreToolUse

``hook`` is the workspace's PreToolUse hook ``.claude/hooks/r5-state-guard.sh``
[opensrm-uhq8]: it refuses (exit 2) a tool call that writes a state file any
other way. Write, Edit, MultiEdit and NotebookEdit on an
``r5-active-*.json`` path are refused. In a Bash command, a literal
``r5-active-*.json`` path refuses when it is a write target: a ``>``, ``>>``,
``>|``, ``&>`` or ``<>`` redirection, a ``tee`` argument, any ``mv``
argument (the source goes too), the destination of ``cp``, ``install`` or
``ln``, any argument of ``rm``, ``unlink``, ``truncate`` or ``shred``, a file
``sed -i`` or ``perl -i`` edits, or ``dd of=``; a glob naming ``r5-active-``
counts as such a path. Reads (``jq``, ``cat``) and comments pass, and so does
``.claude/bin/r5-state.sh`` itself. A path the shell computes (``> $SF``) is
not seen: the hook stops the literal mistake, not a determined writer. A
command that names a state file and cannot be parsed is refused. The owner
removes a stale or foreign state by hand. ``hook`` exits 2 to refuse and 0
otherwise, an unreadable payload included unless it names a state file; it
imports ``without_heredocs`` from the sibling ``r5_merge_check.py``, only
when a payload names a state file, so ``init`` and ``write`` never load it.
"""
from __future__ import annotations

import argparse
import fnmatch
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


# ------------------------------------------------------------------ hook

STATE_GLOB = "r5-active-*.json"
WRITE_TOOLS = {"Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path",
               "NotebookEdit": "notebook_path"}
# A command line is scanned into words, redirection operators and command
# boundaries (bash(1), SHELL GRAMMAR and REDIRECTION). Quoted text is a word,
# never an operator. The bodies of "$(...)" and `...` substitutions are
# scanned as command lines of their own; an unquoted $( ... ) needs no case,
# since its parentheses are command boundaries already.
_SEPARATOR_CHARS = frozenset(";&|()")
_REDIRECT_CHARS = frozenset("<>&|")
_ANY_ARG = frozenset({"rm", "unlink", "truncate", "shred", "tee", "mv"})
_LAST_ARG = frozenset({"cp", "install", "ln"})
# Commands that run the command after them, each with the options that take
# the next word as their value: sudo(8), env(1), time(1), bash(1) exec and
# command (command -p takes none), nohup(1).
_WRAPPERS = {
    "sudo": frozenset({"-u", "-g", "-C", "-D", "-h", "-p", "-r", "-t", "-U"}),
    "env": frozenset({"-u", "-C", "-S"}),
    "time": frozenset({"-f", "-o"}),
    "exec": frozenset({"-a"}),
    "command": frozenset(),
    "nohup": frozenset(),
}
# Short options that take a value, so the rest of a cluster is that value:
# sed(1) -e -f -l; perl(1) -e -E -M -m -I -x -d -D -C -F. perl's -0 and -l
# take only optional digits, so the cluster goes on after them (-0pi, -lpi):
# no digit is a letter here, so they need no case of their own.
_VALUE_LETTERS = {"sed": "efl", "perl": "eEMmIxdDCF"}
# The value letters whose value is the script (sed -e -f; perl -e -E).
_SCRIPT_LETTERS = {"sed": "ef", "perl": "eE"}
_MAX_DEPTH = 8


class _Op(str):
    """A redirection operator, kept apart from a word that spells the same."""


def _is_state(word: str) -> bool:
    """A state file's path, or a glob naming r5-active- that the shell may
    expand to one (rm .claude/r5-active-*)."""
    name = Path(word).name  # Path drops a trailing "/"
    return fnmatch.fnmatch(name, STATE_GLOB) or (
        "r5-active-" in name and any(ch in name for ch in "*?["))


def _closing(text: str, i: int) -> int:
    """The index just past the ")" closing the "$(" whose "(" is at i - 1,
    or past the end when it never closes: the double quote around it is then
    unclosed too, and _scan refuses that."""
    depth, quote = 1, None
    while i < len(text):
        c = text[i]
        if quote:
            if c == "\\" and quote == '"':
                i += 1
            elif c == quote:
                quote = None
        elif c in "'\"":
            quote = c
        elif c == "\\":
            i += 1
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return len(text) + 1


def _scan(text: str) -> tuple[list[list[str]], list[str]]:
    """The simple commands of a command line, each a list of words and
    redirection operators (_Op), and the bodies of its substitutions.
    Raises ValueError for an unclosed quote or substitution."""
    commands, current, subs = [], [], []
    word, in_word, i, n = [], False, 0, len(text)
    quoted_word = False  # the word holds quoted, escaped or substituted text

    def end_word():
        nonlocal word, in_word, quoted_word
        if in_word:
            current.append("".join(word))
        word, in_word, quoted_word = [], False, False

    def end_command():
        nonlocal current
        end_word()
        if current:
            commands.append(current)
        current = []

    while i < n:
        c = text[i]
        if c in " \t":
            end_word()
            i += 1
        elif c == "\n":
            end_command()
            i += 1
        elif c == "#" and not in_word:
            # A comment runs to the end of the line (bash(1), COMMENTS).
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif c == "\\":
            if i + 1 < n and text[i + 1] == "\n":
                pass  # a line continuation: bash(1) removes it, joining the word
            elif i + 1 < n:
                word.append(text[i + 1])
                in_word = quoted_word = True
            i += 2
        elif c == "'":
            j = text.find("'", i + 1)
            if j < 0:
                raise ValueError("unclosed single quote")
            word.append(text[i + 1:j])
            in_word, quoted_word, i = True, True, j + 1
        elif c == '"':
            in_word, quoted_word, i = True, True, i + 1
            while True:
                if i >= n:
                    raise ValueError("unclosed double quote")
                d = text[i]
                if d == '"':
                    i += 1
                    break
                if d == "\\" and i + 1 < n:
                    word.append(text[i + 1])
                    i += 2
                elif d == "$" and text.startswith("$(", i):
                    j = _closing(text, i + 2)
                    subs.append(text[i + 2:j - 1])
                    i = j
                elif d == "`":
                    j = text.find("`", i + 1)
                    if j < 0:
                        raise ValueError("unclosed backquote")
                    subs.append(text[i + 1:j])
                    i = j + 1
                else:
                    word.append(d)
                    i += 1
        elif c == "`":
            j = text.find("`", i + 1)
            if j < 0:
                raise ValueError("unclosed backquote")
            subs.append(text[i + 1:j])
            in_word, quoted_word, i = True, True, j + 1
        elif c in "<>":
            # &> and |& need no case of their own: the & or | before them
            # ends the command, and the redirection starts the next one.
            # A file-descriptor number or {name} written against the
            # operator (2>, {fd}>) belongs to it, not to the arguments.
            fd = "".join(word)
            if in_word and not quoted_word and (
                    fd.isdigit() or (fd.startswith("{") and fd.endswith("}"))):
                word, in_word = [], False
            end_word()
            j = i
            while j < n and text[j] in _REDIRECT_CHARS:
                j += 1
            current.append(_Op(text[i:j]))
            i = j
        elif c in _SEPARATOR_CHARS:
            end_command()
            while i < n and text[i] in _SEPARATOR_CHARS:
                i += 1
        else:
            word.append(c)
            in_word, i = True, i + 1
    end_command()
    return commands, subs


def _edits_in_place(name: str, args: list[str]) -> bool:
    """sed(1) and perl(1): -i (alone or in a short cluster before any
    value-taking letter) or --in-place."""
    values = _VALUE_LETTERS[name]
    for a in args:
        if a == "--in-place" or a.startswith("--in-place="):
            return True
        if a.startswith("-") and not a.startswith("--"):
            for letter in a[1:]:
                if letter == "i":
                    return True
                if letter in values:
                    break
    return False


def _edited_files(name: str, args: list[str]) -> list[str]:
    """The files sed(1) or perl(1) reads and, with -i, edits: the operands,
    less the script. The script is an -e (sed -f, perl -E) value when one is
    given, else the first operand."""
    values, script_letters = _VALUE_LETTERS[name], _SCRIPT_LETTERS[name]
    files, scripted, take_next = [], False, False
    for a in args:
        if take_next:
            take_next = False
        elif a.startswith("--"):
            if a.split("=", 1)[0] in ("--expression", "--file"):
                scripted = True
                take_next = "=" not in a
        elif a.startswith("-") and len(a) > 1:
            for k, letter in enumerate(a[1:], 1):
                if letter in values:
                    scripted = scripted or letter in script_letters
                    take_next = k == len(a) - 1  # its value is the next word
                    break
        else:
            files.append(a)
    return files if scripted else files[1:]


def _write_in(words: list[str]) -> str | None:
    """Why this simple command writes a state file, or None."""
    args, i = [], 0
    while i < len(words):
        w = words[i]
        if isinstance(w, _Op):
            target = words[i + 1] if i + 1 < len(words) else ""
            if ">" in w and _is_state(target):
                return f"redirects to {target}"
            i += 2  # an input redirection reads its target; 2>&1 names no file
            continue
        args.append(w)
        i += 1
    while args:
        if "=" in args[0] and not args[0].startswith("="):
            args.pop(0)  # an assignment before the command
        elif Path(args[0]).name in _WRAPPERS:
            value_flags = _WRAPPERS[Path(args.pop(0)).name]
            while args and args[0].startswith("-"):
                flag = args.pop(0)
                if flag in value_flags and args:
                    args.pop(0)
        else:
            break
    if not args:
        return None
    name, rest = Path(args[0]).name, args[1:]
    paths = [a for a in rest if not a.startswith("-")]
    if name in _ANY_ARG:
        hit = next((a for a in paths if _is_state(a)), None)
        return f"runs {name} on {hit}" if hit else None
    if name in _LAST_ARG and paths and _is_state(paths[-1]):
        return f"runs {name} onto {paths[-1]}"
    if name in _VALUE_LETTERS and _edits_in_place(name, rest):
        hit = next((a for a in _edited_files(name, rest) if _is_state(a)), None)
        return f"edits {hit} in place" if hit else None
    if name == "dd":
        hit = next((a for a in rest if a.startswith("of=") and _is_state(a[3:])), None)
        return f"runs dd {hit}" if hit else None
    return None


def _write_in_line(text: str, depth: int = 0) -> str | None:
    """Why this command line writes a state file, or None. Raises ValueError
    when it cannot be scanned."""
    if depth > _MAX_DEPTH:
        raise ValueError("substitutions nested too deep")
    commands, subs = _scan(text)
    for words in commands:
        why = _write_in(words)
        if why:
            return why
    for body in subs:
        why = _write_in_line(body, depth + 1)
        if why:
            return why
    return None


def guard(payload: str) -> str | None:
    """Why this PreToolUse payload would write a state file, or None."""
    try:
        data = json.loads(payload)
        tool = data.get("tool_name")
        tool_input = data.get("tool_input") or {}
        if not isinstance(tool_input, dict):
            raise ValueError("tool_input is not an object")
    except (ValueError, AttributeError):
        return ("the hook payload is unreadable and names a state file"
                if "r5-active-" in payload else None)
    if tool in WRITE_TOOLS:
        target = tool_input.get(WRITE_TOOLS[tool])
        return f"{tool} on {target}" if isinstance(target, str) and _is_state(target) else None
    if tool != "Bash":
        return None
    command = tool_input.get("command")
    if not isinstance(command, str) or "r5-active-" not in command:
        return None
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from r5_merge_check import without_heredocs  # sibling script

        why = _write_in_line(without_heredocs(command))
    except ValueError as exc:
        return f"the command names a state file and cannot be parsed ({exc})"
    return f"the command {why}" if why else None


def hook(payload: str) -> int:
    why = guard(payload)
    if why is None:
        return 0
    print(f"r5-state-guard: refused [opensrm-uhq8]: {why}. A gate's state file is written "
          "only through .claude/bin/r5-state.sh (init, write); a stale or foreign state "
          "is the owner's to remove by hand.", file=sys.stderr)
    return 2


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
    sub.add_parser("hook", help="PreToolUse payload on stdin")
    args = parser.parse_args(argv)
    if args.cmd == "hook":
        return hook(sys.stdin.read())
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

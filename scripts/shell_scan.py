#!/usr/bin/env python3
"""The shell scanner both R5 hooks read commands with [opensrm-o930].

The merge hook (``r5_merge_check.py``, the words of each ``gh pr merge``) and
the state-file guard (``r5_state.py hook``, a write to ``r5-active-*.json``)
both have to know what a Bash command line runs. Each used to carry its own
tokenizer, shlex in one and a character scanner in the other, and the two
read the same line differently: ``echo "$(gh pr merge 5 -R o/r)"`` was a merge
to one and not the other. This module is the one reading both import.

    commands_in(command)   every simple command, substitution bodies included
    arguments(words)       a simple command's words, less its redirections
    scan(text)             one level: the simple commands and substitution bodies
    without_heredocs(text) the line with heredoc bodies dropped
    Op                     a redirection operator, apart from a word spelling it

What it reads, from bash(1):

- SHELL GRAMMAR: ``;``, ``&``, ``|``, ``(``, ``)`` and a newline end a simple
  command (``&&``, ``||``, ``;;`` and ``|&`` are runs of them). A
  backslash-newline joins the lines.
- QUOTING: ``'...'`` takes no escapes; ``"..."`` and ANSI-C ``$'...'`` take a
  backslash escape. A quoted ``;`` or ``>`` is text. ``$'...'`` keeps every
  escape but ``\\'``, ``\\"`` and ``\\\\`` as written: the hooks compare words to
  names and paths, never to decoded control characters.
- COMMENTS: an unquoted ``#`` at the start of a word runs to the line's end.
- REDIRECTION: an operator is a run of ``<``, ``>``, ``&`` and ``|`` that
  starts with ``<``, ``>`` or ``&>``, an ``Op``, followed by its target word. A file
  descriptor number or ``{name}`` written against it belongs to it.
- Command and Process Substitution: the body of ``$(...)``, ``...``
  (backquotes), ``<(...)`` or ``>(...)``, quoted or not, is a command line
  of its own (``scan``'s second result), read to ``MAX_DEPTH`` levels. The
  substitution stands inside its word, adding no text to it: the words after
  it are still the command's, and a ``#`` right after it is no comment.
- Here Documents: a body is data, not commands, up to a line that is
  exactly its delimiter (``without_heredocs``).

``scan`` and ``commands_in`` raise ValueError for an unclosed quote,
backquote or substitution, or substitutions nested past ``MAX_DEPTH``; with
``strict=False`` an unclosed one runs to the end of the text instead, so a
caller that must refuse an unreadable command can still see its words. Both
hooks refuse what they cannot read rather than allow it. Neither reads
arithmetic (``$((1<<2))`` is scanned as words and operators, harmlessly for
both), aliases, functions or a command run through ``bash -c '...'``: they
stop the literal mistake, not a determined writer.

Standard library only, Python 3.9 compatible, like the other gate scripts.
"""

from __future__ import annotations

import re

MAX_DEPTH = 8
_SEPARATOR_CHARS = frozenset(";&|()")
_REDIRECT_CHARS = frozenset("<>&|")
# bash(1), Here Documents: <<WORD, <<-WORD, <<'WORD', <<"WORD"; not <<< (a
# here-string, whose word is an ordinary redirection target).
HEREDOC = re.compile(r"(?<!<)<<(-?)[ \t]*(['\"]?)([A-Za-z0-9_.-]+)\2")


class Op(str):
    """A redirection operator, kept apart from a word that spells the same."""


# ----------------------------------------------------------------- heredocs

def without_heredocs(command: str) -> str:
    """The command with every heredoc body removed (bash(1), Here Documents):
    a body is data up to a line that is exactly its delimiter (after leading
    tabs, for ``<<-``), not commands, and an apostrophe in it would otherwise
    make the whole command unreadable. The operator line itself is kept.

    Dropping text can only hide a command, so an operator counts only outside
    quotes and outside arithmetic (``$((1<<2))``, ``((x<<=1))``), and a body
    that never reaches its delimiter was no heredoc: its lines are kept."""
    lines = command.split("\n")
    out, pending, held, quote = [], [], [], None
    for line in lines:
        if pending:
            dash, word = pending[0]
            held.append(line)
            if (line.lstrip("\t") if dash else line) == word:
                pending.pop(0)
                if not pending:
                    held = []
            continue
        out.append(line)
        # Where the operator is comes from the blanked line; its delimiter,
        # which may itself be quoted ('EOF'), from the line as written.
        # The quote state carries over: a "..." may span lines.
        blank, quote = _unquoted(line, quote)
        pending = [(m.group(1) == "-", m.group(3))
                   for m in (HEREDOC.match(line, i) for i in _operators(blank)) if m]
    # An unclosed body: never a heredoc, so nothing is hidden.
    return "\n".join(out + held)


def _operators(blank: str) -> list:
    """Offsets of each ``<<`` (not ``<<<``) in a blanked line."""
    return [i for i in range(len(blank) - 1)
            if blank.startswith("<<", i) and (i == 0 or blank[i - 1] != "<")
            and not blank.startswith("<<<", i)]


def _unquoted(line: str, quote: str | None = None) -> tuple:
    """(the line with quoted text, arithmetic and a trailing ``#`` comment
    blanked out, same length; the quote still open at its end). A ``<<``
    found in the blanked line is an operator, not text, a shift or a remark."""
    out, depth, i = [], 0, 0
    while i < len(line):
        c = line[i]
        if quote:
            # A backslash escapes inside "..." and ANSI-C $'...', not '...'.
            if c == "\\" and quote != "'" and i + 1 < len(line):
                out.append("  ")
                i += 2
                continue
            if c == quote[-1]:
                quote = None
            out.append(" ")
        elif c == "$" and line.startswith("$'", i):
            quote = "$'"
            out.append("  ")
            i += 2
            continue
        elif c in "'\"":
            quote = c
            out.append(" ")
        elif c == "\\":
            # An unquoted escape is a literal character (\<<EOF is no heredoc).
            out.append(" " * len(line[i:i + 2]))
            i += 2
            continue
        elif line.startswith("((", i):
            depth += 1
            out.append("  ")
            i += 2
            continue
        elif depth and line.startswith("))", i):
            depth -= 1
            out.append("  ")
            i += 2
            continue
        elif c == "#" and not depth and (i == 0 or line[i - 1] in " \t;&|("):
            out.append(" " * (len(line) - i))  # a comment, to the line's end
            break
        else:
            out.append(" " if depth else c)
        i += 1
    return "".join(out), quote


# ------------------------------------------------------------------ scanner

def _ansi_c(text: str, i: int, strict: bool) -> tuple[str, int]:
    """The text of the $'...' whose opening quote is at i - 1, and the index
    just past its closing quote. A backslash escapes the next character:
    ``\\'``, ``\\"`` and ``\\\\`` give it alone, any other keeps the backslash."""
    out, n = [], len(text)
    while i < n:
        c = text[i]
        if c == "'":
            return "".join(out), i + 1
        if c == "\\" and i + 1 < n:
            nxt = text[i + 1]
            out.append(nxt if nxt in "'\"\\" else c + nxt)
            i += 2
            continue
        out.append(c)
        i += 1
    if strict:
        raise ValueError("unclosed ANSI-C quote")
    return "".join(out), n


def _closing(text: str, i: int) -> int:
    """The index just past the ")" closing the "$(" whose "(" is at i - 1,
    or past the end when it never closes: the double quote around it is then
    unclosed too, and scan refuses that."""
    depth, quote = 1, None
    while i < len(text):
        c = text[i]
        if quote:
            if c == "\\" and quote != "'":
                i += 1
            elif c == quote[-1]:
                quote = None
        elif c == "$" and text.startswith("$'", i):
            quote = "$'"
            i += 1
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


def scan(text: str, strict: bool = True) -> tuple[list[list[str]], list[str]]:
    """The simple commands of a command line, each a list of words and
    redirection operators (Op), and the bodies of its substitutions.
    Raises ValueError for an unclosed quote or substitution, unless
    ``strict`` is False: it then runs to the end of the text."""
    commands, current, subs = [], [], []
    word, in_word, i, n = [], False, 0, len(text)
    quoted_word = False  # the word holds quoted, escaped or substituted text

    def unclosed(what: str) -> None:
        if strict:
            raise ValueError(f"unclosed {what}")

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
        elif c == "$" and text.startswith("$'", i):
            body, i = _ansi_c(text, i + 2, strict)
            word.append(body)
            in_word = quoted_word = True
        elif c in "$<>" and text.startswith("(", i + 1):
            # $(...) (and arithmetic $((...))), <(...) and >(...) are part of
            # the word they stand in, quoted or not: its body is a command
            # line of its own, and the word goes on after the ")" (bash(1),
            # Command Substitution, Process Substitution).
            j = _closing(text, i + 2)
            if j > n:
                unclosed("substitution")
            subs.append(text[i + 2:j - 1])
            in_word = quoted_word = True
            i = min(j, n)
        elif c == "'":
            j = text.find("'", i + 1)
            if j < 0:
                unclosed("single quote")
                j = n
            word.append(text[i + 1:j])
            in_word, quoted_word, i = True, True, j + 1
        elif c == '"':
            in_word, quoted_word, i = True, True, i + 1
            while True:
                if i >= n:
                    unclosed("double quote")
                    break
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
                        unclosed("backquote")
                        j = n
                    subs.append(text[i + 1:j])
                    i = j + 1
                else:
                    word.append(d)
                    i += 1
        elif c == "`":
            j = text.find("`", i + 1)
            if j < 0:
                unclosed("backquote")
                j = n
            subs.append(text[i + 1:j])
            in_word, quoted_word, i = True, True, j + 1
        elif c in "<>" or text.startswith("&>", i):
            # &> and &>> redirect both streams (bash(1), REDIRECTION): one
            # operator, and the words after its target are still this
            # command's. Any other & ends the command; |& is a pipe.
            # A file-descriptor number or {name} written against < or >
            # (2>, {fd}>) belongs to the operator, not to the arguments;
            # before &> it is a word (2&>x runs 2 with &>x).
            fd = "".join(word)
            if c != "&" and in_word and not quoted_word and (
                    fd.isdigit() or (fd.startswith("{") and fd.endswith("}"))):
                word, in_word = [], False
            end_word()
            j = i
            while j < n and text[j] in _REDIRECT_CHARS:
                j += 1
            current.append(Op(text[i:j]))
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


def commands_in(command: str, strict: bool = True) -> list[list[str]]:
    """Every simple command a command line runs: its heredoc bodies dropped,
    then its own commands, then each substitution body's, depth first.
    Raises ValueError as ``scan`` does, or for substitutions nested past
    ``MAX_DEPTH``; with ``strict`` False neither raises, and a body nested
    past ``MAX_DEPTH`` is not read."""
    found: list[list[str]] = []

    def walk(text: str, depth: int) -> None:
        if depth > MAX_DEPTH:
            if strict:
                raise ValueError("substitutions nested too deep")
            return
        commands, subs = scan(text, strict)
        found.extend(commands)
        for body in subs:
            walk(body, depth + 1)

    walk(without_heredocs(command), 0)
    return found


def arguments(words: list[str]) -> list[str]:
    """A simple command's words, less each redirection operator and the word
    after it, its target (``2>&1``'s ``1``, ``> out``'s ``out``)."""
    out, i = [], 0
    while i < len(words):
        if isinstance(words[i], Op):
            i += 2
        else:
            out.append(words[i])
            i += 1
    return out

"""Tests for scripts/shell_scan.py, the shell scanner both R5 hooks read
commands with [opensrm-o930].

Every fixture is a bash(1) shape, named by the manual section that fixes its
reading (SHELL GRAMMAR, QUOTING, COMMENTS, REDIRECTION, Command Substitution,
Here Documents), not a shape taken from the scanner. The hooks' own suites,
test_r5_merge_check.py and test_r5_state.py, test what each reads from it.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import shell_scan as ss  # noqa: E402


def words(command: str) -> list[list[str]]:
    return ss.commands_in(command)


# ------------------------------------------------------------ SHELL GRAMMAR

def test_control_operators_and_newlines_end_simple_commands():
    assert words("a; b && c | d & e\nf (g) || h |& i") == \
        [["a"], ["b"], ["c"], ["d"], ["e"], ["f"], ["g"], ["h"], ["i"]]


def test_a_backslash_newline_joins_the_word():
    assert words("ab\\\ncd e") == [["abcd", "e"]]


# ------------------------------------------------------------------ QUOTING

@pytest.mark.parametrize("command,expected", [
    ("echo 'a\\'", ["echo", "a\\"]),
    ('echo "a\\"b"', ["echo", 'a"b']),
    ("echo 'a;b' \"c>d\"", ["echo", "a;b", "c>d"]),
    ('echo ""', ["echo", ""]),
    ("echo $'it\\'s'", ["echo", "it's"]),
    ("echo $'a\\\\b'", ["echo", "a\\b"]),
    ("echo $'a\\nb'", ["echo", "a\\nb"]),
    ("echo x$'y'z", ["echo", "xyz"]),
], ids=["single-takes-no-escape", "double-escape", "quoted-operators", "empty",
        "ansi-c-quote", "ansi-c-backslash", "ansi-c-other-escape-kept", "ansi-c-mid-word"])
def test_quoted_text_is_one_word(command, expected):
    assert words(command) == [expected]


@pytest.mark.parametrize("command", ["echo 'a", 'echo "a', "echo $'a", "echo `a",
                                     'echo "$(a'],
                         ids=["single", "double", "ansi-c", "backquote", "substitution"])
def test_an_unclosed_quote_or_substitution_is_refused(command):
    with pytest.raises(ValueError):
        words(command)


def test_without_strict_an_unclosed_quote_runs_to_the_end():
    assert ss.commands_in("gh 2>x pr merge 5 it's", strict=False) == \
        [["gh", ss.Op(">"), "x", "pr", "merge", "5", "its"]]
    assert ss.commands_in("echo $'a b", strict=False) == [["echo", "a b"]]


# ----------------------------------------------------------------- COMMENTS

def test_a_hash_starting_a_word_is_a_comment_to_the_line_end():
    assert words("a b # c d\ne") == [["a", "b"], ["e"]]


def test_a_hash_inside_a_word_or_quotes_is_text():
    assert words("a b#c '#d'") == [["a", "b#c", "#d"]]


# -------------------------------------------------------------- REDIRECTION

def test_redirection_operators_are_ops_with_their_fd_dropped():
    cmd = words("c 2>&1 >out {fd}>x <in >>log <<<s")[0]
    assert cmd == ["c", ">&", "1", ">", "out", ">", "x", "<", "in", ">>", "log", "<<<", "s"]
    assert [type(w) is ss.Op for w in cmd] == [False] + [True, False] * 6


def test_a_both_streams_redirection_is_one_operator_inside_the_command():
    assert words("c a &>x b &>>y d") == \
        [["c", "a", ss.Op("&>"), "x", "b", ss.Op("&>>"), "y", "d"]]
    assert words("c 2&>x") == [["c", "2", ss.Op("&>"), "x"]]
    assert words("a & b && c |& d") == [["a"], ["b"], ["c"], ["d"]]


def test_a_quoted_or_spaced_number_is_a_word_not_an_fd():
    assert words('c "2">x 3 >y') == [["c", "2", ss.Op(">"), "x", "3", ss.Op(">"), "y"]]
    assert type(words('c "2">x')[0][1]) is str


def test_arguments_drop_each_operator_and_its_target():
    assert ss.arguments(words("gh pr merge 5 2>&1 -R o/r > out <in")[0]) == \
        ["gh", "pr", "merge", "5", "-R", "o/r"]
    assert ss.arguments(["a", ss.Op(">")]) == ["a"]
    assert ss.arguments(["a", ">", "b"]) == ["a", ">", "b"]  # a word, not an Op


# ---------------------------------------------------- Command Substitution

def test_substitution_bodies_are_commands_after_the_line_s_own():
    assert words('a "$(b c)" `d`; e') == [["a", "", ""], ["e"], ["b", "c"], ["d"]]


def test_an_unquoted_substitution_stays_inside_its_word():
    assert words("a $(b c) d$(e)f <(g) >(h)# i") == \
        [["a", "", "df", "", "#", "i"], ["b", "c"], ["e"], ["g"], ["h"]]


def test_an_unclosed_unquoted_substitution_is_refused():
    with pytest.raises(ValueError, match="unclosed substitution"):
        words("a $(b c")
    assert ss.commands_in("a $(b c", strict=False) == [["a", ""], ["b", "c"]]


def test_a_close_paren_inside_ansi_c_quotes_does_not_end_a_substitution():
    assert words("echo \"$(printf $'\\')')\"") == [["echo", ""], ["printf", "')"]]


def _nested(levels: int) -> str:
    command = "x"
    for _ in range(levels):
        command = f'echo "$({command})"'
    return command


def test_substitutions_are_read_to_max_depth():
    assert ["x"] in words(_nested(ss.MAX_DEPTH))
    with pytest.raises(ValueError, match="nested too deep"):
        words(_nested(ss.MAX_DEPTH + 1))
    lenient = ss.commands_in(_nested(ss.MAX_DEPTH + 1), strict=False)
    assert ["x"] not in lenient
    assert len(lenient) == ss.MAX_DEPTH + 1


# ----------------------------------------------------------- Here Documents

def test_a_heredoc_body_is_not_commands():
    assert words("cat <<'EOF'\nrm it's\nEOF\nls") == [["cat", ss.Op("<<"), "EOF"], ["ls"]]


def test_an_unclosed_heredoc_body_is_kept():
    assert words("cat <<EOF\nls") == [["cat", ss.Op("<<"), "EOF"], ["ls"]]

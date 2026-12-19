#!/usr/bin/env python3
"""Refuse a uv call that can relock a sibling's uv.lock (opensrm-ruhn).

Used by test_demo_frozen_locks.sh on each three-tier harness:

    check_uv_frozen.py <harness.sh> lib|other   exit 1 and print each unfrozen call
    check_uv_frozen.py --self-test              exit 1 on a spelling it misreads

It reads every `uv` word, wherever it stands: after NAME=value assignments,
`env` or `timeout 60`, on a continuation line, beside another command on the
same line, by path, or as a quoted item in a one-line Python list (spaced or
not; a list split over several lines is not read). A run, sync, lock,
pip, add, remove or tool call whose options lack --frozen is refused. Comment
lines are skipped, and `uv` followed by anything but a subcommand (the lib's
list of required commands) is not a call. `lib` allows the one assignment
the lib needs, its relock arm TT_UV_RUN="uv run" (opensrm-f96t moved this
out of a heredoc in the test).
"""
import re
import sys
from pathlib import Path

SUBCOMMANDS = {"run", "sync", "lock", "pip", "add", "remove", "tool"}
VALUED = {"--directory", "--project", "--python", "-p", "--cache-dir",
          "--config-file", "--extra", "--with", "--group"}
STOP = {"&&", "||", "|", ";", "&", ")", "<<EOF", "<<'EOF'"}
# `uv` as a word: also by path (~/.local/bin/uv) and as a quoted list item
# (["uv", "run", ...]); not part of a longer name or a $variable.
UV = re.compile(r"(?<![\w$.{-])uv(?![\w-])")
PUNCT = "\"'[](),"


def logical_lines(text):
    buf, start = "", None
    for n, line in enumerate(text.splitlines(), 1):
        if not buf and line.lstrip().startswith("#"):
            continue
        start = start or n
        if line.endswith("\\"):
            buf += line[:-1] + " "
            continue
        yield start, buf + line
        buf, start = "", None
    if buf:
        yield start, buf


def unfrozen(text, allow_relock_arm):
    bad = []
    for n, line in logical_lines(text):
        for m in UV.finditer(line):
            if allow_relock_arm and line[:m.start()].endswith('TT_UV_RUN="'):
                continue
            # Commas separate items only when uv is itself a quoted list item;
            # elsewhere they belong to a value (--with a,b).
            listed = m.start() > 0 and line[m.start() - 1] in "\"'"
            raw = re.split(r"[\s,]+" if listed else r"\s+", line[m.end():])
            cut = next((k for k, tok in enumerate(raw) if tok in STOP), len(raw))
            tokens = [tok.strip(PUNCT) for tok in raw[:cut]]
            tokens = [tok for tok in tokens if tok]
            opts, sub, k = [], None, 0
            while k < len(tokens):
                tok = tokens[k]
                if tok.startswith("-"):
                    opts.append(tok)
                    k += 2 if tok in VALUED else 1
                    continue
                if sub is None:
                    sub = tok
                    k += 1
                    continue
                break
            if sub in SUBCOMMANDS and "--frozen" not in opts:
                bad.append(f"{n}: {line.strip()}")
    return bad


if sys.argv[1] == "--self-test":
    must_flag = [
        'uv run --directory "$W" python',
        'PATH="$X:$PATH" uv run --directory "$W" python',
        "FOO=1 uv run --directory w python",
        "timeout 60 uv run --directory w python",
        "env uv run --directory w python",
        "nohup uv run --directory w python &",
        "uv run --frozen --directory a python && uv run --directory b python",
        "uv --directory w run python",
        "PATH=a GIT_CONFIG_GLOBAL=/dev/null \\\n  uv run --directory w python",
        "x=$(uv run --directory w python)",
        "uv lock --directory w",
        'TT_UV_RUN="uv run"',
        'subprocess.run(["uv", "run", "--directory", w, "python"])',
        "~/.local/bin/uv run --directory w python",
        "/usr/bin/uv sync --directory w",
        'subprocess.run(["uv","run","--directory",w])',
        "uv --with a,b run --directory w python",
        'subprocess.run(["uv", "run"])',
        "x=$(uv run)",
        "uv \\\n  run --directory w python",
    ]
    must_pass = [
        'uv run --frozen --directory "$W" python',
        "PATH=a GIT_CONFIG_GLOBAL=/dev/null \\\n  uv run --frozen --directory w python",
        "${TT_UV_RUN} --directory w python",
        'RUN_CORE="${TT_UV_RUN} --directory ${WORKSPACE_ROOT}/nthlayer-core"',
        "require_cmd docker uv curl python3 jq lsof",
        "# uv run --directory w python",
        "uv --directory w run --frozen python",
        'subprocess.run(["uv", "run", "--frozen", "--directory", w])',
        "~/.local/bin/uv run --frozen --directory w python",
        "uv-lock-helper run --directory w",
        "$uv run --directory w",
        'subprocess.run(["uv","run","--frozen","--directory",w])',
        'uv run --with "a,b" --frozen python',
        "uv run --with=a,b --frozen python",
        '["uv","run","--directory",w,"--frozen"]',
    ]
    errors = [f"not flagged: {s!r}" for s in must_flag if not unfrozen(s, False)]
    errors += [f"flagged: {s!r}" for s in must_pass if unfrozen(s, False)]
    if unfrozen('    1)    TT_UV_RUN="uv run"', True):
        errors.append("the lib's relock arm was flagged")
    print("\n".join(errors) or f"{len(must_flag)} flagged, {len(must_pass)} passed")
    sys.exit(1 if errors else 0)

path, allow = sys.argv[1], sys.argv[2] == "lib"
found = unfrozen(Path(path).read_text(), allow)
print("\n".join(found))
sys.exit(1 if found else 0)

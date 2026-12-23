#!/usr/bin/env bash
# test_install_skills.sh — regression test for scripts/install-skills.sh [opensrm-pcb2.1].
#
# Every case runs against a throwaway ecosystem root in a temp dir, never the
# live one. The installer's contract (its header): absent -> linked, a link to
# the front door's copy -> left alone, any other link -> replaced, a real
# directory or file -> refused and untouched, and a root with no .claude/ or a
# front door with no skills/ -> usage error. The last check runs eco-doctor
# over the installed root, so the two tools agree on what "installed" means.

set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INSTALL="$HERE/../scripts/install-skills.sh"
DOCTOR="$HERE/../scripts/eco-doctor.sh"

pass_count=0
fail_count=0
pass() { echo "  PASS: $*"; pass_count=$((pass_count + 1)); }
fail() { echo "  FAIL: $*" >&2; fail_count=$((fail_count + 1)); }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

run() { local rc=0; bash "$INSTALL" "$@" 2>&1 || rc=$?; return $rc; }

echo "=== Test: bash -n ==="
if bash -n "$INSTALL"; then pass "install-skills.sh parses"; else fail "bash -n failed"; fi

R="$WORK/root"
mkdir -p "$R/.claude" "$R/nthlayer/skills/lane" "$R/nthlayer/skills/notes"
printf 'lane\n' > "$R/nthlayer/skills/lane/SKILL.md"
printf 'no SKILL.md here, so not a skill\n' > "$R/nthlayer/skills/notes/README.md"

echo "=== Test: a fresh root gets a link per shipped skill ==="
rc=0; out="$(run --root "$R")" || rc=$?
link="$R/.claude/skills/lane"
if (( rc == 0 )) && [[ -L "$link" && "$(readlink "$link")" == "$R/nthlayer/skills/lane" ]] \
        && grep -q "^installed  lane" <<<"$out"; then
    pass "lane is linked to the front door's copy (exit 0)"
else
    fail "expected a link to $R/nthlayer/skills/lane, got exit $rc: $out; $(ls -la "$R/.claude/skills" 2>&1)"
fi
if [[ ! -e "$R/.claude/skills/notes" ]]; then
    pass "a directory without SKILL.md is not installed"
else
    fail "notes/ has no SKILL.md and should not be installed"
fi

echo "=== Test: a re-run is a no-op ==="
rc=0; out="$(run --root "$R")" || rc=$?
if (( rc == 0 )) && grep -q "^current    lane" <<<"$out" && [[ "$(readlink "$link")" == "$R/nthlayer/skills/lane" ]]; then
    pass "a current link is left alone"
else
    fail "a re-run should report current, got exit $rc: $out"
fi

echo "=== Test: a link elsewhere, or a broken one, is replaced ==="
mkdir -p "$WORK/elsewhere/lane" && printf 'old\n' > "$WORK/elsewhere/lane/SKILL.md"
rm "$link" && ln -s "$WORK/elsewhere/lane" "$link"
rc=0; out="$(run --root "$R")" || rc=$?
if (( rc == 0 )) && grep -q "^relinked   lane (was -> $WORK/elsewhere/lane)" <<<"$out" \
        && [[ "$(readlink "$link")" == "$R/nthlayer/skills/lane" ]]; then
    pass "a link to another copy is replaced, naming where it pointed"
else
    fail "expected relinked, got exit $rc: $out"
fi
rm "$link" && ln -s "$WORK/gone" "$link"
rc=0; out="$(run --root "$R")" || rc=$?
if (( rc == 0 )) && grep -q "^relinked   lane" <<<"$out" && [[ -e "$link" ]]; then
    pass "a broken link is replaced"
else
    fail "expected a broken link relinked, got exit $rc: $out"
fi

echo "=== Test: a real directory or file is refused and kept ==="
rm "$link" && mkdir "$link" && printf 'hand edit\n' > "$link/SKILL.md"
rc=0; out="$(run --root "$R")" || rc=$?
if (( rc == 1 )) && grep -q "^refused    lane: .* is not a link" <<<"$out" \
        && [[ ! -L "$link" && "$(cat "$link/SKILL.md")" == "hand edit" ]]; then
    pass "a real directory is refused (exit 1) and left untouched"
else
    fail "expected refusal with the directory kept, got exit $rc: $out"
fi
rm -rf "$link" && printf 'a file\n' > "$link"
rc=0; out="$(run --root "$R")" || rc=$?
if (( rc == 1 )) && [[ -f "$link" && ! -L "$link" ]]; then
    pass "a real file is refused (exit 1) and left untouched"
else
    fail "expected refusal of a file, got exit $rc: $out"
fi
rm "$link"

echo "=== Test: a link that cannot be made is a failure, not success ==="
chmod 555 "$R/.claude/skills"
rc=0; out="$(run --root "$R")" || rc=$?
chmod 755 "$R/.claude/skills"
if (( rc == 1 )) && grep -q "^failed     lane: could not link" <<<"$out" && ! grep -q "^installed" <<<"$out"; then
    pass "an unwritable skills dir fails (exit 1), never reports installed"
else
    fail "expected exit 1 and a failed line, got exit $rc: $out"
fi
FR="$WORK/file-root"; mkdir -p "$FR/.claude" && printf 'a file\n' > "$FR/.claude/skills"
rc=0; out="$(run --root "$FR" --front-door "$R/nthlayer")" || rc=$?
if (( rc == 2 )) && grep -q "cannot create" <<<"$out"; then
    pass "a .claude/skills that is a file is exit 2"
else
    fail "expected exit 2 when .claude/skills is a file, got $rc: $out"
fi

ln -s "$WORK/elsewhere/lane" "$R/.claude/skills/lane"
chmod 555 "$R/.claude/skills"
rc=0; out="$(run --root "$R")" || rc=$?
chmod 755 "$R/.claude/skills"
if (( rc == 1 )) && grep -q "^failed     lane: could not relink" <<<"$out" && ! grep -q "^relinked" <<<"$out"; then
    pass "a relink that cannot be made fails (exit 1), never reports relinked"
else
    fail "expected exit 1 and a could-not-relink line, got exit $rc: $out"
fi
rm -f "$R/.claude/skills/lane"

echo "=== Test: usage errors ==="
mkdir -p "$WORK/bare"
rc=0; out="$(run --root "$WORK/bare" --front-door "$R/nthlayer")" || rc=$?
if (( rc == 2 )) && grep -q "has no .claude/ directory" <<<"$out" && [[ ! -e "$WORK/bare/.claude" ]]; then
    pass "a root with no .claude/ is a usage error, and nothing is created"
else
    fail "expected exit 2 and no .claude/ created, got exit $rc: $out"
fi
rc=0; out="$(run --root "$R" --front-door "$WORK/bare")" || rc=$?
if (( rc == 2 )); then
    pass "a front door with no skills/ is a usage error"
else
    fail "expected exit 2 for a front door without skills/, got $rc: $out"
fi
rc=0; out="$(run --root "$R" --bogus)" || rc=$?
if (( rc == 2 )) && grep -q "unknown argument: --bogus" <<<"$out"; then
    pass "an unknown argument is a usage error, named"
else
    fail "expected exit 2 naming --bogus, got $rc: $out"
fi
rc=0; out="$(run --help)" || rc=$?
if (( rc == 0 )) && grep -q "^install-skills.sh" <<<"$out" && grep -q "Exit codes" <<<"$out"; then
    pass "--help prints the usage header (exit 0)"
else
    fail "expected --help to print usage, got $rc: $out"
fi
rc=0; out="$(run --root)" || rc=$?
if (( rc == 2 )); then pass "--root without a value is a usage error"; else fail "expected exit 2, got $rc"; fi
rc=0; out="$(run --root "$R" --front-door)" || rc=$?
if (( rc == 2 )) && grep -q "front-door needs a directory" <<<"$out"; then
    pass "--front-door without a value is a usage error"
else
    fail "expected exit 2 for --front-door without a value, got $rc: $out"
fi

echo "=== Test: --front-door names another source ==="
mkdir -p "$WORK/fd2/skills/lane" && printf 'pinned\n' > "$WORK/fd2/skills/lane/SKILL.md"
rc=0; out="$(run --root "$R" --front-door "$WORK/fd2")" || rc=$?
if (( rc == 0 )) && [[ "$(readlink "$link")" == "$WORK/fd2/skills/lane" ]]; then
    pass "--front-door is the link's target"
else
    fail "expected a link to $WORK/fd2/skills/lane, got exit $rc: $out"
fi

echo "=== Test: relative --root and --front-door still give a link that resolves ==="
RR="$WORK/relative-root"
mkdir -p "$RR/.claude" "$RR/nthlayer/skills/lane"
printf 'lane\n' > "$RR/nthlayer/skills/lane/SKILL.md"
rc=0; out="$(cd "$RR" && bash "$INSTALL" --root . --front-door nthlayer 2>&1)" || rc=$?
target="$(readlink "$RR/.claude/skills/lane" 2>/dev/null)"
if (( rc == 0 )) && [[ -e "$RR/.claude/skills/lane" && "$target" == /* \
        && "$(cd "$RR/.claude/skills/lane" && pwd -P)" == "$(cd "$RR/nthlayer/skills/lane" && pwd -P)" ]]; then
    pass "relative paths are made absolute: the link resolves to the front door's copy"
else
    fail "expected an absolute link resolving to $RR/nthlayer/skills/lane, got exit $rc link=$target: $out"
fi

echo "=== Test: with no --root, the root is two levels above the script ==="
# As installed: <root>/nthlayer/scripts/install-skills.sh, front door <root>/nthlayer.
D="$WORK/default-root"
mkdir -p "$D/.claude" "$D/nthlayer/scripts" "$D/nthlayer/skills/lane"
printf 'lane\n' > "$D/nthlayer/skills/lane/SKILL.md"
cp "$INSTALL" "$D/nthlayer/scripts/install-skills.sh"
rc=0; out="$(cd "$WORK" && bash "$D/nthlayer/scripts/install-skills.sh" 2>&1)" || rc=$?
if (( rc == 0 )) && [[ "$(readlink "$D/.claude/skills/lane")" == "$D/nthlayer/skills/lane" ]]; then
    pass "the default root and front door come from the script's own place, not the cwd"
else
    fail "expected $D/.claude/skills/lane -> $D/nthlayer/skills/lane, got exit $rc: $out"
fi

echo "=== Test: eco-doctor agrees the installed root is current ==="
run --root "$R" >/dev/null
( cd "$R/nthlayer" && git init -q && printf '[project]\nname = "nthlayer"\nversion = "1.0.0"\n' > pyproject.toml \
    && git add -A && git -c user.email=t@t -c user.name=t commit -qm init )
rc=0; out="$(cd "$R" && NTHLAYER_FRONT_DOOR="" bash "$DOCTOR" 2>&1)" || rc=$?
if (( rc == 0 )) && ! grep -q "^SKILL-" <<<"$out"; then
    pass "eco-doctor finds no skill drift after an install"
else
    fail "eco-doctor should be clean after install, got exit $rc: $out"
fi

echo
echo "  Passed: $pass_count"
echo "  Failed: $fail_count"
(( fail_count == 0 ))

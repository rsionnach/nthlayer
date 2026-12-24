#!/usr/bin/env bash
# install-hooks.sh — install the front door's R5 hooks into the ecosystem root [opensrm-uwvw].
#
# The supervisor lock helper (r5-lock.sh), the dispatch, merge and state-guard
# hooks and the root resolver they share are versioned and tested here, under
# hooks/ (test/test_r5_hooks.sh, run by ci.yml). Claude Code runs hooks from
# the ecosystem root's .claude/hooks/, which is in no git repo, so this writes
# one stub there per hook:
#
#   <root>/.claude/hooks/<name>.sh   runs   <front door>/hooks/<name>.sh
#
# The stub names its own root to the hook (R5_ECOSYSTEM_ROOT), so the hook never
# guesses it, and never from $NTHLAYER_ECOSYSTEM_ROOT, which a gate folder sets
# to the folder (opensrm-d7ky.13). It runs the front door's MAIN checkout, so
# pulling main updates every hook. When that file is missing (the checkout moved
# or was removed) the stub refuses with exit 2 (3 for r5-lock.sh): a PreToolUse
# hook that cannot run must block, every call it matches until the checkout is
# back, which is the price of failing closed. A symlink would have left bash's
# 127, which lets the call through (opensrm-oqzp edge-cases review). Stubs are written to a temporary
# name and renamed over the target, so a hook running meanwhile never finds the
# file missing.
#
# Usage, from anywhere:
#   nthlayer/scripts/install-hooks.sh [--root DIR] [--front-door DIR] [--migrate]
#
#   --root        the ecosystem root (default: two levels above this script).
#                 It must already have a .claude/ directory.
#   --front-door  whose hooks the stubs run (default: <root>/nthlayer, the
#                 main checkout; a worktree is reaped, and its stubs would refuse).
#   --migrate     move a real file that differs from the front door's copy to
#                 <root>/.claude/hooks-preinstall/<name>, then install. Without it
#                 such a file is refused and kept.
#
# Per hook (hooks/*.sh; lib/ is sourced from the front door, never installed):
# absent -> installed; the current stub -> left alone; another stub (another
# front door) or a symlink -> replaced; a real file identical to the front
# door's hook (a pre-install copy) -> replaced; any other real file -> refused
# (it may be an unreviewed edit), or moved aside under --migrate.
#
# See docs/superpowers/decisions/r5-hooks-in-front-door.md
#
# Exit codes: 0 every hook installed · 1 one or more refused or failed · 2
# usage error, or .claude/hooks cannot be created.

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
FRONT_DOOR=""
MIGRATE=0
MARKER="# r5-hook stub, written by nthlayer/scripts/install-hooks.sh [opensrm-uwvw]; do not edit."

while (( $# )); do
    case "$1" in
        --root) [[ $# -ge 2 ]] || { echo "install-hooks: --root needs a directory" >&2; exit 2; }
                ROOT="$2"; shift 2 ;;
        --front-door) [[ $# -ge 2 ]] || { echo "install-hooks: --front-door needs a directory" >&2; exit 2; }
                FRONT_DOOR="$2"; shift 2 ;;
        --migrate) MIGRATE=1; shift ;;
        -h|--help) sed -n '2,43p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "install-hooks: unknown argument: $1" >&2; exit 2 ;;
    esac
done

if [[ ! -d "$ROOT/.claude" ]]; then
    echo "install-hooks: $ROOT has no .claude/ directory; is it the ecosystem root? (--root)" >&2
    exit 2
fi
ROOT="$(cd "$ROOT" && pwd)"
FRONT_DOOR="${FRONT_DOOR:-$ROOT/nthlayer}"
if [[ ! -d "$FRONT_DOOR/hooks" ]]; then
    echo "install-hooks: $FRONT_DOOR has no hooks/ directory (--front-door)" >&2
    exit 2
fi
FRONT_DOOR="$(cd "$FRONT_DOOR" && pwd)"
DEST="$ROOT/.claude/hooks"
ASIDE="$ROOT/.claude/hooks-preinstall"

# stub <front-door hook path>: the stub's text on stdout. A missing hook
# exits 2, the code a PreToolUse hook blocks on; r5-lock.sh, which is called,
# not registered, exits 3, its own "could not run" (its 2 means "held by
# another session", which a supervisor waits on).
stub() {
    local missing=2
    [[ "$(basename "$1")" == r5-lock.sh ]] && missing=3
    printf '#!/usr/bin/env bash\n%s\n' "$MARKER"
    printf '_hook=%q\n_missing=%s\n' "$1" "$missing"
    cat <<'EOF'
_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
if [[ ! -f "$_hook" ]]; then
  echo "r5 hook stub: refused: $_hook is missing (the front-door checkout must be present; re-run nthlayer/scripts/install-hooks.sh)" >&2
  exit "$_missing"
fi
R5_ECOSYSTEM_ROOT="$_root" exec bash "$_hook" "$@"
EOF
}

# put <name> <text>: write the stub at a temporary name, then rename it over the target.
put() {
    local tmp="$DEST/.$1.install.$$"
    printf '%s\n' "$2" > "$tmp" && chmod +x "$tmp" && mv -fT "$tmp" "$DEST/$1" \
        || { rm -f "$tmp"; return 1; }
}

mkdir -p "$DEST" || { echo "install-hooks: cannot create $DEST" >&2; exit 2; }
refused=0
shopt -s nullglob
for source in "$FRONT_DOOR"/hooks/*.sh; do
    name="$(basename "$source")"
    target="$DEST/$name"
    want="$(stub "$source")"
    if [[ -L "$target" ]]; then
        was="$(readlink "$target")"
        if put "$name" "$want"; then echo "replaced   $name (was a link to $was)"
        else echo "failed     $name: could not write $target" >&2; refused=1; fi
    elif [[ ! -e "$target" ]]; then
        if put "$name" "$want"; then echo "installed  $name"
        else echo "failed     $name: could not write $target" >&2; refused=1; fi
    elif [[ ! -f "$target" ]]; then
        echo "refused    $name: $target is not a regular file" >&2; refused=1
    elif [[ "$(cat "$target")" == "$want" ]]; then
        echo "current    $name"
    elif [[ "$(sed -n 2p "$target")" == "$MARKER" ]]; then
        if put "$name" "$want"; then echo "rewrote    $name (a stub for another front door)"
        else echo "failed     $name: could not write $target" >&2; refused=1; fi
    elif cmp -s "$target" "$source"; then
        if put "$name" "$want"; then echo "replaced   $name (was an identical copy)"
        else echo "failed     $name: could not write $target" >&2; refused=1; fi
    elif (( MIGRATE )); then
        if [[ -e "$ASIDE/$name" ]]; then
            echo "refused    $name: $ASIDE/$name already exists; move one of them by hand" >&2
            refused=1; continue
        fi
        if mkdir -p "$ASIDE" && cp -p "$target" "$ASIDE/$name" && put "$name" "$want"; then
            echo "migrated   $name (old copy at $ASIDE/$name)"
        else
            echo "failed     $name: could not move $target aside and install" >&2; refused=1
        fi
    else
        echo "refused    $name: $target differs from the front door's and is not a stub; re-run with --migrate to move it aside" >&2
        refused=1
    fi
done

exit "$refused"

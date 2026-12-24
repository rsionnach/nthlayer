#!/usr/bin/env bash
# install-hooks.sh — link the front door's R5 hooks into the ecosystem root [opensrm-uwvw].
#
# The supervisor lock helper (r5-lock.sh), the dispatch, merge and state-guard
# hooks and the root resolver they share are versioned and tested here, under
# hooks/ (test/test_r5_hooks.sh, run by ci.yml). Claude Code runs hooks from
# the ecosystem root's .claude/hooks/, which is in no git repo, so this links
# each file into the root, as install-skills.sh does for skills:
#
#   <root>/.claude/hooks/<path>  ->  <front door>/hooks/<path>
#
# A symlink to the front door's MAIN checkout, so pulling main updates every
# hook. The resolver finds the root from the link's own path
# (<root>/.claude/hooks/lib/), never from $NTHLAYER_ECOSYSTEM_ROOT, which a gate
# folder sets to the folder (opensrm-d7ky.13).
#
# Usage, from anywhere:
#   nthlayer/scripts/install-hooks.sh [--root DIR] [--front-door DIR] [--migrate]
#
#   --root        the ecosystem root (default: two levels above this script).
#                 It must already have a .claude/ directory.
#   --front-door  where the hooks are read from (default: <root>/nthlayer, the
#                 main checkout; a worktree is reaped, and its links with it).
#   --migrate     move a real file that differs from the front door's copy to
#                 <root>/.claude/hooks-preinstall/<path>, then link. Without it
#                 such a file is refused and kept.
#
# Per file: absent -> linked; a link to the front door's copy -> left alone; a
# link anywhere else, or a broken one -> replaced; a real file identical to the
# front door's -> replaced by the link; a real file that differs -> refused
# (it may be an unreviewed edit), or moved aside under --migrate.
#
# Exit codes: 0 every hook installed · 1 one or more refused or failed · 2
# usage error, or .claude/hooks cannot be created.

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
FRONT_DOOR=""
MIGRATE=0

while (( $# )); do
    case "$1" in
        --root) [[ $# -ge 2 ]] || { echo "install-hooks: --root needs a directory" >&2; exit 2; }
                ROOT="$2"; shift 2 ;;
        --front-door) [[ $# -ge 2 ]] || { echo "install-hooks: --front-door needs a directory" >&2; exit 2; }
                FRONT_DOOR="$2"; shift 2 ;;
        --migrate) MIGRATE=1; shift ;;
        -h|--help) sed -n '2,34p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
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

mkdir -p "$DEST" || { echo "install-hooks: cannot create $DEST" >&2; exit 2; }
refused=0
while IFS= read -r rel; do
    source="$FRONT_DOOR/hooks/$rel"
    target="$DEST/$rel"
    mkdir -p "$(dirname "$target")" || { echo "failed     $rel: cannot create $(dirname "$target")" >&2; refused=1; continue; }
    if [[ -L "$target" ]]; then
        current="$(readlink "$target")"
        if [[ -e "$target" && "$(readlink -f "$target")" == "$(readlink -f "$source")" ]]; then
            echo "current    $rel"
            continue
        fi
        if rm "$target" && ln -s "$source" "$target"; then
            echo "relinked   $rel (was -> $current)"
        else
            echo "failed     $rel: could not relink $target" >&2; refused=1
        fi
    elif [[ -e "$target" ]]; then
        if [[ -f "$target" ]] && cmp -s "$target" "$source"; then
            if rm "$target" && ln -s "$source" "$target"; then
                echo "linked     $rel (was an identical copy)"
            else
                echo "failed     $rel: could not link $target" >&2; refused=1
            fi
        elif (( MIGRATE )) && [[ -f "$target" ]]; then
            if [[ -e "$ASIDE/$rel" ]]; then
                echo "refused    $rel: $ASIDE/$rel already exists; move one of them by hand" >&2
                refused=1; continue
            fi
            if mkdir -p "$(dirname "$ASIDE/$rel")" && mv "$target" "$ASIDE/$rel" && ln -s "$source" "$target"; then
                echo "migrated   $rel (old copy at $ASIDE/$rel)"
            else
                echo "failed     $rel: could not move $target aside and link" >&2; refused=1
            fi
        else
            echo "refused    $rel: $target is not a link and differs from the front door's; re-run with --migrate to move it aside" >&2
            refused=1
        fi
    elif ln -s "$source" "$target"; then
        echo "installed  $rel"
    else
        echo "failed     $rel: could not link $target" >&2
        refused=1
    fi
done < <(cd "$FRONT_DOOR/hooks" && find . -type f -name '*.sh' | sed 's|^\./||' | sort)

exit "$refused"

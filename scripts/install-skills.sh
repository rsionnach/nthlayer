#!/usr/bin/env bash
# install-skills.sh — link the front door's skills into the ecosystem root [opensrm-pcb2.1].
#
# The procedure skills every lane runs (`/lane`) are versioned and reviewed here,
# under skills/<name>/. Claude Code loads skills from the ecosystem root's
# .claude/skills/, which is in no git repo, so a skill written only there is
# never reviewed and drifts. This links each shipped skill into the root:
#
#   <root>/.claude/skills/<name>  ->  <front door>/skills/<name>
#
# A symlink to the front door's MAIN checkout, so pulling main updates every
# lane's procedure and nothing else has to be re-run. eco-doctor reports a
# skill that is not installed (SKILL-MISSING) or differs from the front door's
# (SKILL-DRIFT), and a gate refuses on either.
#
# Usage, from anywhere:
#   nthlayer/scripts/install-skills.sh [--root DIR] [--front-door DIR]
#
#   --root        the ecosystem root (default: two levels above this script,
#                 which is the root for the main checkout and for a sibling
#                 worktree alike). It must already have a .claude/ directory.
#   --front-door  where the skills are read from (default: <root>/nthlayer, the
#                 main checkout; a worktree is reaped, and its links with it).
#
# Per skill: absent -> linked; a link to the front door's copy -> left alone; a
# link anywhere else, or a broken one -> replaced; a real directory or file ->
# refused and left as it is (it may be someone's unreviewed edit: move it aside
# and re-run).
#
# Exit codes: 0 every skill installed · 1 one or more refused or failed to
# link · 2 usage error, or .claude/skills cannot be created.

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
FRONT_DOOR=""

while (( $# )); do
    case "$1" in
        --root) [[ $# -ge 2 ]] || { echo "install-skills: --root needs a directory" >&2; exit 2; }
                ROOT="$2"; shift 2 ;;
        --front-door) [[ $# -ge 2 ]] || { echo "install-skills: --front-door needs a directory" >&2; exit 2; }
                FRONT_DOOR="$2"; shift 2 ;;
        -h|--help) sed -n '2,31p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "install-skills: unknown argument: $1" >&2; exit 2 ;;
    esac
done

if [[ ! -d "$ROOT/.claude" ]]; then
    echo "install-skills: $ROOT has no .claude/ directory; is it the ecosystem root? (--root)" >&2
    exit 2
fi
ROOT="$(cd "$ROOT" && pwd)"
FRONT_DOOR="${FRONT_DOOR:-$ROOT/nthlayer}"
if [[ ! -d "$FRONT_DOOR/skills" ]]; then
    echo "install-skills: $FRONT_DOOR has no skills/ directory (--front-door)" >&2
    exit 2
fi
FRONT_DOOR="$(cd "$FRONT_DOOR" && pwd)"

mkdir -p "$ROOT/.claude/skills" || { echo "install-skills: cannot create $ROOT/.claude/skills" >&2; exit 2; }
refused=0
shopt -s nullglob
for source in "$FRONT_DOOR"/skills/*/; do
    source="${source%/}"
    [[ -f "$source/SKILL.md" ]] || continue
    name="$(basename "$source")"
    target="$ROOT/.claude/skills/$name"
    if [[ -L "$target" ]]; then
        current="$(readlink "$target")"
        if [[ -e "$target" && "$(cd "$target" && pwd -P)" == "$(cd "$source" && pwd -P)" ]]; then
            echo "current    $name"
            continue
        fi
        if ! { rm "$target" && ln -s "$source" "$target"; }; then
            echo "failed     $name: could not relink $target (was -> $current)" >&2
            refused=1
            continue
        fi
        echo "relinked   $name (was -> $current)"
    elif [[ -e "$target" ]]; then
        echo "refused    $name: $target is not a link; move it aside and re-run" >&2
        refused=1
    elif ln -s "$source" "$target"; then
        echo "installed  $name"
    else
        echo "failed     $name: could not link $target" >&2
        refused=1
    fi
done

exit "$refused"

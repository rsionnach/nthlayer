#!/usr/bin/env bash
# resolve-ecosystem-root.sh — the one place r5-lock.sh and r5-parallel-block.sh
# find the ecosystem root, the directory whose .claude/ holds every gate's lock
# and state. Both source it, so the helper and the hook cannot resolve to
# different roots (two lockfiles for one gate, the failure it exists to stop).
#
# Exports: ECOSYSTEM_ROOT (absolute path; no trailing slash).
# Returns non-zero if the root cannot be located — callers must handle.
#
# Resolution order [opensrm-d7ky.13, opensrm-uwvw]:
#   1. $R5_ECOSYSTEM_ROOT, when set: an explicit root (the hooks sandbox).
#   2. Where it was sourced from: <root>/.claude/hooks/lib/, the path the
#      workspace links (scripts/install-hooks.sh) give it, is <root>.
#   3. Walk up from $PWD to the pyproject.toml naming "nthlayer-ecosystem".
#
# It never reads $NTHLAYER_ECOSYSTEM_ROOT. A gate folder's environment sets
# that to the folder (front-door seam tests read it as the root of the members
# under test), and a lock call made with it loaded looked for the lock in
# <folder>/.claude, refused, and left an empty <folder>/.claude that made
# teardown refuse (opensrm-d7ky.13, seen in the first folder gate).

# Idempotent source: skip if already resolved in this process.
if [[ -n "${ECOSYSTEM_ROOT:-}" && -d "$ECOSYSTEM_ROOT" ]]; then
  return 0 2>/dev/null || exit 0
fi

_SENTINEL='name = "nthlayer-ecosystem"'

# 1. Explicit root.
if [[ -n "${R5_ECOSYSTEM_ROOT:-}" ]]; then
  if [[ -d "$R5_ECOSYSTEM_ROOT/.claude" ]]; then
    ECOSYSTEM_ROOT="$(cd "$R5_ECOSYSTEM_ROOT" && pwd)"
    export ECOSYSTEM_ROOT
    return 0 2>/dev/null || exit 0
  fi
  printf 'resolve-ecosystem-root: R5_ECOSYSTEM_ROOT has no .claude/: %s\n' "$R5_ECOSYSTEM_ROOT" >&2
  return 1 2>/dev/null || exit 1
fi

# 2. The installed location. `cd` keeps the logical path, so a link at
#    <root>/.claude/hooks/lib/ reads as that, not as the front door it targets.
_lib_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ "$_lib_dir" == */.claude/hooks/lib ]]; then
  ECOSYSTEM_ROOT="${_lib_dir%/.claude/hooks/lib}"
  export ECOSYSTEM_ROOT
  return 0 2>/dev/null || exit 0
fi

# 3. Walk up from PWD looking for the sentinel pyproject.toml.
_dir="$PWD"
while [[ "$_dir" != "/" && -n "$_dir" ]]; do
  if [[ -f "$_dir/pyproject.toml" ]] && grep -qF "$_SENTINEL" "$_dir/pyproject.toml" 2>/dev/null; then
    ECOSYSTEM_ROOT="$_dir"
    export ECOSYSTEM_ROOT
    return 0 2>/dev/null || exit 0
  fi
  _dir="$(dirname "$_dir")"
done

printf 'resolve-ecosystem-root: cannot locate the ecosystem root from PWD=%s\n' "$PWD" >&2
printf '  tried: $R5_ECOSYSTEM_ROOT, the installed .claude/hooks/lib/, walk-up from PWD\n' >&2
return 1 2>/dev/null || exit 1

#!/usr/bin/env bash
# meta-resolve-check.sh — does `pip install nthlayer` get each tier's newest
# in-range release? [opensrm-z1kq]
#
# The meta-package depends on compatible ranges, one per tier. If one tier's
# newest release needs something another tier refuses (say nthlayer-common 6
# while another caps it below 6), resolvers do not fail: they fall back to an
# older in-range release, the install succeeds, and users silently get a stale
# tier. A plain resolve stays green through that, so this compares each tier
# resolved ALONE (its newest in range) with all four resolved TOGETHER, and
# fails when any tier is held back.
#
# It also fails when a tier's newest release is OUTSIDE its range (a new
# major, say): the ranges then need raising and a meta release cut. Exact pins went
# stale that way for majors at a time (opensrm-z1kq), and nothing noticed.
#
# And it fails when a range spans more than one major (RANGE), such as a
# floor left behind when the ceiling was raised [opensrm-jz03].
#
# Usage, from the front-door repo root: scripts/meta-resolve-check.sh
# Needs uv. Resolves against PyPI, so a PyPI outage also fails it; read the
# output before treating a red run as a regression.
#
# Exit codes: 0 every tier at its newest in-range release; non-zero otherwise
# (a tier held back or unresolvable, a range over two majors, no requirements read, or uv itself
# failing, e.g. the four ranges do not co-resolve or PyPI is unreachable).

set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."
PY=3.11
COMPILE=(uv pip compile --quiet --no-header --no-annotate --python "$PY")

# The tier requirements, straight from the pyproject (tomllib needs 3.11).
reqs=$(uv run --quiet --isolated --no-project --python "$PY" python -c '
import tomllib
for d in tomllib.load(open("meta-package/pyproject.toml", "rb"))["project"]["dependencies"]:
    print(d)
')

if [ -z "$reqs" ]; then
    echo "no dependencies read from meta-package/pyproject.toml" >&2
    exit 1
fi

fail=0

# Each range spans one major (z1kq: floor the release current when it was
# set, ceiling the next major). The resolve checks below cannot see a floor
# left in the previous major: `>=4.0.2,<6` still installs 5.x where nothing
# is installed, but lets an environment holding 4.x satisfy the meta release
# that says it installs 5.x [opensrm-jz03].
spans=$(printf '%s\n' "$reqs" | uv run --quiet --isolated --no-project --python "$PY" python -c '
import sys
for req in filter(None, map(str.strip, sys.stdin)):
    bounds = {}
    for part in req.split(","):
        for op in (">=", "<"):
            if op in part:
                bounds[op] = part.split(op, 1)[1].strip()
                if op == ">=":
                    bounds["name"] = part.split(op, 1)[0].strip()
    name = bounds.get("name", req)
    if ">=" not in bounds or "<" not in bounds:
        print(f"RANGE      {name}: not a >=floor,<ceiling range ({req})")
        continue
    floor, ceiling = bounds[">="], bounds["<"]
    if not ceiling.isdigit() or int(floor.split(".")[0]) != int(ceiling) - 1:
        print(f"RANGE      {name}: floor {floor} is not in the major below the ceiling {ceiling}")
')
if [ -n "$spans" ]; then
    printf '%s\n' "$spans"
    fail=1
fi

together=$("${COMPILE[@]}" meta-package/pyproject.toml)

while IFS= read -r req; do
    [ -n "$req" ] || continue
    name=${req%%[<>=!~ ]*}
    alone=$(printf '%s\n' "$req" | "${COMPILE[@]}" - | grep -E "^${name}==" || true)
    newest=$(printf '%s\n' "$name" | "${COMPILE[@]}" - | grep -E "^${name}==" || true)
    with=$(printf '%s\n' "$together" | grep -E "^${name}==" || true)
    if [ -z "$alone" ] || [ -z "$with" ]; then
        echo "UNRESOLVED $name: alone ${alone:-none}, together ${with:-none} (unsatisfiable, or a name uv spells differently)"
        fail=1
    elif [ "$newest" != "$alone" ]; then
        echo "OUT OF RANGE $name: newest release ${newest:-none} is outside the range; raise it and release the meta-package"
        fail=1
    elif [ "$alone" != "$with" ]; then
        echo "HELD BACK  $name: newest in range $alone, installed together $with"
        fail=1
    else
        echo "ok         $with"
    fi
done <<< "$reqs"

exit "$fail"

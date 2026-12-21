#!/usr/bin/env bash
# Records what published nthlayer-generate prints, for test/test_action.py's
# fake `nthlayer` [opensrm-crpf]. The fixtures must come from the release
# action.yml pins, never be written by hand: re-run this when the pin moves.
#
#   bash test/fixtures/action/record.sh 5.0.14
#
# Each scenario directory holds, per invocation key, <key>.out (stdout),
# <key>.err (stderr) and <key>.code (exit code). Keys: plan-json, plan-sarif,
# plan-markdown, validate, apply; plan-sarif also has <key>.file, the SARIF
# document plan wrote to its --output path.
set -euo pipefail
version=${1:?usage: record.sh <nthlayer-generate version>}
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../../.." && pwd)
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
G=(uvx -q --from "nthlayer-generate==$version" nthlayer)

cp "$repo/docs-site/examples/checkout-api.yaml" "$work/"
cp -r "$repo/docs-site/examples/slos" "$work/"
# A v2 manifest the parser refuses: spec.owner is required
# (opensrm spec/v2/schema.json, ServiceManifest.spec.required).
printf 'apiVersion: opensrm.nthlayer.io/v2\nkind: ServiceManifest\nmetadata:\n  name: broken\nspec: {}\n' > "$work/broken.yaml"

record() {  # record <scenario> <key> <args...>
  local dir="$here/$1" key=$2; shift 2
  mkdir -p "$dir"
  set +e
  (cd "$work" && "${G[@]}" "$@") > "$dir/$key.out" 2> "$dir/$key.err"
  echo $? > "$dir/$key.code"
  set -e
}
for scenario in pass:checkout-api.yaml fail:broken.yaml; do
  name=${scenario%%:*} file=${scenario#*:}
  record "$name" plan-json plan "$file" --format json
  rm -f "$work/results.sarif"
  record "$name" plan-sarif plan "$file" --format sarif --output results.sarif
  if [ -f "$work/results.sarif" ]; then cp "$work/results.sarif" "$here/$name/plan-sarif.file"; fi
  record "$name" plan-markdown plan "$file" --format markdown
  record "$name" validate validate "$file"
  record "$name" apply apply "$file" --output-dir out
done
# A usage error: a flag plan does not take (argparse exits 2).
record usage plan-json plan checkout-api.yaml --prometheus-url http://x --format json
echo "$version" > "$here/VERSION"

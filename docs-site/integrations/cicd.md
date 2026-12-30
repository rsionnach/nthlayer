---
sources:
  path:
    - nthlayer/action.yml
    - nthlayer/.github/workflows/action-smoke.yml
  symbol:
    - nthlayer-generate/src/nthlayer_generate/cli/apply.py::apply_command
  command:
    - nthlayer-generate:nthlayer plan --format --output
    - nthlayer-generate:nthlayer validate
    - nthlayer-generate:nthlayer apply --output-dir --skip --lint
    - nthlayer-workers:nthlayer-workers gate --service --commit-sha --core-url --allow-missing-evidence
---

# CI/CD

NthLayer has two places in a pipeline:

- **Build time:** nthlayer-generate checks each manifest and compiles it. It needs no running services, so it fits any CI job. Its CLI is `nthlayer`.
- **Deploy time:** `nthlayer-workers gate` asks a running nthlayer-core whether the service has error budget left, before the deploy step. See [Deployment gates](../concepts/deployment-gates.md).

## The GitHub Action

`uses: rsionnach/nthlayer@<commit sha>` installs nthlayer-generate 7.2.3 and runs one command on one srm/v2 manifest:

| `command` | What it reports |
|---|---|
| `plan` (default) | `status`, `errors`, `warnings` and `json-result` from plan's JSON, a SARIF file for code scanning, and a PR comment |
| `validate` | pass or fail from the exit code |
| `apply` | pass or fail from the exit code; files go to `.nthlayer-output/generated`, nothing is pushed |

`fail-on` (`error`, `warning` or `none`) decides which findings fail the step. A run that cannot reach a verdict (a missing or unreadable service manifest, an unsupported `command`, an invalid `fail-on`, a usage error, a crash, or a plan result it cannot read) fails whatever `fail-on` says; the `undecided` output is then `true`, and the failing step says why, once. The `prometheus-*` and `grafana-*` inputs are ignored: no command the action runs reads them. Pin the action to a commit SHA; the repository has no version tag for it yet.

Use it twice, once with each command. Only `validate` checks the manifest against the OpenSRM v2 schema: `plan` passes a `metadata.name` the schema refuses.

```yaml
- uses: rsionnach/nthlayer@<commit sha>
  with:
    command: validate
    service: services/checkout-api.yaml
- uses: rsionnach/nthlayer@<commit sha>
  if: ${{ !cancelled() }}   # report the plan even when validate failed
  with:
    command: plan
    service: services/checkout-api.yaml
    fail-on: error
```

Keep `plan` last if a later step reads its files: each use clears the previous one's from `.nthlayer-output`.

Running the CLI yourself, as below, gives you the other commands and every flag.

## Build time: validate, compile, check for drift

Install a pinned version. nthlayer-generate needs Python 3.11 or later.

```bash
pip install nthlayer-generate==7.2.3
```

Then, per manifest. `apply` and `validate` take one file each, so loop:

```bash
set -euo pipefail
for f in services/*.yaml; do
  name=$(basename "$f" .yaml)
  nthlayer validate "$f"
  nthlayer apply "$f" --output-dir "generated/$name" --skip backstage
done
test -z "$(git status --porcelain generated/)" || {
  git status --short generated/
  echo "generated/ is out of date: run nthlayer apply and commit the result" >&2
  exit 1
}
```

What each step does:

- **`nthlayer validate`** checks the manifest against the OpenSRM v2 schema, loads it through nthlayer-common's parser, and exits `1` if either fails. The file name must be `<service>.yaml` (or end in `.reliability.yaml`). See [Shift left](../concepts/shift-left.md) for what it catches and what it does not.
- **`nthlayer apply`** writes `alerts.yaml`, `dashboard.json`, `recording-rules.yaml` and `sloth/` for the service, and exits `1` if generation fails. See [apply](../commands/apply.md).
- **The `git status` check** fails the job when a manifest changed but the committed output did not. This is the point of committing `generated/`: reviewers see the rule and dashboard changes a manifest edit causes, and your deploy tooling (Prometheus rule files, Grafana provisioning) reads reviewed files. The check uses `git status` rather than `git diff` so a new, uncommitted file also counts.

`--skip backstage` is there because `backstage.json` carries a `generatedAt` timestamp, so it differs on every run and the check would always fail. Everything else apply writes was byte-for-byte the same across runs.

Optional checks on the output:

```bash
nthlayer apply "$f" --output-dir "generated/$name" --skip backstage --lint
nthlayer validate-metadata "generated/$name/alerts.yaml"
```

`--lint` runs [pint](https://github.com/cloudflare/pint) on the alerts, and exits `1` if pint is not installed, so install pint on the runner. See [Linting](../validate/linting.md).

An srm/v1 manifest must be upgraded first: `nthlayer migrate-manifest` converts it to srm/v2.

### Pushing from CI

`apply` can push as well as write. Either push exits `1` if it did not happen, including when its variables are unset:

- `--push-grafana` sends the dashboard. See [Grafana](grafana.md).
- `--push-ruler` sends the recording rules and alerts. See [Mimir/Cortex](mimir.md).

If your deploy tooling already loads the committed files, you need neither.

## Deploy time: the gate

```bash
pip install nthlayer-workers==9.1.0
nthlayer-workers gate --service checkout-api --commit-sha "$GIT_SHA" --core-url "$NTHLAYER_CORE_URL"
```

| Exit | Decision | Meaning |
|---|---|---|
| `0` | `APPROVED` or `WARNING` | Deploy. A warning is also printed on stderr. |
| `2` | `BLOCKED` | Do not deploy. |
| `1` | `COULD_NOT_EVALUATE`, or an error | The gate could not decide: no fresh SLO reading for the service, core unreachable, no manifest for it, or an unknown tier. |

Decide what exit `1` means for you. Under `set -e` it fails the job like `2` does, which is the safe default. To deploy anyway when the gate cannot decide, handle it explicitly:

```bash
set +e
nthlayer-workers gate --service checkout-api --core-url "$NTHLAYER_CORE_URL"
rc=$?
set -e
[ "$rc" -eq 2 ] && exit 1
[ "$rc" -eq 1 ] && echo "gate could not decide; deploying" >&2
```

The gate needs the CI runner to reach core, a running `nthlayer-workers serve` whose observe module posts SLO readings, and generate's recording rules loaded into Prometheus. If core runs with a tokens file, set `NTHLAYER_CORE_TOKEN` to a token with the `writer` role.

A service with no reading from the last three minutes exits `1`, so a new service fails the gate until observe has collected it once. `--allow-missing-evidence` turns only that case into a warning. Thresholds, how several SLOs are weighed and the JSON it prints are in [Deployment gates](../concepts/deployment-gates.md).

## Example: GitHub Actions

```yaml
name: reliability
on: [pull_request, push]

jobs:
  generate:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install nthlayer-generate==7.2.3
      - name: Validate, compile, check generated/ is current
        run: |
          set -euo pipefail
          for f in services/*.yaml; do
            name=$(basename "$f" .yaml)
            nthlayer validate "$f"
            nthlayer apply "$f" --output-dir "generated/$name" --skip backstage
          done
          test -z "$(git status --porcelain generated/)" || { git status --short generated/; exit 1; }

  deploy:
    if: github.ref == 'refs/heads/main'
    needs: generate
    runs-on: ubuntu-latest
    steps:
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install nthlayer-workers==9.1.0
      - name: Deployment gate
        run: >
          nthlayer-workers gate --service checkout-api
          --commit-sha "${{ github.sha }}"
          --core-url "${{ secrets.NTHLAYER_CORE_URL }}"
        env:
          NTHLAYER_CORE_TOKEN: ${{ secrets.NTHLAYER_CORE_TOKEN }}
      # your deploy step here
```

The same commands work in any CI system; nothing above depends on GitHub.

## Sources

- nthlayer-generate 7.2.3, run 2026-12-28: `nthlayer apply --help`; `nthlayer validate` and `nthlayer apply` on `docs-site/examples/checkout-api.yaml`, twice into separate directories and diffed (only `backstage.json`'s `generatedAt` differed), with `--skip backstage`, after editing a generated file (apply rewrote it), and with two files (`unrecognized arguments`)
- nthlayer-generate: `pyproject.toml:11` (Python 3.11+), `:128-130` (`nthlayer` console script); `src/nthlayer_generate/demo.py:465-517` (`apply` takes one `service_yaml`; `--skip`, `--lint`, push flags), `:623` (`validate`); `src/nthlayer_generate/generators/backstage.py:256` (`generatedAt`); `src/nthlayer_generate/cli/apply.py:227-241` (lint and push after apply, exit codes), `:244-293` (pint missing: exit 1); `src/nthlayer_generate/specs/validator.py:389-397` (file name rule)
- nthlayer-workers 9.1.0, run 2026-12-30: `nthlayer-workers gate --help`; runs against an unreachable core (exit `1`, `could not fetch manifest`) and with no reading (exit `1`, `COULD_NOT_EVALUATE`)
- nthlayer-workers: `src/nthlayer_workers/cli.py` (`gate` flags; `_run_gate`, exit codes); `pyproject.toml` (Python version, console script)
- nthlayer (front door): `action.yml` (pinned nthlayer-generate, the three commands, fail-closed result handling); `test/test_action.py`; `.github/workflows/action-smoke.yml`
- `nthlayer plan` and `nthlayer validate`, nthlayer-generate 7.2.3, run 2026-12-28 on a copy of `checkout-api.yaml` with `metadata.name: Checkout_API` (plan exits 0, validate 1)
- Beads: opensrm-crpf (action), opensrm-3r0b (its pin)

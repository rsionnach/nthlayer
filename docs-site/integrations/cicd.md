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
    - nthlayer-workers:nthlayer-workers gate --service --commit-sha --core-url
---

# CI/CD

NthLayer has two places in a pipeline:

- **Build time:** nthlayer-generate checks each manifest and compiles it. It needs no running services, so it fits any CI job. Its CLI is `nthlayer`.
- **Deploy time:** `nthlayer-workers gate` asks a running nthlayer-core whether the service has error budget left, before the deploy step. See [Deployment gates](../concepts/deployment-gates.md).

## The GitHub Action

`uses: rsionnach/nthlayer@<commit sha>` installs nthlayer-generate 5.0.14 and runs one command on one srm/v2 manifest:

| `command` | What it reports |
|---|---|
| `plan` (default) | `status`, `errors`, `warnings` and `json-result` from plan's JSON, a SARIF file for code scanning, and a PR comment |
| `validate` | pass or fail from the exit code |
| `apply` | pass or fail from the exit code; files go to `.nthlayer-output/generated`, nothing is pushed |

`fail-on` (`error`, `warning` or `none`) decides which findings fail the step. A run that cannot reach a verdict (a missing or unreadable service manifest, an unsupported `command`, an invalid `fail-on`, a usage error, a crash, or a plan result it cannot read) fails whatever `fail-on` says; the `undecided` output is then `true`, and the failing step says why, once. The `prometheus-*` and `grafana-*` inputs are ignored: no command the action runs reads them. Pin the action to a commit SHA; the repository has no version tag for it yet.

```yaml
- uses: rsionnach/nthlayer@<commit sha>
  with:
    service: services/checkout-api.yaml
    fail-on: error
```

Running the CLI yourself, as below, gives you the other commands and every flag.

## Build time: validate, compile, check for drift

Install a pinned version. nthlayer-generate needs Python 3.11 or later.

```bash
pip install nthlayer-generate==5.0.14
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

- **`nthlayer validate`** loads the manifest through nthlayer-common's parser and exits `1` if it does not load. The file name must be `<service>.yaml` (or end in `.reliability.yaml`). It does not check the OpenSRM JSON schema (opensrm-riz4); see [Shift left](../concepts/shift-left.md) for what it catches and the schema check to run beside it.
- **`nthlayer apply`** writes `alerts.yaml`, `dashboard.json`, `recording-rules.yaml` and `sloth/` for the service, and exits `1` if generation fails. See [apply](../commands/apply.md).
- **The `git status` check** fails the job when a manifest changed but the committed output did not. This is the point of committing `generated/`: reviewers see the rule and dashboard changes a manifest edit causes, and your deploy tooling (Prometheus rule files, Grafana provisioning) reads reviewed files. The check uses `git status` rather than `git diff` so a new, uncommitted file also counts.

`--skip backstage` is there because `backstage.json` carries a `generatedAt` timestamp, so it differs on every run and the check would always fail. Everything else apply writes was byte-for-byte the same across runs.

Optional checks on the output:

```bash
nthlayer apply "$f" --output-dir "generated/$name" --skip backstage --lint
nthlayer validate-metadata "generated/$name/alerts.yaml"
```

`--lint` runs [pint](https://github.com/cloudflare/pint) on the alerts, but if pint is not installed it prints a warning and still exits `0` (opensrm-riz4). Install pint on the runner, or run `nthlayer lint`, which exits `1` without it. See [Linting](../validate/linting.md).

An srm/v1 manifest must be upgraded first: `nthlayer migrate-manifest` converts it to srm/v2.

### Pushing from CI

`apply` can push as well as write, but check what each flag does on failure:

- `--push-grafana` exits `0` when the variables are unset or Grafana refuses the push. See [Grafana](grafana.md).
- `--push-ruler` does not work against Mimir or Cortex in 5.0.14. See [Mimir/Cortex](mimir.md).

Loading the committed files from your deploy tooling avoids both.

## Deploy time: the gate

```bash
pip install nthlayer-workers==5.7.0
nthlayer-workers gate --service checkout-api --commit-sha "$GIT_SHA" --core-url "$NTHLAYER_CORE_URL"
```

| Exit | Decision | Meaning |
|---|---|---|
| `0` | `APPROVED` or `WARNING` | Deploy. A warning is also printed on stderr. |
| `2` | `BLOCKED` | Do not deploy. |
| `1` | (error) | The gate could not decide: core unreachable, no manifest for the service, or the readings could not be read. |

Decide what exit `1` means for you. Under `set -e` it fails the job like `2` does, which is the safe default. To deploy anyway when core is down, handle it explicitly:

```bash
set +e
nthlayer-workers gate --service checkout-api --core-url "$NTHLAYER_CORE_URL"
rc=$?
set -e
[ "$rc" -eq 2 ] && exit 1
[ "$rc" -eq 1 ] && echo "gate could not decide; deploying" >&2
```

The gate needs the CI runner to reach core, a running `nthlayer-workers serve` whose observe module posts SLO readings, and generate's recording rules loaded into Prometheus. A service with no readings at all is approved by default, so confirm readings exist before relying on it. Thresholds, the averaging rule and the JSON it prints are in [Deployment gates](../concepts/deployment-gates.md).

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
      - run: pip install nthlayer-generate==5.0.14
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
      - run: pip install nthlayer-workers==5.7.0
      - name: Deployment gate
        run: >
          nthlayer-workers gate --service checkout-api
          --commit-sha "${{ github.sha }}"
          --core-url "${{ secrets.NTHLAYER_CORE_URL }}"
      # your deploy step here
```

The same commands work in any CI system; nothing above depends on GitHub.

## Sources

- nthlayer-generate 5.0.14: `nthlayer apply --help`; `nthlayer validate` and `nthlayer apply` on `docs-site/examples/checkout-api.yaml`, twice into separate directories and diffed (only `backstage.json`'s `generatedAt` differed), with `--skip backstage`, after editing a generated file (apply rewrote it), and with two files (`unrecognized arguments`)
- nthlayer-generate: `pyproject.toml:11` (Python 3.11+), `:128-130` (`nthlayer` console script); `src/nthlayer_generate/demo.py:461-498` (`apply` takes one `service_yaml`; `--skip`, `--lint`, push flags), `:600` (`validate`); `src/nthlayer_generate/generators/backstage.py:247` (`generatedAt`); `src/nthlayer_generate/cli/apply.py:180-194` (lint and push after apply, exit codes), `:199-210` (pint missing: warning, exit 0); `src/nthlayer_generate/specs/validator.py:283-291` (file name rule)
- nthlayer-workers 5.7.0: `nthlayer-workers gate --help`; a run against an unreachable core (exit `1`, `could not fetch manifest`)
- nthlayer-workers: `src/nthlayer_workers/cli.py:80-87` (`gate` flags), `:193-201` (exit codes); `pyproject.toml:11, 92-93`
- nthlayer (front door): `action.yml` (pinned nthlayer-generate, the three commands, fail-closed result handling); `test/test_action.py`; `.github/workflows/action-smoke.yml`
- Beads: opensrm-crpf (action), opensrm-riz4 (validate skips the schema; `--lint` without pint exits 0)

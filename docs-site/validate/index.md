# Validation overview

nthlayer-generate's CLI, `nthlayer`, can check a manifest and the rules it compiles before anything is deployed. None of these checks needs core, workers or a model. They are the build-time half of [reliability shift left](../concepts/shift-left.md); the runtime half is the [deployment gate](../concepts/deployment-gates.md), `nthlayer-workers gate`, which needs a running core.

Commands below are from nthlayer-generate 5.0.14.

## What each check looks at

| Command | Checks | Needs | Works on srm/v2? |
|---|---|---|---|
| `nthlayer validate <manifest>` | The manifest loads through nthlayer-common's parser; contracts; with `--registry-dir`, dependency expectations against other services' contracts | Nothing | Yes |
| [`nthlayer lint <alerts.yaml>`](linting.md), or `nthlayer apply --lint` | Generated alert rules, with pint | pint on `PATH` | Yes (checks generated output) |
| [`nthlayer validate-metadata <alerts.yaml>`](../commands/validate-metadata.md) | Alert labels, annotations and runbook URLs | Nothing (`--check-urls` makes HTTP requests) | Yes (checks generated output) |
| [`nthlayer validate-slo <manifest>`](../commands/validate-slo.md) | That the metrics in each SLO's query exist in Prometheus | A Prometheus URL | Partly: see its limits |
| [`nthlayer validate-spec <manifest>`](../commands/validate-spec.md) | OPA/Rego policies | conftest for custom policies | **No**: legacy format only |

`nthlayer validate` is described in [shift left](../concepts/shift-left.md#nthlayer-validate-the-manifest), with real error output. It does not check the manifest against the OpenSRM JSON schema (opensrm-riz4), so run the schema check from [AUTHORING.md §8](https://github.com/rsionnach/opensrm/blob/main/spec/v2/AUTHORING.md#8-validating-your-manifest) as well.

## A build-time job

Each command takes one file, so loop over services in CI:

```bash
for f in services/*.yaml; do
  name=$(basename "$f" .yaml)
  nthlayer validate "$f"
  nthlayer apply "$f" --output-dir "generated/$name" --lint
  nthlayer validate-metadata "generated/$name/alerts.yaml"
done
```

Install pint on the runner: without it `apply --lint` prints a warning and exits `0`, so the lint step never runs (opensrm-riz4). `nthlayer lint` exits `1` instead.

Then, before the deploy step and against a running core, run `nthlayer-workers gate --service <name> --core-url ...`. See [deployment gates](../concepts/deployment-gates.md) and [CI/CD](../integrations/cicd.md).

## Exit codes

| Command | 0 | 1 | 2 |
|---|---|---|---|
| `validate` | Loads | Does not load | |
| `lint` | pint found no errors | pint found errors, or pint is missing | |
| `validate-metadata` | Clean | Warnings only | Errors, or the file is missing |
| `validate-slo` | Every SLO "valid" | A metric missing | Manifest does not load |
| `validate-spec` | Clean, or no files found | Warnings only | Errors |

Each command page has the detail.

## Known limits

- `validate` skips the JSON schema (opensrm-riz4).
- `apply --lint` without pint exits `0` (opensrm-riz4).
- `validate-metadata --strict` fails on generate's own `SLONotEvaluable` alerts, which carry no `runbook_url` (opensrm-riz4).
- `validate-spec` reads only the legacy flat format, and a directory of srm/v2 manifests passes with nothing checked (opensrm-0rnn).
- `validate-slo` reports metrics as found when it has no Prometheus URL or cannot reach Prometheus. See [its page](../commands/validate-slo.md#limits).

An srm/v1 manifest must be upgraded before any of this: `nthlayer migrate-manifest` converts it to srm/v2.

## Sources

- nthlayer-generate 5.0.14: `--help` for `validate`, `lint`, `validate-metadata`, `validate-slo`, `validate-spec`, `apply`; each run on `docs-site/examples/checkout-api.yaml` and `refund-approver.yaml` or their generated `alerts.yaml`
- nthlayer-generate: `src/nthlayer_generate/demo.py:462` (`apply` takes one positional), `:600-623` (`validate`, `lint` parsers)
- nthlayer-generate: `src/nthlayer_generate/cli/lint.py:28-36`, `:73` (lint exit codes); `src/nthlayer_generate/cli/apply.py:197-213` (`--lint` without pint returns 0)
- nthlayer-generate: `src/nthlayer_generate/cli/validate_metadata.py:50`, `:60`, `:107-115`; `src/nthlayer_generate/cli/validate_slo.py:394`, `:431-438`; `src/nthlayer_generate/cli/validate_spec.py:52-66`, `:88-96`
- opensrm: `spec/v2/AUTHORING.md` §8
- opensrm beads: opensrm-riz4, opensrm-0rnn

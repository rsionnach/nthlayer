# Validation overview

nthlayer-generate's CLI, `nthlayer`, can check a manifest and the rules it compiles before anything is deployed. None of these checks needs core, workers or a model. They are the build-time half of [reliability shift left](../concepts/shift-left.md); the runtime half is the [deployment gate](../concepts/deployment-gates.md), `nthlayer-workers gate`, which needs a running core.

Commands below are from nthlayer-generate 7.2.3.

## What each check looks at

| Command | Checks | Needs | Works on srm/v2? |
|---|---|---|---|
| `nthlayer validate <manifest>` | The manifest matches the OpenSRM v2 JSON schema and loads through nthlayer-common's parser; contracts; with `--registry-dir`, dependency expectations against other services' contracts | Nothing | Yes |
| [`nthlayer lint <alerts.yaml>`](linting.md), or `nthlayer apply --lint` | Generated alert rules, with pint | pint on `PATH` | Yes (checks generated output) |
| [`nthlayer validate-metadata <alerts.yaml>`](../commands/validate-metadata.md) | Alert labels, annotations and runbook URLs | Nothing (`--check-urls` makes HTTP requests) | Yes (checks generated output) |
| [`nthlayer validate-slo <manifest>`](../commands/validate-slo.md) | That the metrics in each SLO's query exist in Prometheus | A Prometheus URL | Yes, except judgment SLOs |
| [`nthlayer validate-spec <manifest>`](../commands/validate-spec.md) | OPA/Rego policies | conftest for custom policies | **No**: legacy format only |

`nthlayer validate` is described in [shift left](../concepts/shift-left.md#nthlayer-validate-the-manifest), with real error output. It checks the schema bundled with the release, so you no longer need a separate schema check.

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

Install pint on the runner: without it `apply --lint` and `nthlayer lint` exit `1`.

Then, before the deploy step and against a running core, run `nthlayer-workers gate --service <name> --core-url ...`. See [deployment gates](../concepts/deployment-gates.md) and [CI/CD](../integrations/cicd.md).

## Exit codes

| Command | 0 | 1 | 2 |
|---|---|---|---|
| `validate` | Valid | Does not match the schema, or does not load | |
| `lint` | pint found no errors | pint found errors, pint or the `--config` file is missing, or the directory has no YAML | |
| `validate-metadata` | Clean | Warnings only | Errors, or the file is missing |
| `validate-slo` | Every metric found | A metric missing | Not checked: no Prometheus, nothing to check, or the manifest does not load |
| `validate-spec` | Clean | Warnings only | Errors, or no legacy file to check |

Each command page has the detail.

## Known limits

- `validate` accepts a misspelled optional key almost everywhere, because the schema allows keys it does not know (opensrm-vquh), and an OpenSLO target written as a percentage (opensrm-3fk1). See [shift left](../concepts/shift-left.md#nthlayer-validate-the-manifest).
- `validate-metadata --strict` fails on generate's own `SLONotEvaluable` alerts, which carry no `runbook_url`.
- `validate-spec` reads only the legacy flat format, and exits `2` when given only srm/v2 manifests.
- `validate-slo` does not check judgment SLOs. See [its page](../commands/validate-slo.md#limits).

An srm/v1 manifest must be upgraded before any of this: `nthlayer migrate-manifest` converts it to srm/v2.

## Sources

- nthlayer-generate 7.2.3, run 2026-12-28: `--help` for `validate`, `lint`, `validate-metadata`, `validate-slo`, `validate-spec`, `apply`; each run on `docs-site/examples/checkout-api.yaml` and `refund-approver.yaml` or their generated `alerts.yaml`
- nthlayer-generate: `src/nthlayer_generate/demo.py:466` (`apply` takes one positional), `:623-647` (`validate`, `lint` parsers)
- nthlayer-generate: `src/nthlayer_generate/cli/lint.py:28-53`, `:83` (lint exit codes); `src/nthlayer_generate/cli/apply.py:244-264` (`--lint` without pint returns 1)
- nthlayer-generate: `src/nthlayer_generate/cli/validate_metadata.py:50`, `:60`, `:107-115`; `src/nthlayer_generate/cli/validate_slo.py:440`, `:492-502`; `src/nthlayer_generate/cli/validate_spec.py:56-77`, `:96-104`; `src/nthlayer_generate/specs/validator.py:184-206` (schema check)
- opensrm: `spec/v2/AUTHORING.md` §8
- opensrm beads: opensrm-vquh, opensrm-3fk1

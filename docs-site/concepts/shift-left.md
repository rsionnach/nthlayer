# Reliability shift left

Shift left means catching a reliability problem before deploy instead of during an incident. With NthLayer the build-time part is nthlayer-generate's CLI, `nthlayer`. It needs no running services: it checks the manifest and the rules it compiles. The runtime check before a deploy is the [deployment gate](deployment-gates.md), which needs core.

Commands below are from nthlayer-generate 5.0.14.

## `nthlayer validate`: the manifest

```bash
nthlayer validate refund-approver.yaml
```

Loads the manifest through nthlayer-common's parser, the same one generate, core and workers use, and exits `1` if it does not load. That catches, for example, a judgment SLO on a service that is not an `ai-gate`, a missing target field, an unknown tier, or a percentage where the spec wants a ratio:

```
✗ Invalid service definition

Errors:
  • Judgment SLO spec.judgment_slo[0] 'refund-approver-reversal_rate':
'maximum_reversal_rate' must be a ratio in [0, 1] (opensrm v2 types it as
Ratio), got 5.0. A percentage here is complemented into a negative target that
no validator flags.
```

It also checks contracts, and with `--registry-dir` checks this service's dependency expectations against the contracts other services declare. The file name must be `<service>.yaml` or end in `.reliability.yaml`.

**Limit:** it does not check the manifest against the OpenSRM JSON schema. A misspelled top-level key (`instrumentaton:`) passes. Run the schema check from [AUTHORING.md §8](https://github.com/rsionnach/opensrm/blob/main/spec/v2/AUTHORING.md#8-validating-your-manifest) as well.

## `nthlayer lint`: the generated alerts

```bash
nthlayer lint generated/refund-approver/alerts.yaml
```

Runs [pint](https://github.com/cloudflare/pint) over generated alert rules. pint must be installed; without it the command exits `1` with install instructions. `nthlayer apply --lint` runs the same check as part of generation, but if pint is missing it prints `pint not installed - skipping alert validation` and still exits `0`, so install pint on the CI runner or the check never runs.

## `nthlayer validate-metadata`: labels and annotations

```bash
nthlayer validate-metadata --strict generated/refund-approver/alerts.yaml
```

Checks alert rules' labels, annotations and URLs. The default mode passed every rule generate wrote for refund-approver; `--strict` also requires `runbook_url`, `team` and `service`, and failed them (exit `2`) because the generated `SLONotEvaluable` alerts carry no `runbook_url`. `--check-urls` makes HTTP requests to the runbook URLs.

## `nthlayer validate-spec`: OPA policies

Evaluates a manifest against Rego policies (`--policy-dir`, default `policies/`).

**Limit:** the policies it ships read only the legacy flat format. Given the srm/v2 `refund-approver.yaml` it fails with `service section is required` and `resources section is required`, and given a directory of srm/v2 manifests it reports `No service spec files found` and exits `0`, checking nothing. Do not rely on it for srm/v2 manifests yet.

## In CI

A minimal build-time job, before the deploy gate:

```bash
nthlayer validate services/refund-approver.yaml
nthlayer apply services/refund-approver.yaml --output-dir generated/refund-approver --lint
nthlayer validate-metadata generated/refund-approver/alerts.yaml
```

Then, against a running core, `nthlayer-workers gate --service refund-approver --core-url ...` before the deploy step. See [CI/CD](../integrations/cicd.md) and [Linting](../validate/linting.md).

An srm/v1 manifest must be upgraded first: `nthlayer migrate-manifest` converts it to srm/v2.

## Sources

- nthlayer-generate 5.0.14: `nthlayer --help`, and `--help` for `validate`, `lint`, `validate-metadata`, `validate-spec`, `apply`; each command run on `docs-site/examples/refund-approver.yaml` (or its generated `alerts.yaml`), and `validate` on copies with a ratio of 5, `type: api`, `tier: platinum`, a misspelled target field and a misspelled top-level key
- nthlayer-generate: `src/nthlayer_generate/cli/validate.py:30-110`, `src/nthlayer_generate/specs/validator.py:195-298` (loads through nthlayer-common, contract checks, file name rule)
- opensrm: `spec/v2/AUTHORING.md:1434-1470` (§8, schema validation)
- Audit: `docs/superpowers/specs/2026-12-20-docs-site-audit.md` ("Product gaps": `validate-spec` passes a v2 directory vacuously)

# Reliability shift left

Shift left means catching a reliability problem before deploy instead of during an incident. With NthLayer the build-time part is nthlayer-generate's CLI, `nthlayer`. It needs no running services: it checks the manifest and the rules it compiles. The runtime check before a deploy is the [deployment gate](deployment-gates.md), which needs core.

Commands below are from nthlayer-generate 7.2.3.

## `nthlayer validate`: the manifest

```bash
nthlayer validate refund-approver.yaml
```

Checks the manifest against the OpenSRM v2 JSON schema, then loads it through nthlayer-common's parser, the same one generate, core and workers use. It exits `1` if either fails. That catches, for example, a judgment SLO on a service that is not an `ai-gate`, a missing target field, an unknown tier, or a percentage in a judgment SLO, where the spec wants a ratio:

```
✗ Invalid service definition

Errors:
  • Schema: spec/judgment_slo/0: matches no allowed form: '$ref' is a required
property; Additional properties are not allowed ('breach_actions',
'judgment_type', 'measurement', 'service', 'target' were unexpected);
target/maximum_reversal_rate: 5 is greater than the maximum of 1
```

It also checks contracts, and with `--registry-dir` checks this service's dependency expectations against the contracts other services declare. The file name must be `<service>.yaml` or end in `.reliability.yaml`.

The last part of a schema error is usually the cause: the entry could have been a `$ref` or an SLO, and the message gives what is wrong with each.

**Limits:**

- A misspelled optional key passes almost everywhere (`instrumentaton:` under `spec`, `breach_action:` for `breach_actions:` in a judgment SLO), because the schema allows keys it does not know as extensions (opensrm-vquh). A `judgment_threshold` entry is the exception: an unknown key there is refused. Check that `nthlayer plan` lists what you expect.
- An OpenSLO target is not range-checked. `target: 99.95` instead of `0.9995` passes, and the generated rules are wrong (opensrm-3fk1). Targets are ratios.

## `nthlayer lint`: the generated alerts

```bash
nthlayer lint generated/refund-approver/alerts.yaml
```

Runs [pint](https://github.com/cloudflare/pint) over generated alert rules. pint must be installed; without it the command exits `1` with install instructions. `nthlayer apply --lint` runs the same check as part of generation, and also exits `1` if pint is missing.

## `nthlayer validate-metadata`: labels and annotations

```bash
nthlayer validate-metadata --strict generated/refund-approver/alerts.yaml
```

Checks alert rules' labels, annotations and URLs. The default mode passed every rule generate wrote for refund-approver; `--strict` also requires `runbook_url`, `team` and `service`, and failed them (exit `2`) because the generated `SLONotEvaluable` alerts carry no `runbook_url`. `--check-urls` makes HTTP requests to the runbook URLs.

## `nthlayer validate-spec`: OPA policies

Evaluates a manifest against Rego policies (`--policy-dir`, default the ones it ships).

**Limit:** it reads only the legacy flat format. Given an srm/v2 manifest, or a directory of them, it says there is no legacy spec to check and exits `2`. Use `nthlayer validate` for srm/v2.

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

- nthlayer-generate 7.2.3, run 2026-12-28: `nthlayer --help`, and `--help` for `validate`, `lint`, `validate-metadata`, `validate-spec`, `apply`; each command run on `docs-site/examples/refund-approver.yaml` (or its generated `alerts.yaml`), and `validate` on copies with a ratio of 5, `type: api`, `tier: platinum`, a misspelled target field, a misspelled key under `spec` and in a judgment SLO, and an OpenSLO target of 5
- nthlayer-generate: `src/nthlayer_generate/cli/validate.py:28-111`, `src/nthlayer_generate/specs/validator.py:184-206` (schema), `:291-404` (loads through nthlayer-common, contract checks, file name rule)
- opensrm beads: opensrm-vquh, opensrm-3fk1

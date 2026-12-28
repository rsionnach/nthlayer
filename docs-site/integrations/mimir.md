# Mimir and Cortex

`nthlayer apply --push-ruler` pushes the generated recording rules and alerts to a Grafana Mimir or Cortex ruler. Commands below are from nthlayer-generate 7.2.3 (`nthlayer` is its CLI), run against Mimir 2.14.0 and Cortex 1.18.1.

## Pushing with `--push-ruler`

For [`checkout-api`](../examples/checkout-api.yaml), against Mimir:

```bash
export MIMIR_RULER_URL=http://localhost:19009
export MIMIR_TENANT_ID=team-checkout
nthlayer apply checkout-api.yaml --output-dir generated/checkout-api --push-ruler
```

```
Applied 21 resources in 0.0s → generated/checkout-api/

Pushing rules to Mimir Ruler...
  URL: http://localhost:19009/prometheus/config/v1/rules
  Tenant: team-checkout
  ✓ recording-rules.yaml: pushed 2 rule group(s) to namespace 'checkout-api'
  ✓ alerts.yaml: pushed 1 rule group(s) to namespace 'checkout-api'
```

**Cortex serves its ruler API at another path.** Set it, or Cortex answers `404` and `apply` exits `1`:

```bash
export MIMIR_RULES_API_PATH=/api/v1/rules
```

The namespace is the manifest's service name (`metadata.name`). Each rule group is sent in its own request, because that is what the ruler API takes.

## Settings

| Variable | Use |
|---|---|
| `MIMIR_RULER_URL` | Ruler base URL. Required. |
| `MIMIR_RULES_API_PATH` | Path of the ruler's rules API. Default `/prometheus/config/v1/rules` (Mimir); `/api/v1/rules` for Cortex. |
| `MIMIR_TENANT_ID` | Sent as the `X-Scope-OrgID` header. |
| `MIMIR_API_KEY` | Sent as `Authorization: Bearer <key>`. |
| `MIMIR_USERNAME`, `MIMIR_PASSWORD` | Basic auth, used when both are set. |

## When a push fails

`apply` exits `1` when `MIMIR_RULER_URL` is not set, when a rule file was not generated, or when the ruler refuses a group. The files are written either way.

Recording rules go first, and a failure stops the push, so alerts are never sent without the series they read. Groups the ruler had already accepted stay there. Fix the cause and run it again: a group with the same name is replaced.

## Limits

- Sloth's burn-rate rules are not pushed. Run Sloth on `sloth/<service>.yaml` (see [Prometheus](prometheus.md)) and load its output yourself, as below.
- A push does not delete. A group that a later manifest no longer produces stays on the ruler until you remove it.

## Loading rules yourself

The ruler API takes one rule group per request, not a whole `groups:` file. One group, extracted to `checkout-api-slo.yaml` (it starts `name: checkout-api-slo` and `rules:`), was accepted by both:

```bash
# Mimir
curl -X POST -H 'X-Scope-OrgID: team-checkout' -H 'Content-Type: application/yaml' \
  --data-binary @checkout-api-slo.yaml \
  http://mimir:9009/prometheus/config/v1/rules/checkout-api
# Cortex
curl -X POST -H 'X-Scope-OrgID: team-checkout' -H 'Content-Type: application/yaml' \
  --data-binary @checkout-api-slo.yaml \
  http://cortex:9009/api/v1/rules/checkout-api
```

Both answered `202` with `"status":"success"`.

## Sources

- nthlayer-generate 7.2.3, run 2026-12-28: `nthlayer apply --push-ruler` on `docs-site/examples/checkout-api.yaml` and `refund-approver.yaml` against `grafana/mimir:2.14.0`, the rules read back from its API; on `checkout-api.yaml` against `cortexproject/cortex:v1.18.1` with and without `MIMIR_RULES_API_PATH`; and without `MIMIR_RULER_URL`
- The `curl` posts of a single group: run against both when this page was first written, with nthlayer-generate 5.0.14's `alerts.yaml`
- nthlayer-generate 7.2.3: `src/nthlayer_generate/cli/apply.py:227-241` (push only after a successful apply, exit code), `:351-430` (`_push_to_mimir_ruler`: file order, env vars, stops at the first failure)
- nthlayer-common 6.6.0: `src/nthlayer_common/clients/mimir.py:25-31` (default path), `:170` (basic auth only with both username and password), `:180-190` (headers), `:192-235` (`push_rules`: one POST per group)

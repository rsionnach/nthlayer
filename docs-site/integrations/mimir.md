# Mimir and Cortex

`nthlayer apply --push-ruler` is meant to push generated alert rules to a Grafana Mimir or Cortex ruler. **In nthlayer-generate 5.0.14 it does not work against either** (opensrm-z3lx). Load the rule files yourself, as below, until it is fixed.

## What goes wrong

Tried against Mimir 2.14.0 and Cortex 1.18.1, with `MIMIR_RULER_URL` pointed at each:

- **Mimir:** generate POSTs to `/api/v1/rules/<namespace>`, which Mimir does not serve, and gets `404 Not Found`. Mimir's ruler API is under `/prometheus/config/v1/rules/<namespace>`.
- **Both:** generate sends the whole `alerts.yaml` (a `groups:` file) in one request. The ruler API takes one rule group per request. Sent to Mimir's real path, or to Cortex's `/api/v1/rules/<namespace>`, the file is refused: `invalid rules configuration: rule group name must not be empty` (Mimir), `invalid rules config: rule group name must not be empty` (Cortex).

The Cortex run, for [`checkout-api`](../examples/checkout-api.yaml):

```
$ MIMIR_RULER_URL=http://localhost:19010 MIMIR_TENANT_ID=team-checkout \
    nthlayer apply checkout-api.yaml --output-dir generated/checkout-api --push-ruler
...
Applied 21 resources in 0.0s → generated/checkout-api/

Pushing alerts to Mimir Ruler...
  URL: http://localhost:19010
  Tenant: team-checkout
  ✗ Mimir error: Mimir push failed for http://localhost:19010: Client error '400
Bad Request' for url 'http://localhost:19010/api/v1/rules/checkout-api'
...
```

The exit code is `1`, so a pipeline does notice. Two more things to know before relying on the flag once it is fixed:

- It pushes only `alerts.yaml`. The recording rules, which the alerts and the rest of NthLayer read (see [Prometheus](prometheus.md)), and the Sloth burn-rate rules are not pushed.
- If `MIMIR_RULER_URL` is not set, it prints `⚠ MIMIR_RULER_URL not set - skipping Mimir push` and exits `0`.

## Loading the rules yourself

Each group in a generated rule file can be posted on its own. One group from checkout-api's `alerts.yaml`, extracted to `checkout-api-slo.yaml` (it starts `name: checkout-api-slo` and `rules:`), was accepted by both:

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

Both answered `202` with `"status":"success"`. Do the same for each group in `recording-rules.yaml` and in Sloth's output.

## The flag's settings

For reference, `--push-ruler` reads these environment variables:

| Variable | Use |
|---|---|
| `MIMIR_RULER_URL` | Ruler base URL. Required, or the push is skipped. |
| `MIMIR_TENANT_ID` | Sent as the `X-Scope-OrgID` header. |
| `MIMIR_API_KEY` | Sent as `Authorization: Bearer <key>`. |
| `MIMIR_USERNAME`, `MIMIR_PASSWORD` | Basic auth, used when both are set. |

The namespace is the manifest's service name (`metadata.name`).

## Sources

- nthlayer-generate 5.0.14: `nthlayer apply --help`; `nthlayer apply docs-site/examples/checkout-api.yaml --push-ruler` against `grafana/mimir:2.14.0` and `cortexproject/cortex:v1.18.1` (single-binary, multi-tenant, filesystem ruler storage), and without `MIMIR_RULER_URL`; the `curl` posts above, of the whole `alerts.yaml` and of its single group, against both
- nthlayer-generate: `src/nthlayer_generate/cli/apply.py:186-192` (push only after a successful apply, exit code), `:243-302` (`_push_to_mimir_ruler`: reads only `alerts.yaml`, env vars, skip message)
- nthlayer-common: `src/nthlayer_common/clients/mimir.py:73-83` (headers: `X-Scope-OrgID`, Bearer), `:85-105` (`push_rules`: one POST of the whole file to `/api/v1/rules/{namespace}`), `:67` (basic auth only with both username and password)

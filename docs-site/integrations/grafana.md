# Grafana

nthlayer-generate writes one Grafana dashboard per service. You can load it yourself, or let `nthlayer apply --push-grafana` push it through Grafana's API. Commands below are from nthlayer-generate 7.2.3 (`nthlayer` is its CLI).

## Generating the dashboard

`nthlayer apply` writes it as `dashboard.json` with everything else; [`generate-dashboard`](../commands/generate-dashboard.md) writes only the dashboard:

```bash
nthlayer generate-dashboard checkout-api.yaml --output dashboards/checkout-api.json
```

Both write the same dashboard. The file is the body Grafana's `POST /api/dashboards/db` takes:

```json
{
  "dashboard": { "uid": "checkout-api-overview", "title": "checkout-api - Service Dashboard", ... },
  "message": "Auto-generated dashboard for checkout-api",
  "overwrite": true
}
```

The UID is `<service>-overview`. The panels for [`checkout-api`](../examples/checkout-api.yaml):

| Row | Panels |
|---|---|
| SLO Metrics | one per SLO: `checkout-availability`, `checkout-latency-p99` |
| Service Health | `Request Rate`, `Error Rate`, `Request Latency (p95)` |

[`refund-approver`](../examples/refund-approver.yaml) gets the same layout with four SLO panels, its two judgment SLOs included. Panels name no data source, so Grafana uses its default one, and queries name the service directly (`service="checkout-api"`); the dashboard has no template variables.

## What the panels plot

Each SLO panel shows how the service did, not the budget it has left:

- An SLO that declares its own good and total queries, like `checkout-latency-p99`, is charted as good over total, over 5 minutes.
- Any other classical SLO, like `checkout-availability`, is charted from its recording rule, times 100: `slo:availability:ratio{service="checkout-api",slo="checkout-availability"} * 100`. It has no data until generate's recording rules are loaded into Prometheus.
- A judgment SLO is charted as the share of decisions that were good, also from its recording rule: `(1 - ai_gate:reversal_rate:ratio{...}) * 100`.

An SLO with neither a query nor a recording rule gets no panel.

Known gaps:

- The panels set no axis unit, and the scales differ: an SLO with its own queries is plotted from 0 to 1 (`0.99`), the others from 0 to 100 (`99.95`). Compare each with its target accordingly (opensrm-v5t1).
- No error budget panel. Query `slo:error_budget_remaining:ratio` (see [Prometheus](prometheus.md)) in Grafana's Explore, or add a panel on it.
- No dependency panels: an srm/v2 dependency carries no type or technology, so the database and cache panels older pages described cannot be produced (opensrm-fyo4).

## Pushing with `--push-grafana`

```bash
export NTHLAYER_GRAFANA_URL=https://grafana.example.com
export NTHLAYER_GRAFANA_API_KEY=<service account token>
nthlayer apply checkout-api.yaml --output-dir generated/checkout-api --push-grafana
```

| Variable | Use |
|---|---|
| `NTHLAYER_GRAFANA_URL` | Grafana base URL. Required. |
| `NTHLAYER_GRAFANA_API_KEY` | Sent as `Authorization: Bearer <token>`. Required. A service account token with the Editor role works. |
| `NTHLAYER_GRAFANA_ORG_ID` | Sent as `X-Grafana-Org-Id`. Default `1`. |

Only these environment variables are read. Profiles saved by `nthlayer setup` or `nthlayer config` are not used by this flag.

Against Grafana 11.0.0:

```
📤 Pushing dashboard to Grafana...
✅ Dashboard pushed to Grafana: http://localhost:13000/d/checkout-api-overview

  ✓ SLOs         2 created
  ...
Applied 21 resources in 0.1s → generated/checkout-api/
```

The push posts to `/api/dashboards/db` with `overwrite: true` and no folder, so the dashboard lands in the General folder, and a second push replaces it under the same UID (its version went from 1 to 2).

**A push that did not happen fails `apply`.** It exits `1`, and `dashboard.json` is still written. For example:

- Either required variable unset: `--push-grafana: NTHLAYER_GRAFANA_URL and NTHLAYER_GRAFANA_API_KEY must both be set; nothing was pushed`.
- Grafana refuses the push, for example a bad token:

  ```
  Applied 21 resources with errors in 0.1s

  Errors:
    • --push-grafana: the push to http://localhost:13000 failed: Client error '401 Unauthorized' ... (out/dashboard.json was written; you can import it by hand)
  ```

- The manifest produced no dashboard, or `NTHLAYER_GRAFANA_ORG_ID` is not a whole number.

## Worked example: the demo

`demo/demo.sh start` in the [nthlayer repository](https://github.com/rsionnach/nthlayer) loads generated dashboards without `--push-grafana` (see [Run locally](../getting-started/run-locally.md)):

1. For each spec in `demo/specs/`, it runs `nthlayer-generate generate-dashboard <spec> --output demo-output/dashboards/<name>.json`.
2. `test/docker-compose.yml` runs `grafana/grafana:11.0.0` with admin password `NTHLAYER_GRAFANA_ADMIN_PASSWORD` (default `admin`) and a provisioned Prometheus data source set as the default (`test/grafana/datasources.yml`).
3. It POSTs each file unchanged:

   ```bash
   curl -sS -u "admin:$GRAFANA_ADMIN_PASSWORD" \
     -H 'Content-Type: application/json' \
     --data-binary "@$f" "$GRAFANA_URL/api/dashboards/db"
   ```

   and stops the start unless Grafana answers `"status": "success"`.

The same POST of checkout-api's file to Grafana 11.0.0 returned:

```json
{"folderUid":"","id":1,"slug":"checkout-api-service-dashboard","status":"success","uid":"checkout-api-overview","url":"/d/checkout-api-overview/checkout-api-service-dashboard","version":3}
```

## Sources

- nthlayer-generate 7.2.3, run 2026-12-28: `nthlayer generate-dashboard --help` and `nthlayer apply --help`; `generate-dashboard` and `apply` on `docs-site/examples/checkout-api.yaml` and `refund-approver.yaml`; `apply --push-grafana` against `grafana/grafana:11.0.0` with a service-account token, a wrong token and no variables; the demo's `curl` POST of the generated file
- nthlayer-generate: `src/nthlayer_generate/orchestrator.py:206-222` (push after generation), `src/nthlayer_generate/orchestration/handlers.py:371-440` (`_push_dashboard_to_grafana`: env vars, failure messages, no folder)
- nthlayer-generate: `src/nthlayer_generate/dashboards/builder_sdk.py:260-303` (SLO panels: own query, else recorded series, else none), `:724-744` (`_slo_own_query`)
- nthlayer-common: `src/nthlayer_common/providers/grafana.py:74-76` (Bearer, `X-Grafana-Org-Id`), `:172-184` (POST `/api/dashboards/db`, `overwrite: True`)
- nthlayer (front door): `demo/demo.sh:249-299` (`generate_dashboards`, `load_generated_dashboards`), `:643-648` (start loads them); `test/docker-compose.yml:44-62`; `test/grafana/datasources.yml`
- Beads: opensrm-v5t1 (units and scale), opensrm-fyo4 (v2 dependency type)

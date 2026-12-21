# Grafana

nthlayer-generate writes one Grafana dashboard per service. You can load it yourself, or let `nthlayer apply --push-grafana` push it through Grafana's API. Commands below are from nthlayer-generate 5.0.14 (`nthlayer` is its CLI).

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

## Limits of the panels

Read the SLO panels' queries before trusting them. In 5.0.14:

- An SLO that declares its own good and total queries, like `checkout-latency-p99`, is charted as good over total, over 5 minutes.
- Every other SLO panel is charted as the service's request rate, `sum(rate(http_requests_total{service="..."}[5m]))`, under the SLO's name (opensrm-z3lx). That covers `checkout-availability` and refund-approver's availability, latency and both judgment SLOs. None of them shows the SLO's ratio or its error budget.
- `--full` is a no-op: it changes a log line, not the panels (opensrm-m10o).
- No dependency panels: an srm/v2 dependency carries no type or technology, so the database and cache panels older pages described cannot be produced (opensrm-fyo4).

For the SLO numbers themselves, query the recording rules (`slo:error_budget_remaining:ratio` and the ratios, see [Prometheus](prometheus.md)) in Grafana's Explore, or add panels on them.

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

**A failed push does not fail `apply`.** Both cases below exit `0`:

- Either required variable unset: `⚠️  Grafana not configured. Skipping push to Grafana.`
- Grafana refuses the push, for example a bad token:

  ```
  📤 Pushing dashboard to Grafana...
  ⚠️  Failed to push dashboard to Grafana: Client error '401 Unauthorized' for url 'http://localhost:13000/api/dashboards/db'
  ...
     Dashboard file saved locally, you can import manually.
  ```

In CI, check the output for the `✅` line or verify the dashboard afterwards (`GET /api/dashboards/uid/<service>-overview`).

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

- nthlayer-generate 5.0.14: `nthlayer generate-dashboard --help` and `nthlayer apply --help`; `generate-dashboard` (with and without `--full`) and `apply` on `docs-site/examples/checkout-api.yaml` and `refund-approver.yaml`; `apply --push-grafana` against `grafana/grafana:11.0.0` with a service-account token, a wrong token and no variables; the demo's `curl` POST of the generated file
- nthlayer-generate: `src/nthlayer_generate/orchestration/handlers.py:128-129` (push from the dashboard handler), `:352-399` (`_push_dashboard_to_grafana`: env vars, skip and failure messages, no folder)
- nthlayer-generate: `src/nthlayer_generate/dashboards/builder_sdk.py:260-296` (SLO panels: own query, else `convert_slo_to_query`), `:717-740` (`_slo_own_query`); `src/nthlayer_generate/dashboards/sdk_adapter.py:378-430` (`convert_slo_to_query`, request-rate default)
- nthlayer-common: `src/nthlayer_common/providers/grafana.py:74-76` (Bearer, `X-Grafana-Org-Id`), `:172-184` (POST `/api/dashboards/db`, `overwrite: True`)
- nthlayer (front door): `demo/demo.sh:249-299` (`generate_dashboards`, `load_generated_dashboards`), `:643-648` (start loads them); `test/docker-compose.yml:44-62`; `test/grafana/datasources.yml`
- Beads: opensrm-m10o (`--full` no-op), opensrm-fyo4 (v2 dependency type)

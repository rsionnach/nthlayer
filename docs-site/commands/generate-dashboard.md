# nthlayer generate-dashboard

`nthlayer generate-dashboard` (from nthlayer-generate) builds a Grafana dashboard from a manifest: a row of SLO panels, one per SLO (classical and judgment), and a row of service health panels. `apply` writes the same dashboard as `dashboard.json`.

## Usage

```
usage: nthlayer generate-dashboard [-h] [--ref-root DIR] [--output OUTPUT]
                                   [--env ENVIRONMENT] [--auto-env]
                                   [--dry-run]
                                   [--prometheus-url PROMETHEUS_URL]
                                   service_file

positional arguments:
  service_file          Path to service YAML file

options:
  -h, --help            show this help message and exit
  --ref-root DIR        Load root: a v2 manifest inside DIR may $ref any file
                        inside DIR (default: the manifest's directory)
  --output, -o OUTPUT   Output file path (default:
                        generated/dashboards/{service}.json)
  --env, --environment ENVIRONMENT
                        Environment name (dev, staging, prod)
  --auto-env            Auto-detect environment from context (CI/CD env vars)
  --dry-run             Print dashboard JSON without writing file
  --prometheus-url, -p PROMETHEUS_URL
                        Prometheus URL for metric discovery (or set
                        NTHLAYER_PROMETHEUS_URL)
```

- `--full`, no longer listed, still parses: it prints a warning that it has no effect and will be removed.
- `--prometheus-url` (or `NTHLAYER_PROMETHEUS_URL`) lets the builder ask Prometheus which metrics exist for the service. If Prometheus cannot be queried, the command exits 1 and writes nothing.
- `--env` and `--auto-env` are recorded on the manifest; for a v2 manifest they select no overlay.
- `--dry-run` prints `Dashboard JSON (dry run):` and the JSON, among the progress lines, so it is for reading rather than piping.

## Example

```bash
nthlayer generate-dashboard checkout-api.yaml -o dash/checkout-api.json
```

```
Parsing service specification...
   Service: checkout-api
   Team: sre-checkout
   Tier: critical
   Type: api

   SLOs: 2
   Dependencies: 2

Building dashboard...
   Title: checkout-api - Service Dashboard
   UID: checkout-api-overview
   Panels: 5

Writing dashboard to dash/checkout-api.json...

Dashboard generated successfully!
```

`Panels` counts the charts, not the two row headings. The file holds:

| Type | Title |
|---|---|
| row | SLO Metrics |
| timeseries | checkout-availability |
| timeseries | checkout-latency-p99 |
| row | Service Health |
| timeseries | Request Rate |
| timeseries | Error Rate |
| timeseries | Request Latency (p95) |

For [`refund-approver.yaml`](https://github.com/rsionnach/nthlayer/blob/main/docs-site/examples/refund-approver.yaml) the SLO row also has `refund-approver-reversal_rate` and `refund-approver-high_confidence_failure`, its two [judgment SLOs](../concepts/judgment-slos.md): 7 charts. What each chart plots is on [Grafana](../integrations/grafana.md#what-the-panels-plot).

The dashboard is tagged with the team, tier and type (`["sre-checkout", "critical", "api"]`) and opens on the last 6 hours.

## Importing it

The file is already the body Grafana's dashboard API takes (`{"dashboard": {...}, "message": ..., "overwrite": true}`), so it can be posted as written:

```bash
curl -X POST \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer $GRAFANA_TOKEN" \
  -d @dash/checkout-api.json \
  http://grafana:3000/api/dashboards/db
```

Or let [apply](apply.md) push it: `nthlayer apply checkout-api.yaml --push-grafana` with `NTHLAYER_GRAFANA_URL` and `NTHLAYER_GRAFANA_API_KEY` set.

## Limits

- **No technology panels for a v2 manifest.** Database, cache and queue panels come from a dependency's technology type. v2's `spec.dependencies` has no such field, so a v2 dependency loads as a plain service dependency and adds no panels (opensrm-fyo4).

## Exit codes

| Code | When |
|---|---|
| 0 | Written, or printed with `--dry-run`. |
| 1 | The file is missing, the manifest did not load or could not be built into a dashboard, or the Prometheus given for discovery could not be queried. |

## See also

- [apply](apply.md): every artifact at once, and `--push-grafana`.
- [generate-recording-rules](generate-recording-rules.md)
- [Grafana](../integrations/grafana.md)

## Sources

- nthlayer-generate: `src/nthlayer_generate/demo.py:714-745` (flags), `:1214-1231` (`NTHLAYER_PROMETHEUS_URL` fallback)
- nthlayer-generate: `src/nthlayer_generate/cli/dashboard.py:60-66` (`--full` warning), `:83-153` (progress lines, dry-run output, default path `generated/dashboards/<service>.json`), `:155-171` (exit 1)
- nthlayer-generate: `src/nthlayer_generate/dashboards/builder_sdk.py:103-150` (SLO, health and technology panels; a discovery error propagates)
- nthlayer-generate: `src/nthlayer_generate/dashboards/sdk_adapter.py:32-61` (title, uid `<service>-overview`, tags, 6 hour range)
- nthlayer-generate: `src/nthlayer_generate/dashboards/manifest_builder.py:31-45` (v2 dependencies have no technology key), `:225-265` (technology dependencies only)
- nthlayer-generate: `src/nthlayer_generate/orchestration/handlers.py:143-151` (`apply` writes `dashboard.json`), `src/nthlayer_generate/orchestrator.py:206-222` (`--push-grafana`)
- Command output: `nthlayer generate-dashboard` with and without `--full` on `docs-site/examples/checkout-api.yaml`, with an unreachable `--prometheus-url`, and `apply` on `refund-approver.yaml`, nthlayer-generate 7.2.3, run 2026-12-28; panel lists read from the written JSON
- opensrm beads: opensrm-fyo4

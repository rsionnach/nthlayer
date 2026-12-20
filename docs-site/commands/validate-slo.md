# nthlayer validate-slo

`nthlayer validate-slo` (from nthlayer-generate) reads a manifest, takes the PromQL of each SLO, extracts the metric names, and asks Prometheus whether each metric returns any series. It catches an SLO built on a metric your service does not export, before the alerts built on it sit silent.

Read the [limits](#limits) first: without a reachable Prometheus it reports every metric as found.

## Usage

```
usage: nthlayer validate-slo [-h] [--env ENVIRONMENT] [--format {table,json}]
                             [--prometheus-url PROMETHEUS_URL] [--demo]
                             service_file

positional arguments:
  service_file          Path to service YAML file

options:
  -h, --help            show this help message and exit
  --env, --environment ENVIRONMENT
                        Environment name (dev, staging, prod)
  --format, -f {table,json}
                        Output format (default: table)
  --prometheus-url PROMETHEUS_URL
                        Prometheus server URL (or set PROMETHEUS_URL env var)
  --demo                Show demo output with sample data
```

The query it checks is the SLO's indicator query or, for an OpenSLO `ratioMetric`, good (or total minus bad) over total. For each metric it sends `GET <url>/api/v1/query?query=<metric>` with no authentication. `--env` has no effect on an srm/v2 manifest. `--demo` ignores the file and prints sample results for a made-up `payment-api`.

## Example

`examples/checkout-api.yaml` declares one SLO inline without an indicator, and references `slos/checkout-latency-p99.yaml`, which has a `ratioMetric`:

```bash
nthlayer validate-slo examples/checkout-api.yaml --prometheus-url http://127.0.0.1:9 --format json
```

```json
{
  "service": "checkout-api",
  "results": [
    {
      "slo_name": "checkout-api-checkout-availability",
      "query": "",
      "metrics": [],
      "found_metrics": [],
      "missing_metrics": [],
      "all_found": true,
      "error": "No metrics found in query"
    },
    {
      "slo_name": "checkout-api-checkout-latency-p99",
      "query": "(sum(rate(http_request_duration_seconds_bucket{service=\"checkout-api\",le=\"0.3\"}[5m]))) / (sum(rate(http_request_duration_seconds_count{service=\"checkout-api\"}[5m])))",
      "metrics": [
        "http_request_duration_seconds_count",
        "http_request_duration_seconds_bucket"
      ],
      "found_metrics": [
        "http_request_duration_seconds_count",
        "http_request_duration_seconds_bucket"
      ],
      "missing_metrics": [],
      "all_found": true,
      "error": null
    }
  ],
  "all_valid": true
}
```

Nothing listens at that address, which is why both latency metrics show as found: see the limits. In CI, gate on `missing_metrics`, not on `all_valid`:

```bash
nthlayer validate-slo services/checkout-api.yaml --format json \
  | jq -e '[.results[].missing_metrics[]] | length == 0'
```

The table format shows the same results, one row per SLO, ending `2/2 SLOs have valid metrics`.

## Exit codes

| Code | When |
|---|---|
| 0 | Every SLO's metrics were found, or the manifest has no SLOs |
| 1 | At least one metric missing |
| 2 | The manifest does not load (a missing URL is not an error) |

## Limits

- **No Prometheus, no check.** With neither `--prometheus-url` nor `PROMETHEUS_URL`, every extracted metric is reported as found. If Prometheus cannot be reached or answers with an error, the metric is also counted as found. A green result therefore proves nothing unless Prometheus answered (opensrm-zpc2).
- **SLOs without a query count as valid.** An SLO with no indicator query (inline OpenSLO without `ratioMetric`, and every judgment SLO in `examples/refund-approver.yaml`) shows `No metrics found in query` and still counts toward `all_valid`.
- It reads `PROMETHEUS_URL`, not the `NTHLAYER_PROMETHEUS_URL` that `slo collect` and `apply` read, and sends no credentials.

Checking that a running service meets its contracts is a runtime job for workers: see [nthlayer-workers](../runtime/workers.md).

## Sources

- nthlayer-generate 5.0.14: `nthlayer validate-slo --help`; runs on `docs-site/examples/checkout-api.yaml` and `refund-approver.yaml` with no URL and with an unreachable `--prometheus-url`, table and JSON, and `--demo`
- nthlayer-generate: `src/nthlayer_generate/cli/validate_slo.py:148-158` (JSON fields), `:245-278` (query per metric, no auth, any exception counts as found), `:281-300` (query from indicator or ratio), `:307-355` (no query: `all_found=True`; no URL: all found), `:383-438` (demo, load error returns 2, `PROMETHEUS_URL`, exit codes), `:492-519` (flags)
- nthlayer-common: `src/nthlayer_common/manifest/parser/loader.py:139-145` (`environment` applies to the legacy format only)

# nthlayer validate-slo

`nthlayer validate-slo` (from nthlayer-generate) reads a manifest, takes the PromQL behind each SLO, extracts the metric names, and asks Prometheus whether each metric returns any series. It catches an SLO built on a metric your service does not export, before the alerts built on it sit silent.

It needs a Prometheus to ask: without a URL, or when Prometheus cannot be queried, it exits 2 rather than pass.

## Usage

```
usage: nthlayer validate-slo [-h] [--ref-root DIR] [--env ENVIRONMENT]
                             [--format {table,json}]
                             [--prometheus-url PROMETHEUS_URL] [--demo]
                             service_file

positional arguments:
  service_file          Path to service YAML file

options:
  -h, --help            show this help message and exit
  --ref-root DIR        Load root: a v2 manifest inside DIR may $ref any file
                        inside DIR (default: the manifest's directory)
  --env, --environment ENVIRONMENT
                        Environment name (dev, staging, prod)
  --format, -f {table,json}
                        Output format (default: table)
  --prometheus-url PROMETHEUS_URL
                        Prometheus server URL (or set PROMETHEUS_URL env var)
  --demo                Show demo output with sample data
```

The query it checks is the SLO's own: its indicator query or, for an OpenSLO `ratioMetric`, good (or total minus bad) over total. For an SLO that declares none, it checks the series generate's recording rules use for that SLO instead, selected on `service="<name>"`. The JSON's `source` says which: `own` or `canned`. For each metric it sends `GET <url>/api/v1/query?query=<metric>` with no authentication. `--env` has no effect on an srm/v2 manifest. `--demo` ignores the file and prints sample results for a made-up `payment-api`.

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
      "query": "sum(increase(http_requests_total{service=\"checkout-api\"}[30d]))\n...",
      "metrics": [
        "http_requests_total"
      ],
      "found_metrics": [],
      "missing_metrics": [],
      "all_found": false,
      "error": "Could not query Prometheus at http://127.0.0.1:9",
      "source": "canned"
    },
    {
      "slo_name": "checkout-api-checkout-latency-p99",
      "query": "(sum(rate(http_request_duration_seconds_bucket{service=\"checkout-api\",le=\"0.3\"}[5m]))) / (sum(rate(http_request_duration_seconds_count{service=\"checkout-api\"}[5m])))",
      "metrics": [
        "http_request_duration_seconds_bucket",
        "http_request_duration_seconds_count"
      ],
      "found_metrics": [],
      "missing_metrics": [],
      "all_found": false,
      "error": "Could not query Prometheus at http://127.0.0.1:9",
      "source": "own"
    }
  ],
  "all_valid": false
}
```

Nothing listens at that address, so nothing was checked and the exit code is `2`. In CI the exit code is enough. The table format shows the same results, one row per SLO, ending `0/2 SLOs have valid metrics` here.

## Exit codes

| Code | When |
|---|---|
| 0 | Every SLO that has a query was checked, and all its metrics were found |
| 1 | At least one metric missing |
| 2 | Not checked: no URL, Prometheus could not be queried, the manifest does not load or has no SLOs, or none of its SLOs has a query |

## Limits

- **Judgment SLOs are not checked.** Both of `examples/refund-approver.yaml`'s show `No query to check`, and do not affect the exit code.
- A metric of an `own` query is looked up by name alone, so another service exporting the same metric counts as found. A `canned` one must carry this service's `service` label.
- It reads `PROMETHEUS_URL`, not the `NTHLAYER_PROMETHEUS_URL` that `slo collect` and `apply` read, and sends no credentials.

Checking that a running service meets its contracts is a runtime job for workers: see [nthlayer-workers](../runtime/workers.md).

## Sources

- nthlayer-generate 7.2.3, run 2026-12-28: `nthlayer validate-slo --help`; runs on `docs-site/examples/checkout-api.yaml` and `refund-approver.yaml` with no URL and with an unreachable `--prometheus-url`, table and JSON, and `--demo`
- nthlayer-generate: `src/nthlayer_generate/cli/validate_slo.py:160-170` (JSON fields), `:261-296` (query per metric, no auth, any exception is "could not ask"), `:299-318` (query from indicator or ratio), `:325-396` (found, missing, not checked), `:426-503` (demo, load error returns 2, `PROMETHEUS_URL`, canned series, exit codes), `:557-585` (flags)
- nthlayer-common: `src/nthlayer_common/manifest/parser/loader.py:139-145` (`environment` applies to the legacy format only)

# nthlayer recommend-metrics

`nthlayer recommend-metrics` (nthlayer-generate) lists the metrics a service of its type should expose, named by the [OpenTelemetry semantic conventions](https://opentelemetry.io/docs/specs/semconv/). With `--check` it asks Prometheus which of them the service already exports and exits non-zero when some are missing.

The list comes from a template chosen by `spec.service.type`. It does not read `spec.instrumentation.required_metrics`: the metrics a manifest declares there are not compared or reported. For the declared metrics, see [validate-slo](validate-slo.md) and [Shift-left validation](../concepts/shift-left.md).

## Templates

`api`, `worker`, `gateway`, `grpc`, `cache`, `queue-consumer` and `database-client`, plus aliases (`http`, `web`, `rest`, `job`, `consumer`, `queue`, `db`, `proxy` and others). Any other type, including `ai-gate` and `stream`, gets the `api` template (opensrm-8sa6). See [Technology templates](../integrations/technologies.md).

Templates can also add runtime metrics for the service's language, but the v2 parser never sets a language, so `runtime` is always `null` and `runtime_metrics` always empty for a v2 manifest.

## Usage

```console
$ nthlayer recommend-metrics --help
usage: nthlayer recommend-metrics [-h] [--prometheus-url PROMETHEUS_URL]
                                  [--format {table,json,yaml}]
                                  [--level {required,recommended,all}]
                                  [--check] [--show-code] [--env ENVIRONMENT]
                                  [--selector-label SELECTOR_LABEL]
                                  [--ref-root DIR]
                                  service_file

Recommend metrics following OpenTelemetry Semantic Conventions

positional arguments:
  service_file          Path to service YAML file

options:
  -h, --help            show this help message and exit
  --prometheus-url, -p PROMETHEUS_URL
                        Prometheus URL for metric discovery
  --format {table,json,yaml}
                        Output format (default: table)
  --level {required,recommended,all}
                        Which metrics to show (default: all)
  --check               Check against live Prometheus
  --show-code           Show instrumentation code snippets
  --env, -e ENVIRONMENT
                        Environment for variable substitution
  --selector-label SELECTOR_LABEL
                        Prometheus label for service selection (default:
                        service)
  --ref-root DIR        Load root: a v2 manifest inside DIR may $ref any file
                        inside DIR (default: the manifest's directory)
```

- `--check` needs a Prometheus URL, from `--prometheus-url` or `NTHLAYER_PROMETHEUS_URL`. Without one it exits 2. It looks for series whose `--selector-label` (default `service`) equals `metadata.name`.
- `--show-code` prints snippets only for metrics marked missing, which needs `--check`. Without `--check` it prints "All checked metrics are present!", which means nothing was checked.
- `--env` is recorded for a v2 manifest and changes nothing.

## Examples

Recommendations for `checkout-api.yaml` (type `api`):

```console
$ nthlayer recommend-metrics checkout-api.yaml
...
Service: checkout-api
Type: api
Tier: critical

Standard: OpenTelemetry Semantic Conventions

REQUIRED (SLO-critical)
┏━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━┳━━━━━━━━━┓
┃ Metric                       ┃ Type      ┃ Unit    ┃
┡━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━╇━━━━━━━━━┩
│ http.server.request.duration │ histogram │ seconds │
└──────────────────────────────┴───────────┴─────────┘

RECOMMENDED
┏━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━┳━━━━━━━━━━━┓
┃ Metric                      ┃ Type           ┃ Unit      ┃
┡━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━╇━━━━━━━━━━━┩
│ http.server.active_requests │ updown_counter │ {request} │
│ http.server.request.size    │ histogram      │ bytes     │
│ http.server.response.size   │ histogram      │ bytes     │
└─────────────────────────────┴────────────────┴───────────┘

SUMMARY
  Required:    1 metrics
  Recommended: 3 metrics

Run with --check to validate against live Prometheus
```

`--format json` gives a flat object: `service`, `service_type`, `tier`, `runtime`, `required`, `recommended`, `runtime_metrics` and `summary`.

```json
{
  "service": "checkout-api",
  "service_type": "api",
  "tier": "critical",
  "runtime": null,
  "required": [
    {
      "name": "http.server.request.duration",
      "type": "histogram",
      "unit": "seconds",
      "description": "Duration of HTTP server requests",
      "status": "unknown",
      "found_as": null,
      "match_confidence": 0.0,
      "slo_usage": [
        "latency",
        "availability"
      ],
      "requirement_level": "required"
    }
  ],
  "recommended": [
    ...
  ],
  "runtime_metrics": [],
  "summary": {
    "required_coverage": 0.0,
    "recommended_coverage": 0.0,
    "slo_ready": false
  }
}
```

Only the JSON goes to stdout, so it can be piped straight into `jq`.

A check against a Prometheus that cannot be reached:

```console
$ nthlayer recommend-metrics checkout-api.yaml --check -p http://127.0.0.1:9
...
ℹ Discovering metrics from http://127.0.0.1:9...
... [warning  ] Failed to discover metrics: Could not query Prometheus series at http://127.0.0.1:9/api/v1/series: [Errno 111] Connection refused
ℹ Discovered 0 metrics
...
SUMMARY
  Required:    0/1 (0%) Missing metrics
  Recommended: 0/3 (0%)
$ echo $?
2
```

A connection error counts as zero metrics found, so it reads as "everything missing" and exits 2, the same as a service that exports nothing.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | No `--check`, or every required and recommended metric was found |
| 1 | `--check`: every required metric found, some recommended ones missing |
| 2 | `--check`: a required metric missing (or Prometheus unreachable); `--check` without a URL; or the manifest failed to load |

## Limits

- The recommendations come from the service type only, not from the manifest's declared instrumentation.
- No runtime metrics for v2 manifests.
- An unreachable Prometheus is indistinguishable from missing metrics.

## Sources

- nthlayer-generate: `src/nthlayer_generate/cli/recommend_metrics.py:30-138` (flow, `NTHLAYER_PROMETHEUS_URL` at `:101`, exit codes at `:132-138`), `:263` (`--show-code`), `:343-350` (JSON), `:353-418` (flags)
- nthlayer-generate: `src/nthlayer_generate/metrics/recommender.py:65-68` (fallback to `api`)
- nthlayer-generate: `src/nthlayer_generate/metrics/templates/registry.py:22-43`
- nthlayer-generate: `src/nthlayer_generate/metrics/models.py:112-127` (JSON shape)
- nthlayer-common: `src/nthlayer_common/manifest/parser/v2.py` (sets no `language`); `manifest/parser/loader.py:139-143` (environment applies to legacy only)
- Real output: `nthlayer recommend-metrics`, nthlayer-generate 7.2.3, run 2026-12-28, against `docs-site/examples/`

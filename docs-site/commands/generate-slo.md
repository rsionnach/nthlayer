# nthlayer generate-slo

`nthlayer generate-slo` (from nthlayer-generate) turns a manifest's classical SLOs (`spec.slo`) into a [Sloth](https://sloth.dev) spec at `<output>/sloth/<service>.yaml`. Sloth then generates the multi-window burn-rate rules from it. `apply` writes the same file; use this command when you want only the Sloth spec.

Sloth is the only format.

## Usage

```
usage: nthlayer generate-slo [-h] [--ref-root DIR] [--output OUTPUT_DIR]
                             [--format {sloth}] [--env ENVIRONMENT]
                             [--auto-env] [--dry-run]
                             service_file

positional arguments:
  service_file          Path to service YAML file

options:
  -h, --help            show this help message and exit
  --ref-root DIR        Load root: a v2 manifest inside DIR may $ref any file
                        inside DIR (default: the manifest's directory)
  --output OUTPUT_DIR   Output directory
  --format {sloth}      Output format (sloth)
  --env, --environment ENVIRONMENT
                        Environment name (dev, staging, prod)
  --auto-env            Auto-detect environment from context (CI/CD env vars)
  --dry-run             Preview without writing files
```

- `--output` is a directory; the file goes in its `sloth/` subdirectory. Default `generated`.
- `--env` and `--auto-env` (which reads variables such as `NTHLAYER_ENV`, `ENVIRONMENT` or `DEPLOY_ENV`) are recorded on the manifest. For a v2 manifest they select no overlay; overlays apply only to the legacy format.
- `--dry-run` prints the path it would write and stops. It does not load the manifest, so it does not check it either.

## Example

```bash
nthlayer generate-slo checkout-api.yaml --output gs
```

```
✓ Generated SLOs for checkout-api
   SLO count: 2
   Output: gs/sloth/checkout-api.yaml

Generated SLOs:
   • checkout-api-checkout-availability (99.95%)
   • checkout-api-checkout-latency-p99 (99.0%)

Next steps:
   1. Review generated spec: gs/sloth/checkout-api.yaml
   2. Generate Prometheus rules: sloth generate -i gs/sloth/checkout-api.yaml
   3. Deploy rules to Prometheus
```

The console list prefixes each name with the service; in the file the SLO names are as declared. An excerpt of `gs/sloth/checkout-api.yaml`:

```yaml
version: prometheus/v1
service: checkout-api
labels:
  tier: critical
  team: sre-checkout
  type: api
slos:
- name: checkout-availability
  objective: 99.95
  description: 99.95% of checkout sessions served successfully
  sli:
    events:
      error_query: (sum(rate(http_requests_total{service="checkout-api",status=~"5.."}[{{.window}}]))
        or (0 * sum(rate(http_requests_total{service="checkout-api"}[{{.window}}]))))
      total_query: sum(rate(http_requests_total{service="checkout-api"}[{{.window}}]))
  alerting:
    name: CheckoutApiCheckoutAvailability
    ...
    ticket_alert:
      labels:
        severity: warning
    ...
    page_alert:
      labels:
        severity: critical
...
```

The manifest's `0.9995` target becomes Sloth's percentage `99.95`. The availability SLO declares no queries of its own, and the spec above uses `http_requests_total` for it; the latency SLO's queries are built from the good and total queries in its OpenSLO file. How SLOs are declared: [SLOs and error budgets](../concepts/slos.md).

## Judgment SLOs are skipped

Sloth has no form for a judgment SLO. For [`refund-approver.yaml`](https://github.com/rsionnach/nthlayer/blob/main/docs-site/examples/refund-approver.yaml) the two classical SLOs are written and the two judgment SLOs are skipped with a warning:

```
[warning  ] sloth_slo_skipped              manifest=refund-approver reason=judgment_slo slo=refund-approver-reversal_rate
[warning  ] sloth_slo_skipped              manifest=refund-approver reason=judgment_slo slo=refund-approver-high_confidence_failure
✓ Generated SLOs for refund-approver
   SLO count: 2
```

Judgment SLOs are compiled into recording rules instead; see [generate-recording-rules](generate-recording-rules.md) and [Judgment SLOs](../concepts/judgment-slos.md).

If no SLO can be expressed in Sloth, nothing is written and the command still exits 0.

## Exit codes

| Code | When |
|---|---|
| 0 | Written, nothing to write, or `--dry-run`. |
| 1 | The manifest did not load, or generation failed. |
| 2 | `--format` other than `sloth`. |

## Sources

- nthlayer-generate: `src/nthlayer_generate/demo.py:522-546` (flags, `--output` default `generated`), `:986-1004` (environment resolution)
- nthlayer-generate: `src/nthlayer_generate/cli/generate.py:52-55` (only `sloth` accepted), `:59-64` (`<output>/sloth`, dry run returns before loading), `:66-80` (load errors exit 1), `:89-94` (nothing to write, exit 0), `:103-117` (console list prefixes the service name)
- nthlayer-generate: `src/nthlayer_generate/specs/environment_detection.py:95-116` (`--auto-env` variables)
- nthlayer-common: `src/nthlayer_common/manifest/parser/loader.py:125-145` (environment overlays legacy-only)
- Command output: `nthlayer generate-slo` on `docs-site/examples/checkout-api.yaml` (with and without `--format prometheus`, `--dry-run`) and `refund-approver.yaml`, nthlayer-generate 7.2.3, run 2026-12-28

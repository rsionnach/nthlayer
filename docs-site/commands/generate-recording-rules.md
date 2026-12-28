# nthlayer generate-recording-rules

`nthlayer generate-recording-rules` (from nthlayer-generate) writes the Prometheus recording rules for a manifest: SLO ratios and error budgets, judgment-SLO ratios for an `ai-gate`, and service health rates. The generated alerts and dashboard query these series, so load the rules into Prometheus before relying on either. `apply` writes the same rules as `recording-rules.yaml`.

## Usage

```
usage: nthlayer generate-recording-rules [-h] [--ref-root DIR]
                                         [--output OUTPUT] [--env ENVIRONMENT]
                                         [--auto-env] [--dry-run] [-v]
                                         service_file

positional arguments:
  service_file          Path to service YAML file

options:
  -h, --help            show this help message and exit
  --ref-root DIR        Load root: a v2 manifest inside DIR may $ref any file
                        inside DIR (default: the manifest's directory)
  --output, -o OUTPUT   Output file path (default: generated/recording-
                        rules/{service}.yaml)
  --env, --environment ENVIRONMENT
                        Environment name (dev, staging, prod)
  --auto-env            Auto-detect environment from context (CI/CD env vars)
  --dry-run             Print YAML without writing file
  -v, --verbose         Log info events, such as an SLO whose error budget is
                        skipped
```

`--env` and `--auto-env` are recorded on the manifest; for a v2 manifest they select no overlay.

## Example: an ai-gate

```bash
nthlayer generate-recording-rules refund-approver.yaml -o rr/refund-approver.yaml
```

```
Parsing service specification...
   Service: refund-approver
   Team: trust-and-safety
   Tier: critical
   Type: ai-gate
   SLOs: 4

Building recording rules...
   Groups: 3
   Rules: 23
   • refund-approver_slo_metrics: 11 rules (interval: 30s)
   • refund-approver_judgment_metrics: 6 rules (interval: 30s)
   • refund-approver_health_metrics: 6 rules (interval: 30s)

Writing recording rules to rr/refund-approver.yaml...

✓ Recording rules generated successfully!
...
```

## The groups

| Group | Contents |
|---|---|
| `<service>_slo_metrics` | Per classical SLO: good and total counts over the SLO window, the ratio, and `slo:error_budget_remaining:ratio`. For a latency SLO, also p50, p95 and p99. |
| `<service>_judgment_metrics` | `ai-gate` only. Per judgment SLO: decisions, failures and the ratio over the measurement window, labeled with its `target`. |
| `<service>_health_metrics` | Request rate, error rate and latency (`service:*`); for an `ai-gate`, also decision rate and average confidence. |

Every rule carries `service` and, where it belongs to one, `slo` labels.

From [`checkout-api.yaml`](https://github.com/rsionnach/nthlayer/blob/main/docs-site/examples/checkout-api.yaml), the availability SLO's rules:

```yaml
groups:
- name: checkout-api_slo_metrics
  interval: 30s
  rules:
  - record: slo:requests_total:30d
    expr: sum(increase(http_requests_total{service="checkout-api"}[30d]))
    labels:
      service: checkout-api
      slo: checkout-availability
  - record: slo:requests_success:30d
    expr: (sum(increase(http_requests_total{service="checkout-api",status!~"5.."}[30d]))
      or (0 * sum(increase(http_requests_total{service="checkout-api"}[30d]))))
    ...
  - record: slo:availability:ratio
    expr: slo:requests_success:30d{service="checkout-api",slo="checkout-availability"}
      / (slo:requests_total:30d{service="checkout-api",slo="checkout-availability"}
      > 0)
    labels:
      service: checkout-api
      slo: checkout-availability
      objective: '99.95'
  - record: slo:error_budget_remaining:ratio
    expr: 1 - ((1 - slo:availability:ratio{service="checkout-api",slo="checkout-availability"})
      / (1 - 0.9995))
    ...
```

From `refund-approver.yaml`, the `reversal_rate` judgment SLO (7 day window, at most 5% reversed):

```yaml
- name: refund-approver_judgment_metrics
  interval: 30s
  rules:
  - record: ai_gate:decisions_total:7d
    expr: sum(increase(nthlayer_decisions_total{service="refund-approver"}[7d]))
    ...
  - record: ai_gate:decisions_reversed:7d
    expr: (sum(increase(nthlayer_reversals_total{service="refund-approver"}[7d]))
      or (0 * sum(increase(nthlayer_decisions_total{service="refund-approver"}[7d]))))
    ...
  - record: ai_gate:reversal_rate:ratio
    expr: ai_gate:decisions_reversed:7d{service="refund-approver"} / (ai_gate:decisions_total:7d{service="refund-approver"}
      > 0)
    labels:
      service: refund-approver
      target: '0.05'
      slo: reversal_rate
```

What these series measure: [Judgment SLOs](../concepts/judgment-slos.md).

## Judgment thresholds

`calibration` and `feedback_latency` thresholds get rules (in the judgment group, and a `<service>_judgment_thresholds_*` group at a 5 minute interval for the 30 day fractions). `segments`, `stability` and `audit_backlog` have no data source yet and produce no rules, so `refund-approver.yaml`'s two `segments` thresholds add nothing above.

## Loading the rules

Add the file to Prometheus's `rule_files` and reload, as the command's closing text says. For Mimir or Cortex, `nthlayer apply --push-ruler` pushes them, with the alerts, to the ruler named by `MIMIR_RULER_URL`; see [Mimir/Cortex](../integrations/mimir.md).

## Exit codes

| Code | When |
|---|---|
| 0 | Written, or printed with `--dry-run`. |
| 1 | The manifest did not load, or the rules could not be built. |

## Sources

- nthlayer-generate: `src/nthlayer_generate/demo.py:748-774` (flags)
- nthlayer-generate: `src/nthlayer_generate/cli/recording_rules.py:17-136` (default path `generated/recording-rules/<service>.yaml`, exit codes)
- nthlayer-generate: `src/nthlayer_generate/recording_rules/manifest_builder.py:141-195` (groups, `ai-gate` judgment group, thresholds window group at 5m), `:602-632` (threshold types with and without rules), `:940` (health group)
- nthlayer-generate: `src/nthlayer_generate/cli/apply.py:351-430` (`--push-ruler` sends the recording rules, then the alerts)
- nthlayer-common: `src/nthlayer_common/manifest/parser/loader.py:125-145` (environment overlays legacy-only)
- Command output: `nthlayer generate-recording-rules` on `docs-site/examples/refund-approver.yaml` and `checkout-api.yaml` (`--dry-run`), and `apply` on both, nthlayer-generate 7.2.3, run 2026-12-28

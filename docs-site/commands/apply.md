# nthlayer apply and nthlayer plan

`nthlayer apply` (from nthlayer-generate) compiles one manifest into everything it can generate: a Sloth SLO spec, Prometheus recording rules, alert rules, a Grafana dashboard and a Backstage entity. It writes them to a directory and can optionally push the dashboard to Grafana and the rules to a Mimir or Cortex ruler.

`nthlayer plan` shows what `apply` would generate, without writing anything. Run it first.

Both take **one manifest per run**. To compile several services, run the command once per file.

## plan

```
usage: nthlayer plan [-h] [--env ENV] [--ref-root DIR]
                     [--format {table,json,sarif,junit,markdown}]
                     [--output OUTPUT] [-v]
                     service_yaml

positional arguments:
  service_yaml          Path to service YAML file

options:
  -h, --help            show this help message and exit
  --env ENV             Environment (dev, staging, prod)
  --ref-root DIR        Load root: a v2 manifest inside DIR may $ref any file
                        inside DIR (default: the manifest's directory)
  --format, -f {table,json,sarif,junit,markdown}
                        Output format (default: table)
  --output, -o OUTPUT   Write output to file instead of stdout
  -v, --verbose         Show detailed information
```

Against [`checkout-api.yaml`](https://github.com/rsionnach/nthlayer/blob/main/docs-site/examples/checkout-api.yaml):

```bash
nthlayer plan checkout-api.yaml
```

```
The following resources will be created:

  ✓ SLOs         2 defined
     └ checkout-availability (99.95%, 30d)
     └ checkout-latency-p99 (99.0%, 30d)

  ✓ Alerts       2 generated
     └ Unknown (2 alerts)

  ✓ Dashboard    1 generated
     └ checkout-api-dashboard (5 panels)

  ✓ Recording    15 rules
     └ checkout-api_slo_metrics (11 rules)
     └ checkout-api_health_metrics (4 rules)

Total: 7 resources
```

The panel count is of charts: the dashboard also has two row headings. `--format json`, `sarif`, `junit` and `markdown` give the same plan as a report for CI.

## apply

```
usage: nthlayer apply [-h] [--env ENV] [--ref-root DIR]
                      [--output-dir OUTPUT_DIR] [--dry-run]
                      [--skip {slos,recording-rules,backstage,alerts,dashboard,pagerduty} [{slos,recording-rules,backstage,alerts,dashboard,pagerduty} ...]]
                      [--only {slos,recording-rules,backstage,alerts,dashboard,pagerduty} [{slos,recording-rules,backstage,alerts,dashboard,pagerduty} ...]]
                      [-v] [--output {text,json}] [--push-grafana]
                      [--push-ruler] [--lint]
                      [--prometheus-url PROMETHEUS_URL]
                      service_yaml
```

| Option | What it does |
|---|---|
| `--output-dir DIR` | Where to write. Default `generated/<service>/`. |
| `--dry-run` | Runs `plan` instead (`--output json` maps to `plan --format json`). |
| `--skip TYPE ...`, `--only TYPE ...` | Leave out, or keep only, resource types: `slos`, `recording-rules`, `backstage`, `alerts`, `dashboard`, `pagerduty`. |
| `--force` | No longer listed, still accepted. There is no cache, so it changes nothing. |
| `-v` | Progress lines while generating. |
| `--output text\|json` | Summary format. With `json`, stdout carries only the JSON report. |
| `--push-grafana` | After writing, push the dashboard to Grafana. |
| `--push-ruler` | After writing, push `recording-rules.yaml` and `alerts.yaml` to a Mimir or Cortex ruler. |
| `--lint` | Check `alerts.yaml` with [pint](https://github.com/cloudflare/pint). |
| `--prometheus-url URL`, `-p` | Prometheus to query for metric discovery when building the dashboard. Falls back to `NTHLAYER_PROMETHEUS_URL`. |
| `--env ENV` | Recorded on the manifest. For a v2 manifest it selects no overlay; environment overlays apply only to the legacy format. |

### Example

```bash
nthlayer apply checkout-api.yaml --output-dir out
```

```
  ✓ SLOs         2 created
  ✓ Recording    15 rules
  ✓ Backstage    1 created
  ✓ Alerts       2 generated
  ✓ Dashboard    1 generated

Applied 21 resources in 0.0s → out/
```

With `nthlayer apply checkout-api.yaml --output-dir out-json --output json`:

```json
{
  "duration_seconds": 0.010430574417114258,
  "errors": [],
  "output_dir": "out-json",
  "resources_created": {
    "alerts": 2,
    "backstage": 1,
    "dashboard": 1,
    "recording-rules": 15,
    "slos": 2
  },
  "service_name": "checkout-api",
  "success": true,
  "total_resources": 21
}
```

For [`refund-approver.yaml`](https://github.com/rsionnach/nthlayer/blob/main/docs-site/examples/refund-approver.yaml), an `ai-gate`, the recording rules gain a `refund-approver_judgment_metrics` group (23 rules in all). Its judgment SLOs are left out of the Sloth spec, and `apply` says so:

```
[warning  ] sloth_slo_skipped              manifest=refund-approver reason=judgment_slo slo=refund-approver-reversal_rate
[warning  ] sloth_slo_skipped              manifest=refund-approver reason=judgment_slo slo=refund-approver-high_confidence_failure
```

## What gets written

What `apply` generates depends on what the manifest declares:

| File | Written when the manifest has |
|---|---|
| `sloth/<service>.yaml` | classical SLOs (`spec.slo`). A [Sloth](https://sloth.dev) spec, `version: prometheus/v1`; judgment SLOs are skipped. |
| `recording-rules.yaml` | SLOs, or judgment thresholds alone. See [generate-recording-rules](generate-recording-rules.md). |
| `backstage.json` | SLOs. |
| `alerts.yaml` | `spec.dependencies`. |
| `dashboard.json` | `spec.dependencies` (or observability). See [generate-dashboard](generate-dashboard.md). |

For both examples the alerts are `SLONotEvaluable` rules, one per SLO, firing when an SLO's ratio is absent or NaN for an hour:

```yaml
groups:
- name: checkout-api-slo
  rules:
  - alert: SLONotEvaluable
    expr: absent(slo:availability:ratio{service="checkout-api",slo="checkout-availability"}) or (slo:availability:ratio{service="checkout-api",slo="checkout-availability"}
      != slo:availability:ratio{service="checkout-api",slo="checkout-availability"})
    for: 1h
    labels:
      slo: checkout-availability
      severity: info
  ...
```

The PagerDuty step (`pagerduty-config.json`, `alertmanager.yaml`) runs only for a manifest with PagerDuty ownership, which v2 has no field for. It never runs for a v2 manifest.

## Pushing

**Grafana** (`--push-grafana`) reads `NTHLAYER_GRAFANA_URL` and `NTHLAYER_GRAFANA_API_KEY` (and `NTHLAYER_GRAFANA_ORG_ID`, default 1). Without both, or when the push fails, `apply` exits 1 and says why; `dashboard.json` is still written. A run that generated no dashboard (none for this manifest, or `--skip dashboard`) also exits 1 with `--push-grafana`, since nothing could be pushed.

**Mimir or Cortex ruler** (`--push-ruler`) pushes the recording rules, then the alerts, to the ruler at `MIMIR_RULER_URL`. For Cortex, also set `MIMIR_RULES_API_PATH=/api/v1/rules`. Tenant and credentials are on [Mimir/Cortex](../integrations/mimir.md). Without `MIMIR_RULER_URL`, or when a push fails, `apply` exits 1.

The `~/.nthlayer/config.yaml` that [setup](setup.md) writes is not read by either.

## Exit codes

| Code | When |
|---|---|
| 0 | Everything asked for happened: generated, and pushed or linted if asked. |
| 1 | Something asked for did not happen: the manifest did not load, the output directory is not writable, a generator failed, metric discovery failed, an `--only` type is one the manifest does not produce, `--lint` could not run (no pint, no `alerts.yaml`) or pint found errors, or a `--push-grafana` or `--push-ruler` did not happen. |

Since nthlayer-generate 6.0.0 (opensrm-env3), each of these exits 1. In 5.x, a missing pint, an unconfigured or failed Grafana push, an unconfigured ruler and an unproduced `--only` type only printed a warning and exited 0.

`plan` exits 0 on success and 1 if the manifest did not load.

## Limits

- `--force` is a no-op.

## Sources

- nthlayer-generate: `src/nthlayer_generate/demo.py:442-462` (`plan` flags), `:465-507` (`apply` flags)
- nthlayer-generate: `src/nthlayer_generate/cli/plan.py:225-270` (formats, exit codes)
- nthlayer-generate: `src/nthlayer_generate/cli/apply.py:117-241` (dry-run delegates to plan, JSON to stdout, exit codes), `:244-293` (`--lint`, exits 1 without pint or `alerts.yaml`), `:299-430` (`--push-ruler`, `MIMIR_*` variables, exits 1 when the push did not happen)
- nthlayer-generate: `src/nthlayer_generate/orchestrator.py:38-65` (which resource types a manifest triggers; PagerDuty needs `ownership.pagerduty`), `:108-109` (default `generated/<service>`), `:150-204` (`force` accepted and unused; `--skip`/`--only` filter; an `--only` type not produced is an error), `:206-222` (`--push-grafana` after generation; no dashboard is an error)
- nthlayer-generate: `src/nthlayer_generate/orchestration/handlers.py:52` (`sloth/`), `:92` (`alerts.yaml`), `:143-151` (`dashboard.json`), `:186` (`recording-rules.yaml`), `:240-330` (PagerDuty files), `:356-363` (`backstage.json`), `:371-440` (Grafana push variables; a push that did not happen raises `ProviderError`)
- nthlayer-common: `src/nthlayer_common/manifest/parser/loader.py:125-145` (environment overlays legacy-only); `src/nthlayer_common/manifest/parser/v2.py` (no PagerDuty field parsed)
- Command output: `nthlayer plan` and `nthlayer apply [--output json]` on `docs-site/examples/checkout-api.yaml` and `refund-approver.yaml`, nthlayer-generate 7.2.3, run 2026-12-28
- nthlayer-generate `CHANGELOG.md` 6.0.0 (BREAKING CHANGES) and 6.0.1
- opensrm beads: opensrm-env3, opensrm-oahe, opensrm-2pz7

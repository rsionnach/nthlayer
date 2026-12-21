# nthlayer generate-alerts

`nthlayer generate-alerts` (nthlayer-generate) writes the Prometheus alert rule file for one manifest. It is the same `alerts.yaml` that [`nthlayer apply`](apply.md) writes: for both example manifests the two files are byte-for-byte identical.

The file can hold three kinds of alert:

- **`SLONotEvaluable`**, one per SLO that generate records a value for, classical and judgment alike. It fires when the SLO's recorded series is absent or NaN for an hour. Severity `info`, never a page. A service that serves nothing records no ratio, so without this alert a total outage would look like "no breach".
- **Judgment-threshold alerts**, `AIGate<Type><Bound>Breach` and `AIGate<Type><Bound>NotEvaluable`, for the `judgment_threshold` bounds that have a recording rule: `calibration` and `feedback_latency`. `segments`, `stability` and `audit_backlog` bounds get no alert.
- **Dependency alerts** from the bundled [awesome-prometheus-alerts](https://github.com/samber/awesome-prometheus-alerts) templates, one set per dependency technology.

**For a v2 manifest you get the first two kinds only.** A v2 dependency has no way to declare its technology, so no dependency template is selected (opensrm-fyo4). Separately, the published 5.0.14 package does not ship the template files, so even a manifest that names a technology gets `Error loading alerts - No such file or directory`. See [Technology templates](../integrations/technologies.md).

Burn-rate alerts are not in this file. They are in the Sloth spec that `apply` writes (`sloth/<service>.yaml`, `ticket_alert` and, for `critical` services, `page_alert`). See [Service tiers](../concepts/tiers.md) and [generate-slo](generate-slo.md).

## Usage

```console
$ nthlayer generate-alerts --help
usage: nthlayer generate-alerts [-h] [--output OUTPUT] [--env ENVIRONMENT]
                                [--auto-env] [--dry-run]
                                [--runbook-url RUNBOOK_URL]
                                [--notification-channel NOTIFICATION_CHANNEL]
                                [--grafana-url GRAFANA_URL]
                                service_file

positional arguments:
  service_file          Path to service YAML file

options:
  -h, --help            show this help message and exit
  --output, -o OUTPUT   Output file path (default:
                        generated/alerts/{service}.yaml)
  --env, --environment ENVIRONMENT
                        Environment name (dev, staging, prod)
  --auto-env            Auto-detect environment from context (CI/CD env vars)
  --dry-run             Preview alerts without writing file
  --runbook-url RUNBOOK_URL
                        Base URL for runbook links
  --notification-channel NOTIFICATION_CHANNEL
                        Notification channel (pagerduty, slack, etc.)
  --grafana-url GRAFANA_URL
                        Base URL for Grafana dashboard links
```

What the flags do:

- `--output`: the default `{service}` is the manifest's file name without its extension, not `metadata.name`.
- `--runbook-url URL` adds a `runbook: URL/<service>/<alert>` annotation.
- `--notification-channel NAME` adds a `channel: NAME` annotation.
- `--grafana-url URL` adds a `dashboard: URL/d/<service>-overview?var-service=<service>` annotation. `<service>-overview` is the uid of the dashboard generate writes.
- `--env` and `--auto-env`: for a v2 manifest the environment is recorded but changes nothing. The command prints an "Alert Filtering Strategy" for the environment, but the file it writes is identical to one written without `--env`.

Every alert also gets `service`, `team` and `tier` labels, and a `routing` label. For a v2 manifest `routing` is always `self`.

## Examples

Preview the alerts for `checkout-api.yaml` (two classical SLOs, no judgment SLOs):

```console
$ nthlayer generate-alerts checkout-api.yaml --dry-run
...
Mode: Dry run (preview only)

✅ Generated 2 total alerts
   Breakdown: SLO not-evaluable=2

Dry run - alerts not written to file

Sample alerts generated:
   1. SLONotEvaluable (info, slo)
   2. SLONotEvaluable (info, slo)

Run without --dry-run to write to generated/alerts/checkout-api.yaml
```

Write the file for `refund-approver.yaml`. It has two classical and two judgment SLOs, so it gets four `SLONotEvaluable` alerts. Its two `judgment_threshold` entries are both `segments`, which get none.

```console
$ nthlayer generate-alerts refund-approver.yaml -o generated/alerts/refund-approver.yaml
...
✅ Generated 4 total alerts
   Breakdown: SLO not-evaluable=4
   Written to: generated/alerts/refund-approver.yaml
...
```

A judgment SLO's alert reads the `ai_gate:*` series that generate's recording rules produce:

```yaml
groups:
- name: refund-approver-slo
  rules:
  ...
  - alert: SLONotEvaluable
    expr: absent(ai_gate:reversal_rate:ratio{service="refund-approver"}) or (ai_gate:reversal_rate:ratio{service="refund-approver"}
      != ai_gate:reversal_rate:ratio{service="refund-approver"})
    for: 1h
    labels:
      slo: refund-approver-reversal_rate
      severity: info
      service: refund-approver
      team: trust-and-safety
      tier: critical
      routing: self
    annotations:
      summary: 'refund-approver: SLO refund-approver-reversal_rate not evaluable'
      ...
```

The output is a plain Prometheus rule file (`groups:`), so load it with `rule_files` or your rule pipeline. The "Deploy to Prometheus: kubectl apply -f" hint the command prints does not apply to it: the file is not a Kubernetes object.

## Tier

Tier filtering applies only to dependency templates: `critical` keeps every template alert, `standard` keeps critical and warning, `low` keeps critical only, and any other tier keeps all. `SLONotEvaluable` and judgment-threshold alerts are written whatever the tier. With a v2 manifest, then, the tier only sets the `tier` label. See [Service tiers](../concepts/tiers.md).

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Alerts written, or previewed with `--dry-run` |
| 1 | The file is missing, the manifest fails to load, or no alert was generated |

When no alert is generated the command prints a tip in the legacy `resources: - kind: Dependencies` format. That format does not apply to a v2 manifest (opensrm-0khv).

## Limits

- No dependency alerts for v2 manifests (opensrm-fyo4), and no template files in the published 5.0.14 package.
- `--env` does not change the output for a v2 manifest.

## Sources

- nthlayer-generate: `src/nthlayer_generate/demo.py:528-553` (flags), `:962-981` (environment resolution)
- nthlayer-generate: `src/nthlayer_generate/cli/generate_alerts.py:52-57` (default output), `:78-88`, `:90-99` (empty result, legacy tip, exit 1)
- nthlayer-generate: `src/nthlayer_generate/generators/alerts.py:30-45` (tier filter), `:71-139` (the three alert sources), `:262-303` (rule file format)
- nthlayer-generate: `src/nthlayer_generate/generators/slo_not_evaluable_alerts.py:1-55`
- nthlayer-generate: `src/nthlayer_generate/generators/judgment_threshold_alerts.py:1-21`, `:38-41`
- nthlayer-generate: `src/nthlayer_generate/alerts/models.py:132-153` (labels and annotations)
- nthlayer-generate: `src/nthlayer_generate/specs/helpers.py:14-70` (dependency technology)
- nthlayer-generate: `pyproject.toml:179-183` (no package data; template files absent from the installed 5.0.14 package)
- nthlayer-common: `src/nthlayer_common/manifest/parser/loader.py:139-143` (environment applies to legacy only), `manifest/models.py:1111` (`support_model` default `self`)
- Real output: `nthlayer generate-alerts` 5.0.14 against `docs-site/examples/checkout-api.yaml` and `refund-approver.yaml`, compared with `apply` output

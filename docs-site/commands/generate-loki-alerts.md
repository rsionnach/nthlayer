# nthlayer generate-loki-alerts

`nthlayer generate-loki-alerts` (nthlayer-generate) writes LogQL alert rules for one manifest, in the rule-group format the Grafana Loki ruler reads. It writes two kinds of alert:

- **Service alerts** on the service's own logs, chosen by `spec.service.type`.
- **Dependency alerts** on each dependency's logs, chosen by the dependency's technology.

**For a v2 manifest you get service alerts only.** A v2 dependency has no way to declare its technology, so no dependency patterns are selected (opensrm-fyo4). See [Technology templates](../integrations/technologies.md).

[`nthlayer apply`](apply.md) does not write Loki alerts. This command is the only way to get them.

## Usage

```console
$ nthlayer generate-loki-alerts --help
usage: nthlayer generate-loki-alerts [-h] [--output OUTPUT] [--dry-run]
                                     [--ref-root DIR]
                                     service_file

positional arguments:
  service_file         Path to service YAML file

options:
  -h, --help           show this help message and exit
  --output, -o OUTPUT  Output file path (default: generated/{service}/loki-
                       alerts.yaml)
  --dry-run            Preview alerts without writing file
  --ref-root DIR       Load root: a v2 manifest inside DIR may $ref any file
                       inside DIR (default: the manifest's directory)
```

Here `{service}` is the manifest's `metadata.name`. `--dry-run` prints the first 2,000 characters of the rule file instead of writing it.

## Example

```console
$ nthlayer generate-loki-alerts checkout-api.yaml -o loki/checkout-api.yaml
...
Service: checkout-api
Type: api
Tier: critical
Dependencies: none

✓ Generated 3 Loki alerts

Alert breakdown:
  Service alerts: 3
  Dependency alerts: 0

✓ Wrote alerts to: loki/checkout-api.yaml

✓ Done!
```

`checkout-api` declares two dependencies, but "Dependencies: none" is correct for a v2 manifest: neither has a technology. The file:

```yaml
groups:
- name: checkout-api
  rules:
  - alert: checkout-api_ApplicationError
    expr: sum(count_over_time({app="checkout-api"} |~ "(?i)error|exception|fatal"
      [5m])) > 10
    for: 5m
    labels:
      severity: warning
      source: service
      service: checkout-api
      tier: critical
      team: sre-checkout
      technology: api
    annotations:
      summary: '[checkout-api] Application errors detected'
      description: Error-level log entries detected in application logs.
  - alert: checkout-api_ApplicationPanic
    expr: count_over_time({app="checkout-api"} |~ "(?i)panic|segfault|SIGSEGV" [1m])
      > 0
    for: 0m
    ...
  - alert: checkout-api_ApplicationHighErrorRate
    expr: sum(count_over_time({app="checkout-api"} |~ "(?i)error|exception" [5m]))
      > 100
    for: 5m
    ...
```

`refund-approver.yaml` (type `ai-gate`) gets the same three application alerts. There is no ai-gate pattern set, so any type without its own patterns falls back to the application patterns.

## How the rules are built

- Service alerts select logs with `{app="<service>"}`. Dependency alerts select logs with `{app="<technology>", service="<service>"}`. Your Loki streams must carry those labels, or the rules match nothing.
- Names are `<service>_<pattern>` for service alerts and `<service>_<technology>_<pattern>` for dependency alerts.
- A pattern with a threshold becomes `sum(count_over_time(...[window])) > threshold`. A pattern without one fires on any match in one minute.
- Tier changes severity in one case only: for a `low` service, `critical` patterns become `warning`. Every alert gets `service`, `tier` and `team` labels.

The technologies with log patterns are listed in [Technology templates](../integrations/technologies.md).

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Alerts written, or previewed with `--dry-run` |
| 1 | The file is missing, or loading or generation failed |

## Limits

- No dependency alerts for v2 manifests (opensrm-fyo4).
- The patterns are generic regular expressions over log lines. Expect to tune thresholds for your log volume.

## Sources

- nthlayer-generate: `src/nthlayer_generate/cli/generate_loki.py:14-111` (command, output path at `:94-95`, preview at `:86-92`, exit codes), `:114-133` (flags)
- nthlayer-generate: `src/nthlayer_generate/loki/generator.py:100-122` (manifest to alerts), `:124-195` (service and dependency alerts, names, labels), `:197-232` (LogQL), `:234-250` (tier severity)
- nthlayer-generate: `src/nthlayer_generate/loki/templates.py:839-878` (pattern sets, fallback to application patterns)
- nthlayer-generate: `src/nthlayer_generate/specs/helpers.py:14-70` (dependency technology)
- nthlayer-generate: `src/nthlayer_generate/orchestration/` (no Loki step in `apply`)
- Real output: `nthlayer generate-loki-alerts`, nthlayer-generate 7.2.3, run 2026-12-28, against `docs-site/examples/checkout-api.yaml` and `refund-approver.yaml`

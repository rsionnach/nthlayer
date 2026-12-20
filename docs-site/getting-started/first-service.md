# Your first service

Write a v2 manifest from the smallest one NthLayer accepts, then add an SLO. The manifest below is cut down from [`checkout-api.yaml`](https://github.com/rsionnach/nthlayer/blob/main/docs-site/examples/checkout-api.yaml); replace the names with your own.

!!! warning "Do not start from `nthlayer init` yet"
    In nthlayer-generate 5.0.14, `nthlayer init` writes the pre-v1 format (top-level `service:` and `resources:`), not v2, despite its generator being named `_generate_service_yaml_v2`. Write the manifest by hand as below. If you have an srm/v1 manifest, `nthlayer migrate-manifest <file>` upgrades it to v2.

## 1. The smallest manifest

```yaml
apiVersion: opensrm.nthlayer.io/v2
kind: ServiceManifest
metadata:
  name: checkout-api
  labels:
    tier: critical
spec:
  owner:
    group: "group:default/sre-checkout"
  service:
    name: checkout-api
    type: api
    description: "Creates and confirms customer checkout sessions"
  slo:
    - apiVersion: openslo/v1
      kind: SLO
      metadata:
        name: checkout-availability
      spec:
        service: checkout-api
        objectives:
          - displayName: "99.95% of checkout sessions served successfully"
            target: 0.9995
```

What each field is for:

- `metadata.name`: lowercase letters, digits and hyphens.
- `metadata.labels.tier`: `critical`, `standard` or `low`. The schema does not require it, but NthLayer refuses a manifest without it. The tier sets the deploy gate's error-budget thresholds; see [Service tiers](../concepts/tiers.md).
- `spec.owner.group`: a Backstage-style entity reference, `<kind>:<namespace>/<name>` ([AUTHORING §4.1](https://github.com/rsionnach/opensrm/blob/main/spec/v2/AUTHORING.md#41-owner-required)).
- `spec.service.type`: `api`, `worker`, `stream`, `ai-gate`, `batch`, `database`, or your own `x-` type. Only an `ai-gate` may declare judgment SLOs ([AUTHORING §3.1](https://github.com/rsionnach/opensrm/blob/main/spec/v2/AUTHORING.md#31-the-type-field)).
- `spec.slo`: classical SLOs as OpenSLO v1 documents. Targets are ratios (`0.9995`), never percentages ([AUTHORING §4.3](https://github.com/rsionnach/opensrm/blob/main/spec/v2/AUTHORING.md#43-slo--classical-slos)).

Validate and plan it:

```bash
nthlayer validate checkout-api.yaml
nthlayer plan checkout-api.yaml
```

```
✓ Valid service definition

Service: checkout-api
Resources: 1

✓ Ready to generate SLOs
```

```
The following resources will be created:

  ✓ SLOs         1 defined
     └ checkout-availability (99.95%, 30d)

  ✓ Recording    8 rules
     └ checkout-api_slo_metrics (4 rules)
     └ checkout-api_health_metrics (4 rules)

Total: 4 resources
```

## 2. Add a latency SLO

An SLO can live in its own OpenSLO file and be pulled in by `$ref`, a path relative to the manifest. NthLayer refuses a `$ref` that resolves outside the manifest's directory. Save the example's latency SLO as `slos/checkout-latency-p99.yaml`:

```yaml
apiVersion: openslo/v1
kind: SLO
metadata:
  name: checkout-latency-p99
  displayName: Checkout latency p99
  annotations:
    opensrm.nthlayer.io/latency-threshold: "300ms"
spec:
  service: checkout-api
  description: "Share of checkout session requests answered within 300ms"
  indicator:
    metadata:
      name: checkout-fast-requests
    spec:
      ratioMetric:
        counter: true
        good:
          metricSource:
            type: Prometheus
            spec:
              query: sum(rate(http_request_duration_seconds_bucket{service="checkout-api",le="0.3"}[5m]))
        total:
          metricSource:
            type: Prometheus
            spec:
              query: sum(rate(http_request_duration_seconds_count{service="checkout-api"}[5m]))
  timeWindow:
    - duration: 30d
      isRolling: true
  budgetingMethod: Occurrences
  objectives:
    - displayName: "99% of checkout requests within 300ms"
      target: 0.99
```

Then add one line to the manifest's `slo` list:

```yaml
  slo:
    - apiVersion: openslo/v1
      ...
    - $ref: "./slos/checkout-latency-p99.yaml"
```

Plan again:

```
  ✓ SLOs         2 defined
     └ checkout-availability (99.95%, 30d)
     └ checkout-latency-p99 (99.0%, 30d)

  ✓ Recording    15 rules
     └ checkout-api_slo_metrics (11 rules)
     └ checkout-api_health_metrics (4 rules)

Total: 5 resources
```

## 3. Apply

```bash
nthlayer apply checkout-api.yaml
```

This manifest produces recording rules, a Sloth spec and a Backstage entity. Alerts and the dashboard are generated once the manifest declares `spec.dependencies` (or observability), as the full `checkout-api.yaml` does; see [Quick start](quick-start.md) for that output.

To push as well as write: `--push-grafana` sends the dashboard to Grafana (needs `NTHLAYER_GRAFANA_URL`) and `--push-ruler` sends the alerts to a Mimir or Cortex ruler (needs `MIMIR_RULER_URL`). See [apply](../commands/apply.md).

## Next steps

- [The manifest (OpenSRM)](../concepts/opensrm.md): what the format is for.
- [Judgment SLOs](../concepts/judgment-slos.md): SLOs on decisions, for an `ai-gate`.
- The spec's [AUTHORING guide](https://github.com/rsionnach/opensrm/blob/main/spec/v2/AUTHORING.md): every block, field by field.

## Sources

- nthlayer: `docs-site/examples/checkout-api.yaml`, `docs-site/examples/slos/checkout-latency-p99.yaml`, `docs-site/examples/refund-approver.yaml:1-3` (out-of-directory `$ref` refused)
- Command output: nthlayer-generate 5.0.14, run on the manifest above before and after adding the `$ref`; both versions also pass `check-jsonschema` against `opensrm: spec/v2/schema.json`
- nthlayer-generate: `src/nthlayer_generate/cli/init.py:205` and `:327-369` (`init` writes `service:` + `resources:`), confirmed by running `nthlayer init search-api --team search --no-interactive`; `src/nthlayer_generate/orchestrator.py:33-60` (alerts and dashboard need dependencies or observability); `src/nthlayer_generate/demo.py:461-498` (apply flags)
- nthlayer-common: `src/nthlayer_common/manifest/parser/v2.py:209-215` (tier required); `src/nthlayer_common/tiers.py:28-34` (tier names), `:63-93` (per-tier gate thresholds)
- nthlayer-workers: `src/nthlayer_workers/observe/gate/evaluator.py:13-24` (gate thresholds from tier)
- opensrm: `spec/v2/schema.json` (`Metadata.name` pattern, `Owner.group`, `ServiceIdentity` required `name`, `type`; `ServiceType`; judgment SLOs only on `ai-gate`)

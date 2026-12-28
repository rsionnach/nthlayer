# Judgment SLOs

A classical SLO tells you a service answered, and answered fast. It cannot tell you the answer was right. A judgment SLO measures that: how often a service's decisions hold up, for example how often a human overturns them. You declare judgment SLOs in the service's OpenSRM manifest, nthlayer-generate compiles recording rules for them, and the measure module in nthlayer-workers evaluates them and raises a breach.

Judgment SLOs are only allowed on a service whose `spec.service.type` is `ai-gate`. The field-by-field shape lives in the spec: [AUTHORING.md §4.4](https://github.com/rsionnach/opensrm/blob/main/spec/v2/AUTHORING.md#44-judgment_slo--decision-quality-slos) and [§5](https://github.com/rsionnach/opensrm/blob/main/spec/v2/AUTHORING.md#5-the-five-judgment-slo-types).

## The five types

| `judgment_type` | What it measures |
|---|---|
| `reversal_rate` | How often a human overturns a decision. |
| `high_confidence_failure` | How often a decision made with high confidence turns out wrong. |
| `audit_sampling` | Quality found by auditing a sample of decisions. |
| `outcomes` | How often decisions turn out incorrect, among those whose outcome is known. |
| `escalation` | How often decisions are escalated to a human. |

Error magnitudes, such as variance across customer segments, drift or calibration error, are not judgment SLOs. They are bounds declared under `judgment_threshold` ([AUTHORING.md §5A](https://github.com/rsionnach/opensrm/blob/main/spec/v2/AUTHORING.md#5a-the-five-judgment-threshold-types)).

## Declaring them

From [`examples/refund-approver.yaml`](../examples/refund-approver.yaml), an `ai-gate` that decides customer refunds:

```yaml
  judgment_slo:
    # How often a human overturns an auto-approval.
    - service: refund-approver
      judgment_type: reversal_rate
      measurement:
        window: 7d
        source: lineage
      target:
        maximum_reversal_rate: 0.05
      breach_actions:
        - notify: "group:default/trust-and-safety"
        - create_case:
            priority: P2
    ...
    - judgment_type: high_confidence_failure
      measurement:
        confidence_threshold: 0.9
        window: 30d
      target:
        maximum_failure_rate: 0.02
      ...
```

Targets are ratios from 0 to 1, never percentages. `maximum_reversal_rate: 0.05` is a ceiling on the rate; nthlayer-common loads it as an SLI floor of 95 (at least 95% of decisions not reversed). A value above 1, such as `5`, is refused by `nthlayer validate`. Each SLO is named `<service>-<judgment_type>`, here `refund-approver-reversal_rate`.

## What generate builds

`nthlayer apply refund-approver.yaml` (nthlayer-generate 7.2.3) writes a `refund-approver_judgment_metrics` recording rule group:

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
  - record: ai_gate:high_confidence_decisions:30d
    expr: sum(increase(ai_gate_decisions_total{service="refund-approver",confidence_bucket="high"}[30d]))
    ...
  - record: ai_gate:high_confidence_failure:ratio
    expr: ai_gate:high_confidence_failures:30d{service="refund-approver"} / (ai_gate:high_confidence_decisions:30d{service="refund-approver"}
      > 0)
    ...
```

`nthlayer_decisions_total` and `nthlayer_reversals_total` are the OpenSRM Addendum A1 counters. The reversal rate is zero when there are decisions and no reversals yet, and absent when there are no decisions in the window.

Generate also writes, per judgment SLO, a dashboard panel and an `SLONotEvaluable` alert (severity `info`, `for: 1h`) that fires when the ratio is absent or NaN, so a missing series never looks healthy. It writes no breach alert for a judgment SLO: the breach comes from measure. The Sloth specs under `sloth/` leave judgment SLOs out (`sloth_slo_skipped ... reason=judgment_slo`).

For `judgment_threshold`, generate writes recording rules and alerts only for `calibration` and `feedback_latency`. `segments`, `stability` and `audit_backlog` get none, so refund-approver's two `segments` thresholds produce no generated output.

## How measure evaluates them

The measure module runs inside `nthlayer-workers serve`, every 60 seconds by default (`--measure-interval`). It reads manifests from core's `GET /manifests` and, for each judgment SLO, queries Prometheus with a query built from its type:

| Type | Query |
|---|---|
| `reversal_rate` | `nthlayer_reversals_total` over `nthlayer_decisions_total`, the same contract generate records |
| `outcomes` | incorrect over correct-or-incorrect `nthlayer_outcomes_total` |
| `high_confidence_failure` | `gen_ai_overrides_hcf_total` over `gen_ai_decisions_total{confidence_bucket="high"}` |
| `escalation`, `audit_sampling` | none: logged once as `measure_slo_not_evaluable` and skipped |

The `high_confidence_failure` query reads different series from the recording rule generate writes for it (`ai_gate_decisions_total`), and neither uses `confidence_threshold` yet.

The result is a rate; measure takes `1 - rate` as the SLI, scales it to 0-100 and compares it with the target. Each cycle it posts a `judgment_slo_evaluation` assessment to core with the value and `healthy` or `breach`. A missing or NaN reading posts nothing.

When an SLO moves from healthy to breach, measure posts a `quality_breach` verdict with a severity from how far past its error budget it is: under 200% consumed is `low`, under 500% `high`, beyond that `critical`. Governance can then lower the service's autonomy and post an `autonomy_change` verdict; SLO breaches feed it unless `MEASURE_SLO_AUTONOMY` is off. Workers do not read a manifest's `breach_actions`.

Judgment thresholds are evaluated on their own cadence (every 900 seconds by default). A threshold breach is a `quality_breach` of severity `high`, and feeds governance only when `MEASURE_THRESHOLD_AUTONOMY` is on (off by default).

From the `quality_breach` verdict, correlate and respond open an incident; see [from quality breach to incident](../architecture/breach-to-incident.html) in the architecture hub, and [Workers](../runtime/workers.md).

## Sources

- opensrm: `spec/v2/AUTHORING.md:356-427` (§4.4, §4.5), `:597-620` (§5), `:817-841` (§5.6 breach actions)
- nthlayer docs: `docs-site/examples/refund-approver.yaml`
- nthlayer-generate 7.2.3, run 2026-12-28, output: `recording-rules.yaml`, `alerts.yaml`, `dashboard.json` from `nthlayer apply` on refund-approver.yaml
- nthlayer-generate: `src/nthlayer_generate/generators/judgment_threshold_alerts.py:1-21` (which threshold types get alerts)
- nthlayer-common: `src/nthlayer_common/manifest/parser/v2.py:805-871` (judgment SLO loading), `src/nthlayer_common/manifest/target_validation.py:203-221` (ceiling to SLI floor)
- nthlayer-workers: `src/nthlayer_workers/measure/adapters/prometheus.py:255-320` (queries by type)
- nthlayer-workers: `src/nthlayer_workers/measure/worker.py:1-18` (outputs, autonomy switches), `:288-316` (breach verdicts), `:540-604` (evaluation), `:606-641` (not evaluable), `:793-840` (severity)
- nthlayer-workers: `src/nthlayer_workers/measure/thresholds/phase.py:38-40` (threshold cadence and severity)
- nthlayer-workers: `src/nthlayer_workers/cli.py:60-61` (`--measure-interval`)
- nthlayer-workers: no match for `breach_actions` under `src/nthlayer_workers/`

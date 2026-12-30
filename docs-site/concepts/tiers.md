# Service tiers

A tier says how much a service matters. You set it as a label on the manifest:

```yaml
metadata:
  name: checkout-api
  labels:
    domain: commerce
    tier: critical
```

The OpenSRM schema treats `labels` as free-form. NthLayer reads `metadata.labels.tier`; a v2 manifest without it is `standard`. A label that is there but empty is refused.

## Accepted values

The manifest loader accepts four values: `critical`, `high`, `standard`, `low`. Anything else fails:

```console
$ nthlayer validate checkout-api.yaml      # with tier: bogus
...
✗ Invalid service definition

Errors:
  • Invalid tier 'bogus'. Must be one of: critical, high, low, standard.
```

## The tier table

From `nthlayer_common.tiers`:

| Tier | Display name | Availability | p99 latency | Budget warning | Budget blocking | PagerDuty urgency |
|---|---|---|---|---|---|---|
| `critical` | Tier 1 - Critical | 99.95% | 200 ms | 20% remaining | 10% remaining | high |
| `high` | High Priority | 99.9% | 300 ms | 20% remaining | 5% remaining | high |
| `standard` | Tier 2 - Standard | 99.9% | 500 ms | 20% remaining | none (advisory) | low |
| `low` | Tier 3 - Low Priority | 99.5% | 1000 ms | 30% remaining | none (advisory) | low |

The module also accepts `tier-1`, `tier-2` and `tier-3` as aliases for `critical`, `standard` and `low`. The v2 manifest loader does not, so write the canonical name in a manifest.

**The availability and latency columns are not applied to your SLOs.** Generate takes every SLO target from `spec.slo`. Changing the tier leaves `recording-rules.yaml` byte-for-byte the same.

## What tier changes in generate's output

Running `nthlayer apply` (nthlayer-generate) on `checkout-api.yaml` with each tier and diffing the output gives exactly these differences:

| Output | `critical` | `high` | `standard` | `low` |
|---|---|---|---|---|
| `sloth/*.yaml`: `page_alert` per SLO | yes | no | no | no |
| `backstage.json`: `deploymentGate.warningThreshold` | 20.0 | 20.0 | 20.0 | 30.0 |
| `backstage.json`: `deploymentGate.blockingThreshold` | 10.0 | 5.0 | null | null |
| `tier` label on alerts, Sloth labels, dashboard tag | `critical` | `high` | `standard` | `low` |

The page alert is the one that wakes someone. Only `critical` gets it; every tier gets the `ticket_alert`:

```yaml
  alerting:
    name: CheckoutApiCheckoutAvailability
    labels:
      tier: critical
      service: checkout-api
    ...
    ticket_alert:
      labels:
        severity: warning
    ...
    page_alert:
      labels:
        severity: critical
      annotations:
        summary: High error budget burn on checkout-api
```

The PagerDuty urgency column is defined but nothing in generate, core or workers reads it. Generate's PagerDuty step, which picks on-call schedules by tier, runs only when the loaded manifest carries PagerDuty ownership, and the v2 parser never sets it (v2 `owner` has no PagerDuty field), so it does not run for a v2 manifest.

## What tier changes at run time

`nthlayer-workers gate` (nthlayer-workers) uses the same warning and blocking thresholds. It reads the service's error budgets from core's assessments, and the SLO that has spent the most decides: at or below the blocking threshold the deploy is blocked; `standard` and `low` have none, so they warn but never block. Without `--tier`, the gate takes the tier from the manifest core serves. With no recent reading it does not decide, and exits `1`. See [Deployment gates](deployment-gates.md).

## Choosing a tier

Pick by what breaks for whom when the service is down, not by how much traffic it serves. `critical` buys a page and a blocking deploy gate; that is worth it only if an outage needs someone now. `high` blocks deploys too, but later (5% of the budget left, not 10%), and does not page.

## Sources

- nthlayer-common: `src/nthlayer_common/tiers.py` (`TIER_CONFIGS`, `_TIER_ALIASES`)
- nthlayer-common: `src/nthlayer_common/manifest/models.py:39-44` (accepted values), `:1182-1187` (error text)
- nthlayer-common: `src/nthlayer_common/manifest/parser/v2.py:250-268` (tier label, default `standard`)
- nthlayer-generate: `src/nthlayer_generate/generators/sloth.py:692-752` (`page_alert` only for `critical`), `src/nthlayer_generate/generators/backstage.py:43-57` (gate thresholds)
- nthlayer-workers: `src/nthlayer_workers/observe/gate/evaluator.py:18-25` (thresholds from the tier table), `resolve_tier` (unknown tier refused), `:166-200` (blocking check); `src/nthlayer_workers/cli.py:217-227` (tier from the manifest)
- Output diff: published nthlayer-generate 7.2.3, `nthlayer apply` on `docs-site/examples/checkout-api.yaml` with `tier` set to each value and with none, run 2026-12-27; the validate error is the same in 5.0.14 and 7.2.3
- nthlayer-generate: `src/nthlayer_generate/orchestration/handlers.py:184-200` (PagerDuty step skipped without `ownership.pagerduty`); nthlayer-common: `src/nthlayer_common/manifest/parser/v2.py:405-431` (v2 ownership has no PagerDuty)
- `pagerduty_urgency`, `availability_target`, `latency_p99_ms` unused: grep over `src/` of nthlayer-generate, nthlayer-core, nthlayer-workers

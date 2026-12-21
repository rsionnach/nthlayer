# Deployment gates

A deployment gate answers one question before a deploy: does this service have error budget left? `nthlayer-workers gate` asks core for the service's latest SLO readings, compares the remaining budget with its tier's thresholds, and exits `0` (deploy), `2` (do not deploy) or `1` (could not decide). Put it in your pipeline before the deploy step.

## Where the readings come from

The gate does not query Prometheus. It reads `slo_status` assessments from core, which the observe module of `nthlayer-workers serve` writes every 60 seconds (`--collect-interval`):

1. nthlayer-generate's recording rules, loaded into Prometheus, record `slo:error_budget_remaining:ratio` for each classical SLO.
2. observe reads each manifest from core, reads that series from Prometheus (`--prometheus-url`), and posts one `slo_status` assessment per SLO with its `percent_consumed`.
3. `nthlayer-workers gate` reads those assessments back.

So the gate needs core and a running `nthlayer-workers serve`, and generate's recording rules in Prometheus. Judgment SLOs have no error budget here: observe posts them as not evaluable, and they do not count toward the gate. Measure handles them; see [Judgment SLOs](judgment-slos.md).

## Running it

```bash
nthlayer-workers gate --service checkout-api --commit-sha "$GIT_SHA" --core-url http://core:8000
```

| Flag | Meaning |
|---|---|
| `--service` | Required. The service name, as in the manifest's `metadata.name`. |
| `--tier` | Thresholds to use. Default: the tier core reads from the manifest (`metadata.labels.tier`). |
| `--commit-sha` | Recorded with the decision. Informational. |
| `--core-url` | Core's address. Default `http://localhost:8000`. |

It prints a JSON result. For [`checkout-api`](../examples/checkout-api.yaml), a critical service, with its two SLOs at 100% and 88% of budget consumed (nthlayer-workers 5.7.0 against nthlayer-core 4.6.1):

```json
{
  "service": "checkout-api",
  "tier": "critical",
  "decision": "BLOCKED",
  "budget_remaining_pct": 6.0,
  "message": "Error budget critical: 6.0% remaining (blocking threshold: 10.0%)",
  "recommendations": [
    "Budget below blocking threshold (10.0%)",
    "Investigate ongoing issues before deploying",
    "Consider waiting for budget recovery"
  ]
}
```

The exit code was `2`. The same readings with `--tier standard`, which has no blocking threshold, gave `WARNING` and exit `0`, with the warning repeated on stderr:

```
WARNING: Error budget low: 6.0% remaining (warning threshold: 20.0%)
```

## How it decides

The gate takes the newest `slo_status` reading per SLO and averages `percent_consumed` across the SLOs that have one. Remaining budget is `100 - average`, floored at 0. Because it is an average, one exhausted SLO does not block on its own if the others are healthy: with readings of 72% and 40% consumed, the gate reported 44% remaining and `APPROVED`.

Then, against the tier's thresholds:

| Tier | Warn at or below | Block at or below |
|---|---|---|
| `critical` | 20% | 10% |
| `standard` | 20% | never |
| `low` | 30% | never |

A tier not in this table (such as `high`) uses `standard`'s thresholds.

| Decision | When | Exit |
|---|---|---|
| `APPROVED` | Remaining budget above the warning threshold. Also when core has no `slo_status` readings for the service at all. | 0 |
| `WARNING` | At or below the warning threshold, or readings exist but none carries a budget (every SLO has no data). | 0 |
| `BLOCKED` | At or below the blocking threshold. | 2 |
| (error) | Core unreachable, no manifest for the service when `--tier` is not given, or the assessments could not be read. | 1 |

Note the first `APPROVED` case: a service with no readings (observe not running, or never collected) passes with `"No SLO assessments found — gate approved by default"`. If you rely on the gate, check that observe is producing readings for the service.

Each run also posts a `deploy_gate` assessment to core with the decision, thresholds, reasons, commit SHA and the ids of the readings it used, so every gate decision is on record.

## Not supported

Earlier versions of this page described a `kind: DeploymentGate` resource with custom thresholds, time-of-day conditions, team exceptions and blast-radius weighting, and an `nthlayer check-deploy` command. None of these is reachable today: `nthlayer` is nthlayer-generate's CLI and has no `check-deploy`; nthlayer-common has a `GatePolicy` model and the evaluator accepts one, but `nthlayer-workers gate` never passes it, so only the tier defaults apply.

For wiring the gate into a pipeline, see [CI/CD](../integrations/cicd.md). For the thresholds and other per-tier defaults, see [Service tiers](tiers.md).

## Sources

- nthlayer-workers: `src/nthlayer_workers/cli.py:80-87` (`gate` flags), `:193-201` (exit codes), `:204-289` (tier from manifest, assessments, `deploy_gate` assessment, output)
- nthlayer-workers: `src/nthlayer_workers/observe/gate/evaluator.py:19-25` (thresholds from tiers), `:45-149` (`check_deploy`: no readings, no budget, average), `:152-165` (unknown tier falls back to standard), `:168-220` (decisions)
- nthlayer-workers: `src/nthlayer_workers/observe/store.py` (`query` newest first), `src/nthlayer_workers/observe/worker.py:39-50` (collect module), `src/nthlayer_workers/observe/slo/collector.py:95-117` (judgment SLOs not evaluable), `:355-376` (`slo_status` data)
- nthlayer-common: `src/nthlayer_common/tiers.py:63-91` (tier thresholds), `src/nthlayer_common/gate_models.py:43-69` (`GatePolicy`, unused by the CLI)
- nthlayer-core: `src/nthlayer_core/catalogue.py:131-136` (`tier` in the manifest response)
- Output: published nthlayer-workers 5.7.0 `gate` run against published nthlayer-core 4.6.1 serving `docs-site/examples/checkout-api.yaml`, with `slo_status` readings posted by hand

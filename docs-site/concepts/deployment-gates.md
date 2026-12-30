---
sources:
  path:
    - nthlayer-workers/docs/upgrading-6.0.md
  symbol:
    - nthlayer-workers/src/nthlayer_workers/observe/gate/evaluator.py::check_deploy
    - nthlayer-workers/src/nthlayer_workers/observe/gate/evaluator.py::resolve_tier
    - nthlayer-workers/src/nthlayer_workers/gate_defaults.py::DEFAULT_MAX_EVIDENCE_AGE_SECONDS
    - nthlayer-common/src/nthlayer_common/tiers.py::TIER_CONFIGS
  command:
    - nthlayer-workers:nthlayer-workers gate --service --tier --commit-sha --core-url --max-evidence-age --allow-missing-evidence
---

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
| `--max-evidence-age` | How old a reading may be, in seconds, and still count. Default 180, three collect intervals. Raise it if `serve` runs with a longer `--collect-interval`. |
| `--allow-missing-evidence` | With no fresh reading, warn and exit `0` instead of exiting `1`. The decision records that you used it. |

If core runs with a tokens file, put a `writer` token in `NTHLAYER_CORE_TOKEN`: the gate reads from core and records its decision there.

It prints a JSON result. For [`checkout-api`](../examples/checkout-api.yaml), a critical service, with its two SLOs at 100% and 88% of budget consumed (nthlayer-workers 9.1.0 against nthlayer-core 5.7.0):

```json
{
  "service": "checkout-api",
  "tier": "critical",
  "decision": "BLOCKED",
  "budget_remaining_pct": 0.0,
  "worst_slo": "checkout-availability",
  "stale_slos": [],
  "message": "Error budget critical: 0.0% remaining (blocking threshold: 10.0%) (SLO checkout-availability, the most spent of 2)",
  "recommendations": [
    "Budget below blocking threshold (10.0%)",
    "Investigate ongoing issues before deploying",
    "Consider waiting for budget recovery"
  ]
}
```

The exit code was `2`. The same readings with `--tier standard`, which has no blocking threshold, gave `WARNING` and exit `0`, with the warning repeated on stderr:

```
WARNING: Error budget low: 0.0% remaining (warning threshold: 20.0%) (SLO checkout-availability, the most spent of 2)
```

## How it decides

The gate takes the newest `slo_status` reading of each SLO and drops any older than `--max-evidence-age`. Of the rest, the SLO that has spent the most budget decides, and `worst_slo` names it. One exhausted SLO is enough to block, however healthy the others are.

Then, against the tier's thresholds:

| Tier | Warn at or below | Block at or below |
|---|---|---|
| `critical` | 20% | 10% |
| `high` | 20% | 5% |
| `standard` | 20% | never |
| `low` | 30% | never |

`tier-1`, `tier-2` and `tier-3` read as `critical`, `standard` and `low`. Any other tier is an error: the gate names the known ones and exits `1`.

| Decision | When | Exit |
|---|---|---|
| `APPROVED` | Every SLO has a fresh reading, and the most spent has more than the warning threshold left. | 0 |
| `WARNING` | The most spent is at or below the warning threshold. Also when some SLOs' readings are stale (`stale_slos` names them), or when readings are fresh but none carries a budget. | 0 |
| `BLOCKED` | The most spent is at or below the blocking threshold. | 2 |
| `COULD_NOT_EVALUATE` | No fresh reading for the service: observe is not running, or never collected it. | 1 |
| (error) | Core unreachable, no manifest for the service or no tier in it when `--tier` is not given, an unknown tier, or the assessments could not be read. | 1 |

So the gate fails closed: without evidence it does not say deploy. With no readings at all:

```json
{
  "service": "checkout-api",
  "decision": "COULD_NOT_EVALUATE",
  "message": "No SLO readings for checkout-api",
  "stale_slos": [],
  "recommendations": [
    "Check that nthlayer-workers serve is running and collecting this service's SLOs, and that the service name matches its manifest",
    "--allow-missing-evidence deploys with a warning instead"
  ]
}
```

Before nthlayer-workers 6.0.0 this case was approved, and the budget was an average across SLOs. If your pipeline was written for an older version, read [upgrading to 6.0](https://github.com/rsionnach/nthlayer-workers/blob/main/docs/upgrading-6.0.md).

Each decision is also posted to core as a `deploy_gate` assessment, with the thresholds, reasons, commit SHA and the ids of the readings it fetched. A run that exits `1` posts nothing, since it decided nothing.

## Not supported

Earlier versions of this page described a `kind: DeploymentGate` resource with custom thresholds, time-of-day conditions, team exceptions and blast-radius weighting, and an `nthlayer check-deploy` command. None of these is reachable today: `nthlayer` is nthlayer-generate's CLI and has no `check-deploy`; nthlayer-common has a `GatePolicy` model and the evaluator accepts one, but `nthlayer-workers gate` never passes it, so only the tier defaults apply.

For wiring the gate into a pipeline, see [CI/CD](../integrations/cicd.md). For the thresholds and other per-tier defaults, see [Service tiers](tiers.md).

## Sources

- nthlayer-workers 9.1.0: `src/nthlayer_workers/cli.py` (`gate` flags; `_run_gate`, exit codes; `_gate_async`, tier from the manifest, output, `deploy_gate` assessment)
- nthlayer-workers 9.1.0: `src/nthlayer_workers/observe/gate/evaluator.py` (`check_deploy`: stale and missing readings; `_decide`: the most spent SLO; `resolve_tier`), `gate_defaults.py` (180 seconds), `docs/upgrading-6.0.md`
- nthlayer-workers: `src/nthlayer_workers/observe/store.py` (`query` newest first), `src/nthlayer_workers/observe/worker.py:39-50` (collect module), `src/nthlayer_workers/observe/slo/collector.py:95-117` (judgment SLOs not evaluable), `:355-376` (`slo_status` data)
- nthlayer-common 6.7.0: `src/nthlayer_common/tiers.py` (`TIER_CONFIGS`), `src/nthlayer_common/gate_models.py` (`GatePolicy`, unused by the CLI)
- nthlayer-core: `src/nthlayer_core/catalogue.py:131-136` (`tier` in the manifest response)
- Output: published nthlayer-workers 9.1.0 `gate` run against published nthlayer-core 5.7.0 serving `docs-site/examples/checkout-api.yaml`, with no readings, a 20 minute old reading, and fresh `slo_status` readings posted by hand, run 2026-12-30

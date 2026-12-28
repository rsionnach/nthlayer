# nthlayer simulate

`nthlayer simulate` (nthlayer-generate) runs a Monte Carlo simulation of a service's availability over a horizon (90 days by default) and reports the probability that it meets its availability SLO. It can also compare what-if changes, such as making a dependency redundant.

Read the results with two facts in mind:

- **Each service is modeled from its own target.** Its outages are random, with a mean repair time of 1 hour and a mean time between failures chosen so that the long-run availability equals the SLO target. A service simulated alone therefore averages exactly its target, and its P(meeting SLA) lands near 60%, which is exit code 1. The number becomes informative when dependencies are loaded.
- **A dependency counts only if its manifest is loaded**, with `--manifests-dir`. `expected_availability` on a dependency is not read.

## What it reads from a v2 manifest

- **Exactly one availability SLO**, found by kind, not name. Judgment SLOs are never used. If a manifest has several availability SLOs, the one named `availability` is used; with several and none so named, the command refuses. A target of 100% is refused. See [SLOs](../concepts/slos.md).
- **`spec.dependencies[].service`**, the name each dependency resolves to.
- **Criticality.** The simulator treats a critical dependency's outage as an outage of the caller, and a non-critical one's as 1% of its downtime. v2 has no criticality field (opensrm-fyo4 covers the related `type` gap), so every v2 dependency is non-critical.

## Usage

```console
$ nthlayer simulate --help
usage: nthlayer simulate [-h] [--manifests-dir MANIFESTS_DIR] [--ref-root DIR]
                         [--runs NUM_RUNS] [--horizon HORIZON_DAYS]
                         [--seed SEED] [--what-if WHAT_IF]
                         [--format {table,json}] [--min-p-sla MIN_P_SLA]
                         [--demo]
                         manifest_file

positional arguments:
  manifest_file         Path to the primary service manifest YAML file

options:
  -h, --help            show this help message and exit
  --manifests-dir MANIFESTS_DIR
                        Directory containing additional manifest files for
                        dependencies
  --ref-root DIR        Load root: a v2 manifest inside DIR may $ref any file
                        inside DIR (default: the manifest's directory)
  --runs, -n NUM_RUNS   Number of Monte Carlo iterations (default: 10000)
  --horizon HORIZON_DAYS
                        Simulation horizon in days (default: 90)
  --seed SEED           Random seed for reproducibility
  --what-if WHAT_IF     What-if scenario (e.g., redundant:payment-api). Can be
                        repeated
  --format, -f {table,json}
                        Output format (default: table)
  --min-p-sla MIN_P_SLA
                        Minimum P(meeting SLA) threshold for pass/fail exit
                        code
  --demo                Show demo output with sample data
```

`--demo` prints canned sample output and ignores the manifest, though argparse still requires a `manifest_file` argument.

## Example

```console
$ nthlayer simulate checkout-api.yaml --seed 42
╭────────────────────────────────────────────────────────────────────────╮
│ SLA Simulation: checkout-api                                           │
│ 10,000 runs, 90-day horizon                                            │
╰────────────────────────────────────────────────────────────────────────╯

  Target SLA:     99.95% availability
  P(meeting SLA): 59.5%

  Weakest link:   checkout-api (contributes 100% of downtime)

  Error budget left at day 90:
    Median run:             25%
    p75 / p95 of runs (higher is more left): 100% / 100%

                          Per-Service Results
┏━━━━━━━━━━━━━━┳━━━━━━━━┳━━━━━━━━┳━━━━━━━━━━━┳━━━━━━━━━━━┳━━━━━━━━━━━━┓
┃ Service      ┃ Target ┃ P(SLA) ┃ Avail p50 ┃ Avail p99 ┃ Downtime % ┃
┡━━━━━━━━━━━━━━╇━━━━━━━━╇━━━━━━━━╇━━━━━━━━━━━╇━━━━━━━━━━━╇━━━━━━━━━━━━┩
│ checkout-api │ 99.95% │  59.5% │   99.962% │  100.000% │     100.0% │
└──────────────┴────────┴────────┴───────────┴───────────┴────────────┘
$ echo $?
1
```

"Error budget left" is the share of the target's budget unspent at the end of the horizon: half the runs end with 25% or less.

The same run as JSON:

```console
$ nthlayer simulate checkout-api.yaml --seed 42 --format json
{
  "target_service": "checkout-api",
  "target_sla": 0.9995,
  "horizon_days": 90,
  "num_runs": 10000,
  "p_meeting_sla": 0.5945,
  "services": {
    "checkout-api": {
      "name": "checkout-api",
      "target": 0.9995,
      "p_meeting_sla": 0.5945,
      "availability_p50": 0.999624,
      ...
    }
  },
  "weakest_link": "checkout-api",
  "weakest_link_contribution": 1.0,
  "error_budget_forecast": {
    "p50": 0.248773,
    "p75": 1.0,
    "p95": 1.0
  },
  "what_if_results": [],
  "exit_code": 1
}
```

`error_budget_forecast` holds the same figures as fractions: the budget left at each percentile of the runs. Below zero means overspent.

## What-if scenarios

| Scenario | Effect |
|---|---|
| `redundant:<service>` | Two active instances: failure probability squared |
| `improve:<service>:availability:<value>` | Re-model the service at a new target, e.g. `0.9999` |
| `remove:<service>` | Drop every dependency edge to the service |
| `degrade:<service>:<factor>` | Make the dependency non-critical with that degradation factor |

Each scenario is rerun with the same seed and reported as a before and after. A scenario must name a service that is being simulated. Without `payment-service`'s manifest loaded, `redundant:payment-service` changes nothing:

```console
$ nthlayer simulate checkout-api.yaml --seed 42 --what-if redundant:payment-service
...
What-if scenarios:
  redundant:payment-service            P(SLA) 59.5% → 59.5%  (0.0%  ← reduces reliability)
```

An unknown scenario prints an error and the run continues, with the exit code unchanged.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | P(meeting SLA) is 0.80 or more |
| 1 | P(meeting SLA) is at least 0.50 and below 0.80 |
| 2 | P(meeting SLA) is below 0.50, or the manifest could not be loaded or simulated |

With `--min-p-sla X`, a completed run exits 0 if P(meeting SLA) is at least X and 1 otherwise.

## Limits

- **`--manifests-dir` loads every manifest in the directory**, not only the service's dependencies. The report is about the file you passed, but an unrelated service in the directory still appears in the table and can be named the weakest link: with `--manifests-dir examples/`, `simulate checkout-api.yaml` names `refund-approver`. Point it at a directory holding only the service's dependencies.
- Every v2 dependency is simulated as non-critical, and only when its manifest is loaded.
- Mean repair time is fixed at 1 hour; there is no flag for it.

## Sources

- nthlayer-generate: `src/nthlayer_generate/cli/simulate.py:30-154` (flow, target is the named manifest, `--demo`, what-if errors, `--min-p-sla`), `:295-356` (flags)
- nthlayer-generate: `src/nthlayer_generate/simulate/graph.py:25-66` (availability SLO selection), `:69-100` (fixed 1 h repair time, dependency edges, `critical`)
- nthlayer-generate: `src/nthlayer_generate/simulate/models.py:220-247` (MTBF from target), `:65-72` (degradation factor 0.99)
- nthlayer-generate: `src/nthlayer_generate/simulate/engine.py:296-327` (critical and non-critical dependencies), `:375-413` (forecast is a remaining fraction), `:495-500` (exit codes), `:556-562` (target service)
- nthlayer-generate: `src/nthlayer_generate/simulate/output.py:12-28` (target and budget figures), `:69-78` (budget left)
- nthlayer-generate: `src/nthlayer_generate/simulate/what_if.py:15-80`
- nthlayer-common: `src/nthlayer_common/manifest/parser/v2.py:1338-1348` in 6.6.0 (`criticality` refused)
- Real output: `nthlayer simulate`, nthlayer-generate 7.2.3, run 2026-12-28, against `docs-site/examples/`

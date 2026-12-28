# nthlayer alerts

`nthlayer alerts` (nthlayer-generate) works out which error-budget alert rules apply to a service and checks them against a budget. It has three subcommands:

| Subcommand | What it does |
|---|---|
| `show` | Lists the effective rules for a manifest |
| `test` | Pretends a share of each SLO's budget is spent and shows which rules would fire |
| `evaluate` | Meant to check the rules against real budgets; today it always exits 2, see below |

These are build-time checks on one manifest. They do not write rule files (that is [generate-alerts](generate-alerts.md) and [apply](apply.md)) and they do not alert at run time (that is the measure module in [nthlayer-workers](../runtime/workers.md)).

**`alerts evaluate` cannot evaluate anything yet.** generate does not read live budgets, so it reports every service as `not evaluated` and exits 2. For a deploy gate against real budgets, see [Deployment gates](../concepts/deployment-gates.md); to see what a given burn would fire, use `alerts test`.

## Where the rules come from

A v2 manifest has no `alerting` block, so the rules are the tier defaults, one set per SLO with an error budget. From `TIER_DEFAULT_RULES`:

| Tier | `budget-warning` | `budget-critical` | `burn-rate-warning` | `budget-exhaustion` |
|---|---|---|---|---|
| `critical` | 50% spent | 75% spent | 2x | under 12 h left |
| `high` | 65% spent | 85% spent | 3x | under 6 h left |
| `standard` | 80% spent | 95% spent | 5x | none |
| `low` | none | 95% spent | none | none |

`budget-critical` and `budget-exhaustion` are critical; the others are warnings. A burn rate is a multiple of the rate that would spend the budget exactly over the window. `budget-exhaustion` projects hours left at the current burn rate and fires only when the burn rate is above 1x. Tiers are explained in [Service tiers](../concepts/tiers.md).

## Usage

```console
$ nthlayer alerts --help
usage: nthlayer alerts [-h] {evaluate,show,test} ...

Run alert evaluation against service specs. Exit codes: 0=healthy, 1=warning,
2=critical or not evaluated.
...
$ nthlayer alerts show --help
usage: nthlayer alerts show [-h] [--ref-root DIR] [--format {table,json,yaml}]
                            service_file
...
$ nthlayer alerts test --help
usage: nthlayer alerts test [-h] [--ref-root DIR]
                            [--simulate-burn SIMULATE_BURN]
                            service_file
...
  --simulate-burn SIMULATE_BURN
                        Percentage of budget consumed to simulate (default:
                        80)
...
$ nthlayer alerts evaluate --help
usage: nthlayer alerts evaluate [-h] [--format {table,json}] [--path PATH]
                                [--ref-root DIR]
                                [service_file]
...
  --path PATH           Evaluate all manifests in directory
```

`--prometheus-url`, `--no-notify` and `--dry-run`, which had no effect, are gone. Notifications are not sent from here, so the "Notifications" column is always 0.

## Examples

`show` lists four rules for each of `checkout-api`'s two SLOs:

```console
$ nthlayer alerts show checkout-api.yaml
...
Tier: critical | Rules: 8

┏━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━┳━━━━━━━━━━┳━━━━━━━━━┓
┃ Name              ┃ Type              ┃ SLO                   ┃ Threshold ┃ Severity ┃ Enabled ┃
┡━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━╇━━━━━━━━━━╇━━━━━━━━━┩
│ budget-warning    │ budget_threshold  │ checkout-availability │       0.5 │ warning  │ yes     │
│ budget-warning    │ budget_threshold  │ checkout-latency-p99  │       0.5 │ warning  │ yes     │
│ budget-critical   │ budget_threshold  │ checkout-availability │      0.75 │ critical │ yes     │
...
│ budget-exhaustion │ budget_exhaustion │ checkout-latency-p99  │      12.0 │ critical │ yes     │
└───────────────────┴───────────────────┴───────────────────────┴───────────┴──────────┴─────────┘
```

`--format json` and `--format yaml` print the same rows as a list of `name`, `type`, `slo`, `threshold`, `severity` and `enabled`.

`test` at the default 80% fires both budget thresholds for each SLO. The simulated burn rate is the percentage divided by 50 (1.6x here), so the burn-rate rule stays quiet until `--simulate-burn 100`:

```console
$ nthlayer alerts test checkout-api.yaml
...
Simulated burn: 80.0%

┏━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┳━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓
┃ Rule                                        ┃ SLO                                ┃ Severity ┃ Message                          ┃
┡━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━╇━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┩
│ checkout-api-checkout-availability-budget-… │ checkout-api-checkout-availability │ WARNING  │ Error Budget Alert: checkout-api │
│ checkout-api-checkout-availability-budget-… │ checkout-api-checkout-availability │ CRITICAL │ Error Budget Alert: checkout-api │
│ checkout-api-checkout-latency-p99-budget-w… │ checkout-api-checkout-latency-p99  │ WARNING  │ Error Budget Alert: checkout-api │
│ checkout-api-checkout-latency-p99-budget-c… │ checkout-api-checkout-latency-p99  │ CRITICAL │ Error Budget Alert: checkout-api │
└─────────────────────────────────────────────┴────────────────────────────────────┴──────────┴──────────────────────────────────┘
$ echo $?
2
```

`evaluate --path` over the examples directory:

```console
$ nthlayer alerts evaluate --path examples/
...
┏━━━━━━━━━━━━━━━━━┳━━━━━━┳━━━━━━━┳━━━━━━━━┳━━━━━━━━━━━━━━━┳━━━━━━━━━┓
┃ Service         ┃ SLOs ┃ Rules ┃ Alerts ┃ Notifications ┃ Status  ┃
┡━━━━━━━━━━━━━━━━━╇━━━━━━╇━━━━━━━╇━━━━━━━━╇━━━━━━━━━━━━━━━╇━━━━━━━━━┩
│ checkout-api    │    0 │     8 │      0 │             0 │ HEALTHY │
│ refund-approver │    0 │     8 │      0 │             0 │ HEALTHY │
└─────────────────┴──────┴───────┴────────┴───────────────┴─────────┘

Errors:
  checkout-api: not evaluated: no SLI measurements were given (generate does not read live budgets)
  refund-approver: not evaluated: no SLI measurements were given (generate does not read live
budgets)

$ echo $?
2
```

The Status column still says `HEALTHY`. Go by the errors and the exit code.

`evaluate --format json` prints one object per service with `service`, `budgets_evaluated`, `rules_evaluated`, `alerts_triggered`, `notifications_sent`, `explanations`, `events`, `errors` and `budgets`.

## Judgment SLOs

All three subcommands leave judgment SLOs out: a judgment SLO's target bounds a decision rate, not an error budget. `refund-approver.yaml` has four SLOs, two of them judgment SLOs, so `show` lists 8 rules. Judgment SLOs are measured at run time by workers; see [Judgment SLOs](../concepts/judgment-slos.md).

## Exit codes

| Code | When |
|---|---|
| 0 | `show` printed; `test`: no rule would fire |
| 1 | `test`: a warning rule would fire, and no critical one |
| 2 | `test`: a critical rule would fire; `evaluate`: always, as nothing is evaluated; any of them: the manifest does not load |

`evaluate --path` also exits 2 when the path is not a directory or a manifest in it fails to load.

## Limits

- `evaluate` never reads live budgets, so it always exits 2, with `HEALTHY` in the Status column.

## Sources

- nthlayer-generate 7.2.3: `src/nthlayer_generate/cli/alerts.py:34-67` (evaluate), `:70-104` (show), `:107-162` (test), `:183-226` (`--path`), `:229-266` (table, errors), `:298-312` (exit codes), `:320-368` (flags)
- nthlayer-generate: `src/nthlayer_generate/slos/pipeline.py:84-106` (which SLOs get rules; judgment SLOs left out), `:126` (notifications off), `:161-169` (not evaluated), `:172-193`, `:240-270` (simulated budget, burn rate = percent / 50)
- nthlayer-generate: `src/nthlayer_generate/specs/alerting.py:74`, `:89-110` (tier defaults), `:113-161`, `:178-186`
- nthlayer-generate: `src/nthlayer_generate/slos/alerts.py:110-275` (what each rule type compares)
- Real output: `nthlayer alerts show|test|evaluate`, nthlayer-generate 7.2.3, run 2026-12-28, against `docs-site/examples/`, and `evaluate --path` on a missing directory

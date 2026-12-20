# nthlayer alerts

`nthlayer alerts` (nthlayer-generate) works out which error-budget alert rules apply to a service and checks them against a budget. It has three subcommands:

| Subcommand | What it does |
|---|---|
| `show` | Lists the effective rules for a manifest |
| `test` | Pretends a share of each SLO's budget is spent and shows which rules would fire |
| `evaluate` | Meant to check the rules against real budgets; see the limit below |

These are build-time checks on one manifest. They do not write rule files (that is [generate-alerts](generate-alerts.md) and [apply](apply.md)) and they do not alert at run time (that is the measure module in [nthlayer-workers](../runtime/workers.md)).

**`alerts evaluate` does not read Prometheus in 5.0.14** (opensrm-zpc2). It accepts `--prometheus-url` and `NTHLAYER_PROMETHEUS_URL`, but never queries them. With no measurements every budget is 0% spent, so every service reports `HEALTHY` and the command exits 0. Do not use it as a CI gate. For a deploy gate against real budgets, see [Deployment gates](../concepts/deployment-gates.md).

## Where the rules come from

A v2 manifest has no `alerting` block, so the rules are the tier defaults, one set per classical SLO. From `TIER_DEFAULT_RULES`:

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
2=critical.
...
$ nthlayer alerts show --help
usage: nthlayer alerts show [-h] [--format {table,json,yaml}] service_file
...
$ nthlayer alerts test --help
usage: nthlayer alerts test [-h] [--prometheus-url PROMETHEUS_URL]
                            [--simulate-burn SIMULATE_BURN] [--no-notify]
                            service_file
...
  --simulate-burn SIMULATE_BURN
                        Percentage of budget consumed to simulate (default:
                        80)
...
$ nthlayer alerts evaluate --help
usage: nthlayer alerts evaluate [-h] [--prometheus-url PROMETHEUS_URL]
                                [--dry-run] [--no-notify]
                                [--format {table,json}] [--path PATH]
                                [service_file]
...
  --path PATH           Evaluate all manifests in directory
```

Three flags have no effect in 5.0.14: `--prometheus-url` (on `test` and `evaluate`), `--no-notify` and `--dry-run`. Notifications were removed from this pipeline, so the "Notifications" column is always 0.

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

`evaluate --path` over the examples directory, showing the limit above:

```console
$ nthlayer alerts evaluate --path examples/
...
┏━━━━━━━━━━━━━━━━━┳━━━━━━┳━━━━━━━┳━━━━━━━━┳━━━━━━━━━━━━━━━┳━━━━━━━━━┓
┃ Service         ┃ SLOs ┃ Rules ┃ Alerts ┃ Notifications ┃ Status  ┃
┡━━━━━━━━━━━━━━━━━╇━━━━━━╇━━━━━━━╇━━━━━━━━╇━━━━━━━━━━━━━━━╇━━━━━━━━━┩
│ checkout-api    │    2 │     8 │      0 │             0 │ HEALTHY │
│ refund-approver │    2 │     8 │      0 │             0 │ HEALTHY │
└─────────────────┴──────┴───────┴────────┴───────────────┴─────────┘
```

`evaluate --format json` prints one object per service with `service`, `budgets_evaluated`, `rules_evaluated`, `alerts_triggered`, `notifications_sent`, `explanations`, `events`, `errors` and `budgets`.

## Judgment SLOs

`evaluate` and `test` leave judgment SLOs out: a judgment SLO's target bounds a decision rate, not an error budget. `show` does not leave them out. For `refund-approver.yaml`, `show` lists 16 rules (four SLOs) while `evaluate` counts 2 SLOs and 8 rules. Judgment SLOs are measured at run time by workers; see [Judgment SLOs](../concepts/judgment-slos.md).

## Exit codes

From the worst severity across all services: 0 healthy, 1 a warning rule fired, 2 a critical rule fired. `show` always exits 0. Because `evaluate` never reads real budgets, in practice only `test` returns 1 or 2.

## Limits

- `evaluate` never queries Prometheus and always reports healthy. Filed as opensrm-zpc2.
- `--prometheus-url`, `--no-notify` and `--dry-run` are accepted and ignored.
- `evaluate --path` reports a file that fails to load as `HEALTHY` and exits 0, and a path that does not exist also exits 0 (opensrm-tdxn).
- `show` lists rules for judgment SLOs that `evaluate` and `test` never check.

## Sources

- nthlayer-generate: `src/nthlayer_generate/cli/alerts.py:38-71` (evaluate), `:74-105` (show, all SLOs), `:108-166` (test), `:174-211` (`--path`), `:283-291` (exit codes), `:299-361` (flags)
- nthlayer-generate: `src/nthlayer_generate/slos/pipeline.py:88-97` (`prometheus_url` stored, never read; notifications off), `:117-131` (judgment SLOs left out), `:144-165`, `:212-242` (simulated budget, burn rate = percent / 50)
- nthlayer-generate: `src/nthlayer_generate/slos/calculator.py:21-55` (no measurements, nothing burned)
- nthlayer-generate: `src/nthlayer_generate/specs/alerting.py:74`, `:89-110` (tier defaults), `:113-161`, `:178-186`
- nthlayer-generate: `src/nthlayer_generate/slos/alerts.py:110-275` (what each rule type compares)
- Real output: `nthlayer alerts show|test|evaluate` 5.0.14 against `docs-site/examples/`

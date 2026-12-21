# Commands overview

NthLayer's commands come from several packages. `nthlayer` (also installed as `nthlayer-generate`) is the CLI of nthlayer-generate, the compiler: it reads manifests and writes files, and needs no running services. The runtime has its own commands, one per package. Every flag of every command is in the [CLI reference](../reference/cli.md).

Commands below are from nthlayer-generate 5.0.14, nthlayer-core 4.6.1, nthlayer-workers 5.7.1, nthlayer-bench 1.12.1 and nthlayer-override-adapter 0.4.2. **Legacy only** marks a command that works only on the pre-v1 flat format (top-level `service:` and `resources:`); **demo only** marks one that has no real data source.

## nthlayer (nthlayer-generate)

### Main

| Command | What it does | |
|---|---|---|
| [`nthlayer setup`](setup.md) | Interactive wizard that writes `~/.nthlayer/config.yaml` and tests the connections in it | |
| [`nthlayer init`](init.md) | Writes a starter service file | **Legacy only**: writes the flat format, not v2 (opensrm-riz4) |
| [`nthlayer plan`](apply.md) | Shows what `apply` would generate, without writing | |
| [`nthlayer apply`](apply.md) | Compiles one manifest into every output: Sloth spec, recording rules, alerts, dashboard, Backstage entity | |
| [`nthlayer migrate-manifest`](migrate.md#nthlayer-migrate-manifest) | Converts an srm/v1 manifest to v2 | |
| [`nthlayer migrate`](migrate.md#nthlayer-migrate-legacy-to-v1) | Converts the flat format to srm/v1, which is deprecated | **Legacy only** (opensrm-h2zs) |
| [`nthlayer generate-slo`](generate-slo.md) | Writes the Sloth spec for the classical SLOs | |
| [`nthlayer generate-alerts`](generate-alerts.md) | Writes the Prometheus alert rules (`alerts.yaml`) | |
| [`nthlayer generate-dashboard`](generate-dashboard.md) | Writes the Grafana dashboard | |
| [`nthlayer generate-recording-rules`](generate-recording-rules.md) | Writes the Prometheus recording rules | |
| [`nthlayer generate-loki-alerts`](generate-loki-alerts.md) | Writes LogQL alert rules for the Loki ruler | |

Which technology templates a manifest can select: [Technology templates](../integrations/technologies.md).

### Validation

| Command | What it does | |
|---|---|---|
| [`nthlayer validate`](../validate/index.md) | Checks that the manifest loads and its contracts hold | |
| [`nthlayer validate-spec`](validate-spec.md) | Checks the manifest against OPA/Rego policies | **Legacy only**: a directory of v2 manifests passes with nothing checked (opensrm-0rnn) |
| [`nthlayer validate-metadata`](validate-metadata.md) | Checks alert rules' labels, annotations and runbook URLs | |
| [`nthlayer validate-slo`](validate-slo.md) | Asks Prometheus whether each SLO's metrics exist | |
| [`nthlayer lint`](../validate/linting.md) | Runs pint over generated alert rules | |

### More commands

| Command | What it does | |
|---|---|---|
| [`nthlayer simulate`](simulate.md) | Monte Carlo simulation of availability against the SLO | |
| [`nthlayer alerts`](alerts.md) | Works out which budget alerts apply and tests them against a burn | |
| [`nthlayer recommend-metrics`](recommend-metrics.md) | Lists the metrics a service of its type should expose | |
| [`nthlayer ownership`](ownership.md) | Shows who owns a service, from the manifest and CODEOWNERS | |
| [`nthlayer identity`](identity.md) | Resolves and normalizes service names | **Demo only**, apart from `normalize` |
| [`nthlayer list-environments`, `diff-envs`, `validate-env`](environments.md) | Lists, compares and checks environment overlays | **Legacy only**: overlays are not applied to v2 |
| [`nthlayer slo`](slo.md) | Prints a manifest's SLOs and budgets; `collect` queries Prometheus | |
| [`nthlayer config`](config.md) | Shows and edits the file `setup` writes; `nthlayer secrets` stores its secrets | |

### Commands without a page

These are in the parser and listed with their flags in the [CLI reference](../reference/cli.md#nthlayer-generate-5014-nthlayer).

| Command | What it does | |
|---|---|---|
| `nthlayer generate-backstage` | Writes a Backstage entity JSON (also written by `apply`) | |
| `nthlayer generate-docs` | Writes a service README from the manifest | |
| `nthlayer setup-pagerduty` | Sets up PagerDuty for a service | |
| `nthlayer topology export` | Exports the dependency graph as JSON, Mermaid or DOT; needs Prometheus or `--demo` | |
| `nthlayer list-templates` | Lists `init` templates | Prints none: the wheel ships no templates (opensrm-ekx5) |
| `nthlayer list-services`, `list-teams`, `reconcile-team`, `reconcile-service` | Print sample services and teams | **Demo only**: need `tests/fixtures/demo_data.yaml` from the source tree; exit 1 elsewhere |
| `nthlayer grafana` | Creates a demo folder, dashboard and datasource in Grafana | **Demo only** |
| `nthlayer prometheus-alerts` | Shows the alert templates for a technology | Fails in 5.0.14 (`FileNotFoundError`) |

## Runtime commands

| Command | Package | What it does |
|---|---|---|
| [`nthlayer-core serve`](../runtime/core.md) | nthlayer-core | Tier 1: the HTTP API and the only process that opens the verdict store |
| [`nthlayer-workers serve`](../runtime/workers.md) | nthlayer-workers | Tier 2: runs the observe, measure, correlate, respond and learn modules on timers, through core |
| [`nthlayer-workers gate`](../protect/index.md#the-gate-nthlayer-workers-gate) | nthlayer-workers | The deployment gate: decides from the budget assessments in core and exits 0, 1 or 2 |
| [`nthlayer-learn`](../runtime/workers.md#nthlayer-learn) | nthlayer-workers | Queries a verdict store file: accuracy, verdict lists, retrospectives, recommendations |
| [`python -m nthlayer_workers.observe`](../protect/index.md#the-observe-commands) | nthlayer-workers | One-shot observe commands (drift, verify, portfolio and others); no console script, and they do not talk to core (opensrm-dhd5) |
| [`nthlayer-bench`](../runtime/bench.md) | nthlayer-bench | Tier 3: the operator terminal UI |
| [`nthlayer-override-adapter serve`](../runtime/override-adapter.md) | nthlayer-override-adapter | Sidecar that takes overrides from other tools and binds them to verdicts |

## Sources

- Command lists and descriptions: the parsers of the published packages, as rendered in the [CLI reference](../reference/cli.md) (nthlayer-generate `src/nthlayer_generate/demo.py:425-855` at v5.0.14; nthlayer-core `src/nthlayer_core/cli.py:8-19`; nthlayer-workers `src/nthlayer_workers/cli.py:26-89`, `src/nthlayer_workers/learn/cli.py:515-545`, `src/nthlayer_workers/observe/cli.py:601-737`; nthlayer-bench `src/nthlayer_bench/cli.py:45-61`; nthlayer-override-adapter `src/nthlayer_override_adapter/cli.py:24-37`).
- Legacy-only and demo-only flags: the linked pages ([init](init.md), [migrate](migrate.md), [validate-spec](validate-spec.md), [identity](identity.md), [environments](environments.md)).
- Commands without a page: nthlayer-generate `src/nthlayer_generate/demo.py:77-84`, `:100-172`, `:235-262` (demo data), `:298-345`, `:384-400` (`grafana`), `:350-370` (`prometheus-alerts`), `:983-1018` (`generate-backstage`, `generate-docs`) at v5.0.14; runs of `list-services`, `list-teams`, `reconcile-team`, `reconcile-service`, `prometheus-alerts`, `topology export` and `list-templates` with nthlayer-generate 5.0.14 (`list-templates`: [init](init.md#limits)).

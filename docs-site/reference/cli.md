# CLI reference

Every console script the published NthLayer packages install, with every subcommand and flag. This page is a lookup table: each command links to the page that explains it, and to that page's exit codes where it documents them.

`nthlayer` is nthlayer-generate's CLI only. The runtime has its own commands, one per package. `pip install nthlayer` (the meta-package) installs the four tiers' scripts but not the override adapter's; see [Installation](../getting-started/installation.md). nthlayer-common installs no script.

The tables below were generated from each command's argparse parser in the published packages (the parsers behind `--help`), so they list exactly what `--help` lists. Versions: nthlayer-generate 7.2.3, nthlayer-core 5.8.0, nthlayer-workers 9.5.0, nthlayer-bench 1.19.2, nthlayer-override-adapter 0.4.2.

| Package | Console script | Commands |
|---|---|---|
| nthlayer-generate 7.2.3 | `nthlayer` | `plan`, `apply`, `generate-slo`, `generate-alerts`, `generate-backstage`, `generate-docs`, `validate`, `lint`, `setup-pagerduty`, `init`, `list-templates`, `list-environments`, `diff-envs`, `validate-env`, `generate-dashboard`, `generate-recording-rules`, `config`, `secrets`, `list-services`, `list-teams`, `reconcile-team`, `reconcile-service`, `grafana`, `prometheus-alerts`, `slo`, `setup`, `generate-loki-alerts`, `validate-metadata`, `validate-spec`, `topology`, `ownership`, `identity`, `validate-slo`, `recommend-metrics`, `alerts`, `migrate`, `migrate-manifest`, `simulate` |
| nthlayer-core 5.8.0 | `nthlayer-core` | `serve` |
| nthlayer-workers 9.5.0 | `nthlayer-workers` | `serve`, `gate` |
| nthlayer-workers 9.5.0 | `nthlayer-learn` | `accuracy`, `list`, `retrospective`, `recommendations` |
| nthlayer-workers 9.5.0 | `python -m nthlayer_workers.observe` | `collect`, `drift`, `verify`, `discover`, `dependencies`, `blast-radius`, `portfolio`, `scorecard`, `check-deploy`, `explain`, `verify-records` |
| nthlayer-bench 1.19.2 | `nthlayer-bench` | (none) |
| nthlayer-override-adapter 0.4.2 | `nthlayer-override-adapter` | `serve` |

## nthlayer-generate 7.2.3: `nthlayer`

The compiler. Installs two console scripts, `nthlayer` and `nthlayer-generate`, which run the same program (`nthlayer_generate.demo:main`): every command below works under either name. Top-level options: `-V`/`--version` prints the version; with no command it prints a welcome screen.

```
Usage: nthlayer [-h] [-V] command ...
```

| Argument | Description | Default |
|---|---|---|
| `-V, --version` | Show version and exit |  |

### `nthlayer plan`

Preview what resources would be generated (dry-run).

Page: [nthlayer apply and nthlayer plan](../commands/apply.md), [exit codes](../commands/apply.md#exit-codes).

```
usage: nthlayer plan [-h] [--env ENV] [--ref-root DIR]
                     [--format {table,json,sarif,junit,markdown}] [--output OUTPUT] [-v]
                     service_yaml
```

| Argument | Description | Default |
|---|---|---|
| `service_yaml` | Positional. Path to service YAML file |  |
| `--env ENV` | Environment (dev, staging, prod) |  |
| `--ref-root DIR` | Load root: a v2 manifest inside DIR may $ref any file inside DIR (default: the manifest's directory) |  |
| `--format, -f {table,json,sarif,junit,markdown}` | Output format (default: table) | `table` |
| `--output, -o OUTPUT` | Write output to file instead of stdout |  |
| `-v, --verbose` | Show detailed information |  |

### `nthlayer apply`

Generate all resources for a service.

Page: [nthlayer apply and nthlayer plan](../commands/apply.md), [exit codes](../commands/apply.md#exit-codes).

```
usage: nthlayer apply [-h] [--env ENV] [--ref-root DIR] [--output-dir OUTPUT_DIR] [--dry-run]
                      [--skip {slos,recording-rules,backstage,alerts,dashboard,pagerduty} [{slos,recording-rules,backstage,alerts,dashboard,pagerduty} ...]]
                      [--only {slos,recording-rules,backstage,alerts,dashboard,pagerduty} [{slos,recording-rules,backstage,alerts,dashboard,pagerduty} ...]]
                      [-v] [--output {text,json}] [--push-grafana] [--push-ruler] [--lint]
                      [--prometheus-url PROMETHEUS_URL]
                      service_yaml
```

| Argument | Description | Default |
|---|---|---|
| `service_yaml` | Positional. Path to service YAML file |  |
| `--env ENV` | Environment (dev, staging, prod) |  |
| `--ref-root DIR` | Load root: a v2 manifest inside DIR may $ref any file inside DIR (default: the manifest's directory) |  |
| `--output-dir OUTPUT_DIR` | Output directory for generated files |  |
| `--dry-run` | Preview without writing files |  |
| `--skip {slos,recording-rules,backstage,alerts,dashboard,pagerduty} [{slos,recording-rules,backstage,alerts,dashboard,pagerduty} ...]` | Resource types to skip (e.g., alerts pagerduty) |  |
| `--only {slos,recording-rules,backstage,alerts,dashboard,pagerduty} [{slos,recording-rules,backstage,alerts,dashboard,pagerduty} ...]` | Only generate these resource types; one this manifest has nothing for is an error |  |
| `-v, --verbose` | Show detailed progress |  |
| `--output {text,json}` | Output format | `text` |
| `--push-grafana` | Push dashboard to Grafana via API (requires NTHLAYER_GRAFANA_URL) |  |
| `--push-ruler` | Push recording rules and alerts to Mimir/Cortex Ruler API (requires MIMIR_RULER_URL) |  |
| `--lint` | Validate generated alerts with pint (requires pint to be installed) |  |
| `--prometheus-url, -p PROMETHEUS_URL` | Prometheus URL for metric discovery (or set NTHLAYER_PROMETHEUS_URL) |  |

### `nthlayer generate-slo`

Generate SLOs from service definition.

Page: [nthlayer generate-slo](../commands/generate-slo.md), [exit codes](../commands/generate-slo.md#exit-codes).

```
usage: nthlayer generate-slo [-h] [--ref-root DIR] [--output OUTPUT_DIR] [--format {sloth}]
                             [--env ENVIRONMENT] [--auto-env] [--dry-run]
                             service_file
```

| Argument | Description | Default |
|---|---|---|
| `service_file` | Positional. Path to service YAML file |  |
| `--ref-root DIR` | Load root: a v2 manifest inside DIR may $ref any file inside DIR (default: the manifest's directory) |  |
| `--output OUTPUT_DIR` | Output directory | `generated` |
| `--format {sloth}` | Output format (sloth) | `sloth` |
| `--env, --environment ENVIRONMENT` | Environment name (dev, staging, prod) |  |
| `--auto-env` | Auto-detect environment from context (CI/CD env vars) |  |
| `--dry-run` | Preview without writing files |  |

### `nthlayer generate-alerts`

Generate alerts from awesome-prometheus-alerts.

Page: [nthlayer generate-alerts](../commands/generate-alerts.md), [exit codes](../commands/generate-alerts.md#exit-codes).

```
usage: nthlayer generate-alerts [-h] [--ref-root DIR] [--output OUTPUT] [--env ENVIRONMENT]
                                [--auto-env] [--dry-run] [--runbook-url RUNBOOK_URL]
                                [--notification-channel NOTIFICATION_CHANNEL]
                                [--grafana-url GRAFANA_URL]
                                service_file
```

| Argument | Description | Default |
|---|---|---|
| `service_file` | Positional. Path to service YAML file |  |
| `--ref-root DIR` | Load root: a v2 manifest inside DIR may $ref any file inside DIR (default: the manifest's directory) |  |
| `--output, -o OUTPUT` | Output file path (default: generated/alerts/{service}.yaml) |  |
| `--env, --environment ENVIRONMENT` | Environment name (dev, staging, prod) |  |
| `--auto-env` | Auto-detect environment from context (CI/CD env vars) |  |
| `--dry-run` | Preview alerts without writing file |  |
| `--runbook-url RUNBOOK_URL` | Base URL for runbook links |  |
| `--notification-channel NOTIFICATION_CHANNEL` | Notification channel (pagerduty, slack, etc.) |  |
| `--grafana-url GRAFANA_URL` | Base URL for Grafana dashboard links |  |

### `nthlayer generate-backstage`

Generate Backstage entity JSON from service definition.

```
usage: nthlayer generate-backstage [-h] [--ref-root DIR] [--output OUTPUT] [--env ENVIRONMENT]
                                   [--auto-env] [--dry-run] [--prometheus-url PROMETHEUS_URL]
                                   service_file
```

| Argument | Description | Default |
|---|---|---|
| `service_file` | Positional. Path to service YAML file |  |
| `--ref-root DIR` | Load root: a v2 manifest inside DIR may $ref any file inside DIR (default: the manifest's directory) |  |
| `--output, -o OUTPUT` | Output directory (default: generated/{service}/) |  |
| `--env, --environment ENVIRONMENT` | Environment name (dev, staging, prod) |  |
| `--auto-env` | Auto-detect environment from context (CI/CD env vars) |  |
| `--dry-run` | Preview without writing file |  |
| `--prometheus-url, -p PROMETHEUS_URL` | Prometheus URL for live data (optional, not used in static mode) |  |

### `nthlayer generate-docs`

Generate service documentation from reliability manifest.

```
usage: nthlayer generate-docs [-h] [--ref-root DIR] [--output OUTPUT] [--env ENVIRONMENT]
                              [--include-adr] [--include-api] [--dry-run]
                              service_file
```

| Argument | Description | Default |
|---|---|---|
| `service_file` | Positional. Path to service YAML file |  |
| `--ref-root DIR` | Load root: a v2 manifest inside DIR may $ref any file inside DIR (default: the manifest's directory) |  |
| `--output, -o OUTPUT` | Output directory (default: generated/{service}/) |  |
| `--env, --environment ENVIRONMENT` | Environment name (dev, staging, prod) |  |
| `--include-adr` | Generate ADR scaffold |  |
| `--include-api` | Generate API documentation stub |  |
| `--dry-run` | Preview without writing files |  |

### `nthlayer validate`

Validate service definition.

Page: [Validation overview](../validate/index.md), [exit codes](../validate/index.md#exit-codes).

```
usage: nthlayer validate [-h] [--ref-root DIR] [--env ENVIRONMENT] [--auto-env] [--strict]
                         [--registry-dir REGISTRY_DIR] [--policies POLICIES]
                         service_file
```

| Argument | Description | Default |
|---|---|---|
| `service_file` | Positional. Path to service YAML file |  |
| `--ref-root DIR` | Load root: a v2 manifest inside DIR may $ref any file inside DIR (default: the manifest's directory) |  |
| `--env, --environment ENVIRONMENT` | Environment name (dev, staging, prod) |  |
| `--auto-env` | Auto-detect environment from context (CI/CD env vars) |  |
| `--strict` | Treat warnings as errors |  |
| `--registry-dir REGISTRY_DIR` | Directory to scan for contract registry (enables cross-service validation) |  |
| `--policies POLICIES` | Path to policies YAML file for build-time policy evaluation |  |

### `nthlayer lint`

Lint Prometheus alert rules with pint.

Page: [PromQL linting](../validate/linting.md), [exit codes](../validate/index.md#exit-codes).

```
usage: nthlayer lint [-h] [--config CONFIG] [-v] file_path
```

| Argument | Description | Default |
|---|---|---|
| `file_path` | Positional. Path to alerts YAML file or directory |  |
| `--config CONFIG` | Path to .pint.hcl configuration file |  |
| `-v, --verbose` | Show detailed output |  |

### `nthlayer setup-pagerduty`

Setup PagerDuty integration.

```
usage: nthlayer setup-pagerduty [-h] [--ref-root DIR] [--api-key API_KEY] [--env ENVIRONMENT]
                                [--auto-env] [--dry-run]
                                service_file
```

| Argument | Description | Default |
|---|---|---|
| `service_file` | Positional. Path to service YAML file |  |
| `--ref-root DIR` | Load root: a v2 manifest inside DIR may $ref any file inside DIR (default: the manifest's directory) |  |
| `--api-key API_KEY` | PagerDuty API key (or use PAGERDUTY_API_KEY env var) |  |
| `--env, --environment ENVIRONMENT` | Environment name (dev, staging, prod) |  |
| `--auto-env` | Auto-detect environment from context (CI/CD env vars) |  |
| `--dry-run` | Preview without making changes |  |

### `nthlayer init`

Initialize new NthLayer service.

Page: [nthlayer init](../commands/init.md), [exit codes](../commands/init.md#exit-codes).

```
usage: nthlayer init [-h] [--team TEAM] [--template TEMPLATE] [--no-interactive] [service_name]
```

| Argument | Description | Default |
|---|---|---|
| `service_name` | Optional positional. Service name (lowercase-with-hyphens) |  |
| `--team TEAM` | Team name |  |
| `--template TEMPLATE` | Template name (e.g., critical-api) |  |
| `--no-interactive` | Skip every prompt; requires service_name and --team (tier defaults to standard, type to api unless --template supplies them) |  |

### `nthlayer list-templates`

List available service templates.

Page: [nthlayer init](../commands/init.md), [exit codes](../commands/init.md#exit-codes).

```
usage: nthlayer list-templates [-h]
```

No arguments.

### `nthlayer list-environments`

List available environments.

Page: [Environments](../commands/environments.md), [exit codes](../commands/environments.md#exit-codes).

**Note:** Environment overlays apply only to the legacy format.

```
usage: nthlayer list-environments [-h] [--service SERVICE_FILE] [--directory DIRECTORY]
```

| Argument | Description | Default |
|---|---|---|
| `--service SERVICE_FILE` | Service YAML file |  |
| `--directory DIRECTORY` | Directory to search for environments |  |

### `nthlayer diff-envs`

Compare configurations between environments.

Page: [Environments](../commands/environments.md), [exit codes](../commands/environments.md#exit-codes).

**Note:** Environment overlays apply only to the legacy format.

```
usage: nthlayer diff-envs [-h] [--ref-root DIR] [--show-all] service_file env1 env2
```

| Argument | Description | Default |
|---|---|---|
| `service_file` | Positional. Path to service YAML file |  |
| `env1` | Positional. First environment name |  |
| `env2` | Positional. Second environment name |  |
| `--ref-root DIR` | Load root: a v2 manifest inside DIR may $ref any file inside DIR (default: the manifest's directory) |  |
| `--show-all` | Show all fields, not just differences |  |

### `nthlayer validate-env`

Validate an environment configuration.

Page: [Environments](../commands/environments.md), [exit codes](../commands/environments.md#exit-codes).

**Note:** Environment overlays apply only to the legacy format.

```
usage: nthlayer validate-env [-h] [--service SERVICE_FILE] [--ref-root DIR]
                             [--directory DIRECTORY] [--strict]
                             environment
```

| Argument | Description | Default |
|---|---|---|
| `environment` | Positional. Environment name to validate |  |
| `--service SERVICE_FILE` | Service file to test against |  |
| `--ref-root DIR` | Load root: a v2 manifest inside DIR may $ref any file inside DIR (default: the manifest's directory) |  |
| `--directory DIRECTORY` | Directory containing environments |  |
| `--strict` | Treat warnings as errors |  |

### `nthlayer generate-dashboard`

Generate Grafana dashboard from service spec.

Page: [nthlayer generate-dashboard](../commands/generate-dashboard.md), [exit codes](../commands/generate-dashboard.md#exit-codes).

```
usage: nthlayer generate-dashboard [-h] [--ref-root DIR] [--output OUTPUT] [--env ENVIRONMENT]
                                   [--auto-env] [--dry-run] [--prometheus-url PROMETHEUS_URL]
                                   service_file
```

| Argument | Description | Default |
|---|---|---|
| `service_file` | Positional. Path to service YAML file |  |
| `--ref-root DIR` | Load root: a v2 manifest inside DIR may $ref any file inside DIR (default: the manifest's directory) |  |
| `--output, -o OUTPUT` | Output file path (default: generated/dashboards/{service}.json) |  |
| `--env, --environment ENVIRONMENT` | Environment name (dev, staging, prod) |  |
| `--auto-env` | Auto-detect environment from context (CI/CD env vars) |  |
| `--dry-run` | Print dashboard JSON without writing file |  |
| `--prometheus-url, -p PROMETHEUS_URL` | Prometheus URL for metric discovery (or set NTHLAYER_PROMETHEUS_URL) |  |

### `nthlayer generate-recording-rules`

Generate Prometheus recording rules from service spec.

Page: [nthlayer generate-recording-rules](../commands/generate-recording-rules.md), [exit codes](../commands/generate-recording-rules.md#exit-codes).

```
usage: nthlayer generate-recording-rules [-h] [--ref-root DIR] [--output OUTPUT]
                                         [--env ENVIRONMENT] [--auto-env] [--dry-run] [-v]
                                         service_file
```

| Argument | Description | Default |
|---|---|---|
| `service_file` | Positional. Path to service YAML file |  |
| `--ref-root DIR` | Load root: a v2 manifest inside DIR may $ref any file inside DIR (default: the manifest's directory) |  |
| `--output, -o OUTPUT` | Output file path (default: generated/recording-rules/{service}.yaml) |  |
| `--env, --environment ENVIRONMENT` | Environment name (dev, staging, prod) |  |
| `--auto-env` | Auto-detect environment from context (CI/CD env vars) |  |
| `--dry-run` | Print YAML without writing file |  |
| `-v, --verbose` | Log info events, such as an SLO whose error budget is skipped |  |

### `nthlayer config`

Configuration management.

Page: [nthlayer config](../commands/config.md), [exit codes](../commands/config.md#exit-codes).

Subcommands: `show`, `set`, `init`.

#### `nthlayer config show`

Show current configuration.

```
usage: nthlayer config show [-h] [--reveal-secrets]
```

| Argument | Description | Default |
|---|---|---|
| `--reveal-secrets` | Show secret values (redacted by default) |  |

#### `nthlayer config set`

Set a configuration value.

```
usage: nthlayer config set [-h] [--secret] key [value]
```

| Argument | Description | Default |
|---|---|---|
| `key` | Positional. Configuration key (e.g., grafana.profiles.prod.url) |  |
| `value` | Optional positional. Value to set |  |
| `--secret` | Store the value (prompted if not given) as a secret; the key keeps its path |  |

#### `nthlayer config init`

Interactive configuration wizard.

```
usage: nthlayer config init [-h]
```

No arguments.

### `nthlayer secrets`

Secrets management.

Page: [nthlayer config](../commands/config.md#secrets), [exit codes](../commands/config.md#exit-codes).

Subcommands: `list`, `verify`, `set`, `get`, `migrate`.

#### `nthlayer secrets list`

List available secrets.

```
usage: nthlayer secrets list [-h]
```

No arguments.

#### `nthlayer secrets verify`

Verify required secrets exist.

```
usage: nthlayer secrets verify [-h] [--secrets SECRETS [SECRETS ...]]
```

| Argument | Description | Default |
|---|---|---|
| `--secrets SECRETS [SECRETS ...]` | Specific secrets to verify |  |

#### `nthlayer secrets set`

Set a secret.

```
usage: nthlayer secrets set [-h] [--backend BACKEND] path [value]
```

| Argument | Description | Default |
|---|---|---|
| `path` | Positional. Secret path (e.g., grafana/api_key) |  |
| `value` | Optional positional. Secret value (will prompt if not provided) |  |
| `--backend BACKEND` | Backend to use (env, file, vault, aws) |  |

#### `nthlayer secrets get`

Get a secret value.

```
usage: nthlayer secrets get [-h] [--reveal] path
```

| Argument | Description | Default |
|---|---|---|
| `path` | Positional. Secret path |  |
| `--reveal` | Show full value (redacted by default) |  |

#### `nthlayer secrets migrate`

Migrate secrets between backends.

```
usage: nthlayer secrets migrate [-h] [--secrets SECRETS [SECRETS ...]] [--dry-run] source target
```

| Argument | Description | Default |
|---|---|---|
| `source` | Positional. Source backend (env, file, vault, aws, azure, gcp, doppler) |  |
| `target` | Positional. Target backend |  |
| `--secrets SECRETS [SECRETS ...]` | Specific secrets to migrate |  |
| `--dry-run` | Preview without making changes |  |

### `nthlayer list-services`

List available services.

**Note:** Demo only: prints sample data that ships with the package.

```
usage: nthlayer list-services [-h]
```

No arguments.

### `nthlayer list-teams`

List available teams.

**Note:** Demo only, as `list-services`.

```
usage: nthlayer list-teams [-h]
```

No arguments.

### `nthlayer reconcile-team`

Run team reconciliation demo.

**Note:** Demo only, as `list-services`.

```
usage: nthlayer reconcile-team [-h] team_id
```

| Argument | Description | Default |
|---|---|---|
| `team_id` | Positional. |  |

### `nthlayer reconcile-service`

Run service reconciliation demo.

**Note:** Demo only, as `list-services`.

```
usage: nthlayer reconcile-service [-h] service_id
```

| Argument | Description | Default |
|---|---|---|
| `service_id` | Positional. |  |

### `nthlayer grafana`

Run Grafana provider demo.

**Note:** Demo: creates an `nthlayer-demo` folder, dashboard and datasource in the Grafana at `--base-url`. To push a real dashboard, use `apply --push-grafana`.

```
usage: nthlayer grafana [-h] [--base-url BASE_URL] [--token TOKEN] [--org-id ORG_ID]
                        [--timeout TIMEOUT]
```

| Argument | Description | Default |
|---|---|---|
| `--base-url BASE_URL` |  | `http://localhost:8001/grafana` |
| `--token TOKEN` |  |  |
| `--org-id ORG_ID` |  |  |
| `--timeout TIMEOUT` |  | `15.0` |

### `nthlayer prometheus-alerts`

Show Prometheus alert templates.

The bundled templates are listed on [Technology templates](../integrations/technologies.md).

```
usage: nthlayer prometheus-alerts [-h] [--technology TECHNOLOGY] [--limit LIMIT]
```

| Argument | Description | Default |
|---|---|---|
| `--technology TECHNOLOGY` |  | `postgres` |
| `--limit LIMIT` |  | `3` |

### `nthlayer slo`

SLO and error budget commands.

Page: [nthlayer slo](../commands/slo.md), [exit codes](../commands/slo.md#exit-codes).

Subcommands: `show`, `list`, `collect`.

#### `nthlayer slo show`

Show SLO details and budget.

```
usage: nthlayer slo show [-h] [--file FILE] [--ref-root DIR] service
```

| Argument | Description | Default |
|---|---|---|
| `service` | Positional. Service name |  |
| `--file FILE` | Path to service YAML file |  |
| `--ref-root DIR` | Load root: a v2 manifest inside DIR may $ref any file inside DIR (default: the manifest's directory) |  |

#### `nthlayer slo list`

List all SLOs.

```
usage: nthlayer slo list [-h] [--ref-root DIR]
```

| Argument | Description | Default |
|---|---|---|
| `--ref-root DIR` | Load root: a v2 manifest inside DIR may $ref any file inside DIR (default: the manifest's directory) |  |

#### `nthlayer slo collect`

Collect metrics and calculate error budget.

```
usage: nthlayer slo collect [-h] [--file FILE] [--ref-root DIR] [--prometheus-url PROMETHEUS_URL]
                            service
```

| Argument | Description | Default |
|---|---|---|
| `service` | Positional. Service name |  |
| `--file FILE` | Path to service YAML file |  |
| `--ref-root DIR` | Load root: a v2 manifest inside DIR may $ref any file inside DIR (default: the manifest's directory) |  |
| `--prometheus-url PROMETHEUS_URL` | Prometheus server URL (or set NTHLAYER_PROMETHEUS_URL) |  |

### `nthlayer setup`

Interactive first-time setup wizard.

Page: [nthlayer setup](../commands/setup.md), [exit codes](../commands/setup.md#exit-codes).

```
usage: nthlayer setup [-h] [--quick] [--advanced] [--test] [--skip-service]
```

| Argument | Description | Default |
|---|---|---|
| `--quick` | Use simplified setup (default) |  |
| `--advanced` | Use advanced setup with all options |  |
| `--test` | Test connections only |  |
| `--skip-service` | Skip first service creation prompt |  |

### `nthlayer generate-loki-alerts`

Generate Loki LogQL alert rules for a service.

Page: [nthlayer generate-loki-alerts](../commands/generate-loki-alerts.md), [exit codes](../commands/generate-loki-alerts.md#exit-codes).

```
usage: nthlayer generate-loki-alerts [-h] [--output OUTPUT] [--dry-run] [--ref-root DIR]
                                     service_file
```

| Argument | Description | Default |
|---|---|---|
| `service_file` | Positional. Path to service YAML file |  |
| `--output, -o OUTPUT` | Output file path (default: generated/{service}/loki-alerts.yaml) |  |
| `--dry-run` | Preview alerts without writing file |  |
| `--ref-root DIR` | Load root: a v2 manifest inside DIR may $ref any file inside DIR (default: the manifest's directory) |  |

### `nthlayer validate-metadata`

Validate Prometheus rule metadata (labels, annotations, URLs).

Page: [nthlayer validate-metadata](../commands/validate-metadata.md), [exit codes](../commands/validate-metadata.md#exit-codes).

```
usage: nthlayer validate-metadata [-h] [--strict] [--check-urls] [--use-promruval] [--verbose]
                                  file_path
```

| Argument | Description | Default |
|---|---|---|
| `file_path` | Positional. Path to alerts YAML file or directory |  |
| `--strict` | Use strict validation (requires runbook_url, team, service) |  |
| `--check-urls` | Check if runbook URLs are accessible (makes HTTP requests) |  |
| `--use-promruval` | Also run promruval if available |  |
| `--verbose, -v` | Show detailed output with suggestions |  |

### `nthlayer validate-spec`

Validate service.yaml against OPA policies.

Page: [nthlayer validate-spec](../commands/validate-spec.md), [exit codes](../commands/validate-spec.md#exit-codes).

**Note:** Legacy format only; exits 2 on v2 manifests.

```
usage: nthlayer validate-spec [-h] [--policy-dir POLICY_DIR] [--verbose] file_path
```

| Argument | Description | Default |
|---|---|---|
| `file_path` | Positional. Path to service.yaml file or directory |  |
| `--policy-dir POLICY_DIR` | Custom policy directory (default: the policies shipped with nthlayer) |  |
| `--verbose, -v` | Show detailed output |  |

### `nthlayer topology`

Dependency graph topology commands.

Subcommands: `export`.

#### `nthlayer topology export`

Export dependency topology.

```
usage: nthlayer topology export [-h] [--format {json,mermaid,dot}] [--output OUTPUT_FILE]
                                [--depth DEPTH] [--demo] [--prometheus-url PROMETHEUS_URL]
                                [--ref-root DIR]
                                [manifest_file]
```

| Argument | Description | Default |
|---|---|---|
| `manifest_file` | Optional positional. Path to reliability manifest YAML |  |
| `--format, -f {json,mermaid,dot}` | Output format (default: json) | `json` |
| `--output, -o OUTPUT_FILE` | Write output to file instead of stdout |  |
| `--depth, -d DEPTH` | Maximum depth from root service |  |
| `--demo` | Use demo data for sample output |  |
| `--prometheus-url, -p PROMETHEUS_URL` | Prometheus server URL (or set NTHLAYER_PROMETHEUS_URL) |  |
| `--ref-root DIR` | Load root: a v2 manifest inside DIR may $ref any file inside DIR (default: the manifest's directory) |  |

### `nthlayer ownership`

Show service ownership attribution.

Page: [nthlayer ownership](../commands/ownership.md), [exit codes](../commands/ownership.md#exit-codes).

```
usage: nthlayer ownership [-h] [--ref-root DIR] [--env ENVIRONMENT] [--format {table,json}]
                          [--backstage-url BACKSTAGE_URL] [--pagerduty-token PAGERDUTY_TOKEN]
                          [--k8s-namespace K8S_NAMESPACE] [--codeowners-root CODEOWNERS_ROOT]
                          [--demo]
                          service_file
```

| Argument | Description | Default |
|---|---|---|
| `service_file` | Positional. Path to service YAML file |  |
| `--ref-root DIR` | Load root: a v2 manifest inside DIR may $ref any file inside DIR (default: the manifest's directory) |  |
| `--env, --environment ENVIRONMENT` | Environment name (dev, staging, prod) |  |
| `--format, -f {table,json}` | Output format (default: table) | `table` |
| `--backstage-url BACKSTAGE_URL` | Backstage catalog URL (or set NTHLAYER_BACKSTAGE_URL) |  |
| `--pagerduty-token PAGERDUTY_TOKEN` | PagerDuty API token (or set PAGERDUTY_API_KEY) |  |
| `--k8s-namespace, --namespace K8S_NAMESPACE` | Kubernetes namespace to search (or set NTHLAYER_K8S_NAMESPACE); Kubernetes is queried only when one is named |  |
| `--codeowners-root CODEOWNERS_ROOT` | Root directory for CODEOWNERS file (default: current dir) |  |
| `--demo` | Show demo output with sample data |  |

### `nthlayer identity`

Service identity resolution and management.

Page: [nthlayer identity](../commands/identity.md), [exit codes](../commands/identity.md#exit-codes).

**Note:** Demo data only, apart from `normalize`.

Subcommands: `resolve`, `list`, `normalize`, `add-mapping`.

#### `nthlayer identity resolve`

Resolve a service name to canonical identity.

```
usage: nthlayer identity resolve [-h] [--provider PROVIDER] [--format {table,json}] [--demo] name
```

| Argument | Description | Default |
|---|---|---|
| `name` | Positional. Service name to resolve |  |
| `--provider PROVIDER` | Provider context for resolution |  |
| `--format, -f {table,json}` | Output format (default: table) | `table` |
| `--demo` | Use demo data |  |

#### `nthlayer identity list`

List all known service identities.

```
usage: nthlayer identity list [-h] [--filter FILTER_PATTERN] [--format {table,json}] [--demo]
```

| Argument | Description | Default |
|---|---|---|
| `--filter FILTER_PATTERN` | Filter by glob pattern (e.g., 'payment\*') |  |
| `--format, -f {table,json}` | Output format (default: table) | `table` |
| `--demo` | Use demo data |  |

#### `nthlayer identity normalize`

Show how a service name gets normalized.

```
usage: nthlayer identity normalize [-h] [--verbose] [--format {table,json}] name
```

| Argument | Description | Default |
|---|---|---|
| `name` | Positional. Service name to normalize |  |
| `--verbose, -v` | Show each normalization step |  |
| `--format, -f {table,json}` | Output format (default: table) | `table` |

#### `nthlayer identity add-mapping`

Add explicit identity mapping.

```
usage: nthlayer identity add-mapping [-h] [--provider PROVIDER] [--format {table,json}]
                                     raw_name canonical_name
```

| Argument | Description | Default |
|---|---|---|
| `raw_name` | Positional. Raw service name |  |
| `canonical_name` | Positional. Canonical name to map to |  |
| `--provider PROVIDER` | Provider for this mapping |  |
| `--format, -f {table,json}` | Output format (default: table) | `table` |

### `nthlayer validate-slo`

Validate SLO metrics exist in Prometheus.

Page: [nthlayer validate-slo](../commands/validate-slo.md), [exit codes](../commands/validate-slo.md#exit-codes).

```
usage: nthlayer validate-slo [-h] [--ref-root DIR] [--env ENVIRONMENT] [--format {table,json}]
                             [--prometheus-url PROMETHEUS_URL] [--demo]
                             service_file
```

| Argument | Description | Default |
|---|---|---|
| `service_file` | Positional. Path to service YAML file |  |
| `--ref-root DIR` | Load root: a v2 manifest inside DIR may $ref any file inside DIR (default: the manifest's directory) |  |
| `--env, --environment ENVIRONMENT` | Environment name (dev, staging, prod) |  |
| `--format, -f {table,json}` | Output format (default: table) | `table` |
| `--prometheus-url PROMETHEUS_URL` | Prometheus server URL (or set PROMETHEUS_URL env var) |  |
| `--demo` | Show demo output with sample data |  |

### `nthlayer recommend-metrics`

Generate metric recommendations based on service type.

Page: [nthlayer recommend-metrics](../commands/recommend-metrics.md), [exit codes](../commands/recommend-metrics.md#exit-codes).

```
usage: nthlayer recommend-metrics [-h] [--prometheus-url PROMETHEUS_URL]
                                  [--format {table,json,yaml}]
                                  [--level {required,recommended,all}] [--check] [--show-code]
                                  [--env ENVIRONMENT] [--selector-label SELECTOR_LABEL]
                                  [--ref-root DIR]
                                  service_file
```

| Argument | Description | Default |
|---|---|---|
| `service_file` | Positional. Path to service YAML file |  |
| `--prometheus-url, -p PROMETHEUS_URL` | Prometheus URL for metric discovery |  |
| `--format {table,json,yaml}` | Output format (default: table) | `table` |
| `--level {required,recommended,all}` | Which metrics to show (default: all) | `all` |
| `--check` | Check against live Prometheus |  |
| `--show-code` | Show instrumentation code snippets |  |
| `--env, -e ENVIRONMENT` | Environment for variable substitution |  |
| `--selector-label SELECTOR_LABEL` | Prometheus label for service selection (default: service) | `service` |
| `--ref-root DIR` | Load root: a v2 manifest inside DIR may $ref any file inside DIR (default: the manifest's directory) |  |

### `nthlayer alerts`

Evaluate, simulate, and test alert rules.

Page: [nthlayer alerts](../commands/alerts.md), [exit codes](../commands/alerts.md#exit-codes).

Subcommands: `evaluate`, `show`, `test`.

#### `nthlayer alerts evaluate`

Full pipeline evaluation.

```
usage: nthlayer alerts evaluate [-h] [--format {table,json}] [--path PATH] [--ref-root DIR]
                                [service_file]
```

| Argument | Description | Default |
|---|---|---|
| `service_file` | Optional positional. Path to service YAML file |  |
| `--format {table,json}` | Output format (default: table) | `table` |
| `--path PATH` | Evaluate all manifests in directory |  |
| `--ref-root DIR` | Load root: a v2 manifest inside DIR may $ref any file inside DIR (default: the manifest's directory) |  |

#### `nthlayer alerts show`

Show effective alert rules.

```
usage: nthlayer alerts show [-h] [--ref-root DIR] [--format {table,json,yaml}] service_file
```

| Argument | Description | Default |
|---|---|---|
| `service_file` | Positional. Path to service YAML file |  |
| `--ref-root DIR` | Load root: a v2 manifest inside DIR may $ref any file inside DIR (default: the manifest's directory) |  |
| `--format {table,json,yaml}` | Output format (default: table) | `table` |

#### `nthlayer alerts test`

Simulate burn and show what would fire.

```
usage: nthlayer alerts test [-h] [--ref-root DIR] [--simulate-burn SIMULATE_BURN] service_file
```

| Argument | Description | Default |
|---|---|---|
| `service_file` | Positional. Path to service YAML file |  |
| `--ref-root DIR` | Load root: a v2 manifest inside DIR may $ref any file inside DIR (default: the manifest's directory) |  |
| `--simulate-burn SIMULATE_BURN` | Percentage of budget consumed to simulate (default: 80) | `80.0` |

### `nthlayer migrate`

Migrate a legacy NthLayer service.yaml to an opensrm.nthlayer.io/v2 manifest.

Page: [Migrating a manifest to v2](../commands/migrate.md#nthlayer-migrate-legacy-to-v2).

```
usage: nthlayer migrate [-h] [--output OUTPUT] [--dry-run] [--force] [--ref-root DIR] service_yaml
```

| Argument | Description | Default |
|---|---|---|
| `service_yaml` | Positional. Path to legacy service YAML file |  |
| `--output, -o OUTPUT` | Output directory (default: same directory as input) |  |
| `--dry-run` | Print migrated YAML without writing file |  |
| `--force` | Overwrite existing files |  |
| `--ref-root DIR` | Load root: a v2 manifest inside DIR may $ref any file inside DIR (default: the manifest's directory) |  |

### `nthlayer migrate-manifest`

Migrate an srm/v1 or opensrm/v1 manifest to opensrm.nthlayer.io/v2.

Page: [Migrating a manifest to v2](../commands/migrate.md#nthlayer-migrate-manifest), [exit codes](../commands/migrate.md#exit-codes).

```
usage: nthlayer migrate-manifest [-h] [--output OUTPUT] [--dry-run] [--force] [--allow-lossy]
                                 [--service-type SERVICE_TYPE]
                                 manifest
```

| Argument | Description | Default |
|---|---|---|
| `manifest` | Positional. Path to srm/v1 or opensrm/v1 manifest YAML |  |
| `--output, -o OUTPUT` | Output path for the v2 manifest (default: alongside input as \*.v2.yaml) |  |
| `--dry-run` | Print the v2 YAML to stdout without writing a file |  |
| `--force` | Overwrite an existing output file |  |
| `--allow-lossy` | Write the v2 manifest even though some opensrm/v1 fields have no v2 equivalent (each one is listed in a warning) |  |
| `--service-type SERVICE_TYPE` | spec.service.type to use when an opensrm/v1 manifest has no spec.type |  |

### `nthlayer simulate`

Run Monte Carlo SLO reliability simulation.

Page: [nthlayer simulate](../commands/simulate.md), [exit codes](../commands/simulate.md#exit-codes).

```
usage: nthlayer simulate [-h] [--manifests-dir MANIFESTS_DIR] [--ref-root DIR] [--runs NUM_RUNS]
                         [--horizon HORIZON_DAYS] [--seed SEED] [--what-if WHAT_IF]
                         [--format {table,json}] [--min-p-sla MIN_P_SLA] [--demo]
                         manifest_file
```

| Argument | Description | Default |
|---|---|---|
| `manifest_file` | Positional. Path to the primary service manifest YAML file |  |
| `--manifests-dir MANIFESTS_DIR` | Directory containing additional manifest files for dependencies |  |
| `--ref-root DIR` | Load root: a v2 manifest inside DIR may $ref any file inside DIR (default: the manifest's directory) |  |
| `--runs, -n NUM_RUNS` | Number of Monte Carlo iterations (default: 10000) | `10000` |
| `--horizon HORIZON_DAYS` | Simulation horizon in days (default: 90) | `90` |
| `--seed SEED` | Random seed for reproducibility |  |
| `--what-if WHAT_IF` | What-if scenario (e.g., redundant:payment-api). Can be repeated |  |
| `--format, -f {table,json}` | Output format (default: table) | `table` |
| `--min-p-sla MIN_P_SLA` | Minimum P(meeting SLA) threshold for pass/fail exit code |  |
| `--demo` | Show demo output with sample data |  |

## nthlayer-core 5.8.0: `nthlayer-core`

Tier 1, the HTTP API and the verdict store.

```
usage: nthlayer-core [-h] [-V] {serve} ...
```

| Argument | Description | Default |
|---|---|---|
| `-V, --version` | show program's version number and exit |  |

### `nthlayer-core serve`

Start the core HTTP server.

Page: [Core](../runtime/core.md).

```
usage: nthlayer-core serve [-h] [--host HOST] [--port PORT] [--insecure-no-auth]
```

| Argument | Description | Default |
|---|---|---|
| `--host HOST` | interface to bind (default 127.0.0.1). Any non-loopback address needs NTHLAYER_CORE_TOKENS_FILE or --insecure-no-auth | `127.0.0.1` |
| `--port PORT` |  | `8000` |
| `--insecure-no-auth` | serve every caller without a token, on any interface; logged at startup and reported by GET /whoami |  |

## nthlayer-workers 9.5.0: `nthlayer-workers`

Tier 2, the worker process and the deployment gate.

```
usage: nthlayer-workers [-h] [-V] {serve,gate} ...
```

| Argument | Description | Default |
|---|---|---|
| `-V, --version` | show program's version number and exit |  |

### `nthlayer-workers serve`

Start the workers process.

Page: [Workers](../runtime/workers.md).

```
usage: nthlayer-workers serve [-h] [--core-url CORE_URL] [--instance-id INSTANCE_ID]
                              [--modules NAME[,NAME...]] [--prometheus-url PROMETHEUS_URL]
                              [--collect-interval COLLECT_INTERVAL]
                              [--drift-interval DRIFT_INTERVAL]
                              [--topology-interval TOPOLOGY_INTERVAL]
                              [--correlate-interval CORRELATE_INTERVAL]
                              [--change-lookback-seconds CHANGE_LOOKBACK_SECONDS]
                              [--change-skew-seconds CHANGE_SKEW_SECONDS]
                              [--topology-drift-interval TOPOLOGY_DRIFT_INTERVAL]
                              [--contract-interval CONTRACT_INTERVAL]
                              [--tempo-endpoint TEMPO_ENDPOINT]
                              [--measure-interval MEASURE_INTERVAL]
                              [--outcome-interval OUTCOME_INTERVAL]
                              [--retrospective-interval RETROSPECTIVE_INTERVAL]
                              [--retrospective-quiet-minutes RETROSPECTIVE_QUIET_MINUTES]
                              [--retrospective-max-age-hours RETROSPECTIVE_MAX_AGE_HOURS]
                              [--expiry-threshold-days EXPIRY_THRESHOLD_DAYS]
                              [--max-expiries-per-cycle MAX_EXPIRIES_PER_CYCLE]
                              [--min-resolution-age-hours MIN_RESOLUTION_AGE_HOURS]
                              [--respond-interval RESPOND_INTERVAL]
```

| Argument | Description | Default |
|---|---|---|
| `--core-url CORE_URL` | Core API URL (default: http://localhost:8000) | `http://localhost:8000` |
| `--instance-id INSTANCE_ID` | This process's name in heartbeats and leases (default: workers-1) | `workers-1` |
| `--modules NAME[,NAME...]` | Run only these modules (default: all). A component name selects all of its modules. One process runs a module at a time; another that names it stands by. Give each process its own --instance-id (modules: observe.collect, observe.drift, observe.topology, correlate.session, correlate.topology, correlate.contract, learn.outcome, learn.retrospective, measure, respond; components: observe, correlate, learn). |  |
| `--prometheus-url PROMETHEUS_URL` | Prometheus URL (default: http://localhost:9090) | `http://localhost:9090` |
| `--collect-interval COLLECT_INTERVAL` | SLO collection + portfolio cycle interval in seconds (default: 60) | `60` |
| `--drift-interval DRIFT_INTERVAL` | Drift analysis cycle interval in seconds (default: 1800) | `1800` |
| `--topology-interval TOPOLOGY_INTERVAL` | Topology/blast-radius cycle interval in seconds (default: 86400) | `86400` |
| `--correlate-interval CORRELATE_INTERVAL` | Correlate session window cycle interval in seconds (default: 10) | `10` |
| `--change-lookback-seconds CHANGE_LOOKBACK_SECONDS` | Attach deploy and config changes up to this many seconds before a window's first breach to its snapshot (default: 1800) | `1800.0` |
| `--change-skew-seconds CHANGE_SKEW_SECONDS` | Also attach changes up to this many seconds after the first breach, for clock skew (default: 60) | `60.0` |
| `--topology-drift-interval TOPOLOGY_DRIFT_INTERVAL` | Correlate topology drift cycle interval in seconds (default: 3600) | `3600` |
| `--contract-interval CONTRACT_INTERVAL` | Correlate contract divergence cycle interval in seconds (default: 3600) | `3600` |
| `--tempo-endpoint TEMPO_ENDPOINT` | Tempo endpoint URL (optional — topology module is no-op if not set) |  |
| `--measure-interval MEASURE_INTERVAL` | Measure evaluation cycle interval in seconds (default: 60) | `60` |
| `--outcome-interval OUTCOME_INTERVAL` | Learn outcome resolution cycle interval in seconds (default: 60) | `60` |
| `--retrospective-interval RETROSPECTIVE_INTERVAL` | Learn retrospective cycle interval in seconds (default: 30) | `30` |
| `--retrospective-quiet-minutes RETROSPECTIVE_QUIET_MINUTES` | Write an incident's retrospective once no verdict has joined its chain for this many minutes and no open case anchors on it (default: 10) | `10` |
| `--retrospective-max-age-hours RETROSPECTIVE_MAX_AGE_HOURS` | Write the retrospective at this age whatever the state of the incident (default: 24) | `24` |
| `--expiry-threshold-days EXPIRY_THRESHOLD_DAYS` | Verdict expiry threshold in days (default: 7) | `7` |
| `--max-expiries-per-cycle MAX_EXPIRIES_PER_CYCLE` | The most verdicts to expire in one learn outcome cycle, each a write to core; the rest follow in the next. A cycle reads at most 1000 verdicts for this, so a higher number does no more. To expire none, set --expiry-threshold-days 0 (default: 100) | `100` |
| `--min-resolution-age-hours MIN_RESOLUTION_AGE_HOURS` | Minimum verdict age before resolution attempts in hours (default: 1) | `1` |
| `--respond-interval RESPOND_INTERVAL` | Respond worker cycle interval in seconds (default: 30) | `30` |

### `nthlayer-workers gate`

Evaluate deployment gate for a service.

Page: [Deploy protection](../protect/index.md#the-gate-nthlayer-workers-gate).

```
usage: nthlayer-workers gate [-h] --service SERVICE [--tier TIER] [--commit-sha COMMIT_SHA]
                             [--core-url CORE_URL] [--max-evidence-age SECONDS]
                             [--allow-missing-evidence]
```

| Argument | Description | Default |
|---|---|---|
| `--service SERVICE` | Required. Service name |  |
| `--tier TIER` | Service tier (default: resolved from manifest) |  |
| `--commit-sha COMMIT_SHA` | Commit SHA (informational) |  |
| `--core-url CORE_URL` | Core API URL (default: http://localhost:8000) | `http://localhost:8000` |
| `--max-evidence-age SECONDS` | A reading older than this is not evidence; with none newer, the gate cannot evaluate and exits 1 (default: 180, three collect intervals) | `180.0` |
| `--allow-missing-evidence` | With no fresh reading, answer WARNING (exit 0) instead of exit 1; the JSON decision records that it was used |  |

## nthlayer-workers 9.5.0: `nthlayer-learn`

The second console script in nthlayer-workers. `accuracy`, `list` and `retrospective` read core with `--core-url`, and otherwise a SQLite file (`--db`) that `serve` does not write; `recommendations` reads core. See [Workers](../runtime/workers.md#nthlayer-learn).

```
usage: nthlayer-learn [-h] {accuracy,list,retrospective,recommendations} ...
```

### `nthlayer-learn accuracy`

Show accuracy report for a producer.

```
usage: nthlayer-learn accuracy [-h] --producer PRODUCER [--window WINDOW]
                               [--core-url CORE_URL | --db DB]
```

| Argument | Description | Default |
|---|---|---|
| `--producer PRODUCER` | Required. Producer system name |  |
| `--window WINDOW` | Time window (e.g. 30d, 24h) |  |
| `--core-url CORE_URL` | Read from the core at this URL, where serve writes |  |
| `--db DB` | Read this SQLite file instead (default: verdicts.db). Nothing in serve writes it |  |

### `nthlayer-learn list`

List verdicts.

```
usage: nthlayer-learn list [-h] [--producer PRODUCER] [--status STATUS] [--type TYPE]
                           [--limit LIMIT] [--format {table,json}] [--core-url CORE_URL | --db DB]
```

| Argument | Description | Default |
|---|---|---|
| `--producer PRODUCER` | Filter by producer |  |
| `--status STATUS` | Filter by outcome status |  |
| `--type TYPE` | Filter by type: the verdict's in core, its subject's in --db |  |
| `--limit LIMIT` | Max results (default 20) | `20` |
| `--format {table,json}` | Output format (default: table) | `table` |
| `--core-url CORE_URL` | Read from the core at this URL, where serve writes |  |
| `--db DB` | Read this SQLite file instead (default: verdicts.db). Nothing in serve writes it |  |

### `nthlayer-learn retrospective`

Show an incident's retrospective.

```
usage: nthlayer-learn retrospective [-h] --incident-verdict INCIDENT_VERDICT
                                    [--specs-dir SPECS_DIR] [--core-url CORE_URL | --db DB]
                                    [--decision-store DECISION_STORE]
```

| Argument | Description | Default |
|---|---|---|
| `--incident-verdict INCIDENT_VERDICT` | Required. Incident verdict ID; with --core-url, the ID of the incident, its case, snapshot, retrospective or a breach in it |  |
| `--specs-dir SPECS_DIR` | Directory of OpenSRM spec YAMLs (for financial impact) |  |
| `--core-url CORE_URL` | Read from the core at this URL, where serve writes |  |
| `--db DB` | Read this SQLite file instead (default: verdicts.db). Nothing in serve writes it |  |
| `--decision-store DECISION_STORE` | Path to decision record SQLite DB for content-addressed records |  |

### `nthlayer-learn recommendations`

Inspect / apply Learn → Spec recommendations from a retrospective.

```
usage: nthlayer-learn recommendations [-h] (--incident INCIDENT | --from FROM_PATH)
                                      [--core-url CORE_URL] [--output OUTPUT]
                                      [--apply-to APPLY_TO] [--pr] [--force] [--base BASE]
                                      [--draft] [--specs-dir SPECS_DIR] [--json] [--interactive]
                                      [--include INCLUDE | --exclude EXCLUDE]
```

| Argument | Description | Default |
|---|---|---|
| `--incident INCIDENT` | ID of the incident, its case, snapshot, retrospective or a breach in it; reads its retrospective from core |  |
| `--from FROM_PATH` | Read a saved plan.yaml as input |  |
| `--core-url CORE_URL` | Core to read --incident from (default: http://localhost:8000) |  |
| `--output OUTPUT` | Write plan to this file before any apply |  |
| `--apply-to APPLY_TO` | Apply plan to manifests in this specs directory |  |
| `--pr` | Create a GitHub PR with the manifest changes (requires --apply-to) |  |
| `--force` | Override drift_detected skips (drift-only; per jmy.6 § 7) |  |
| `--base BASE` | Base branch for --pr (default: main) | `main` |
| `--draft` | Create the PR as a draft |  |
| `--specs-dir SPECS_DIR` | For --output: include preview field per recommendation |  |
| `--json` | Emit a single structured JSON document to stdout at end-of-run (requires --apply-to) |  |
| `--interactive` | Walk recommendations in a TUI (a/r/m/n/p/q). Requires --apply-to or --output. |  |
| `--include INCLUDE` | Comma-separated rec ids to apply; mutually exclusive with --exclude. Requires --apply-to. |  |
| `--exclude EXCLUDE` | Comma-separated rec ids to skip; mutually exclusive with --include. Requires --apply-to. |  |

## nthlayer-workers 9.5.0: `python -m nthlayer_workers.observe`

The observe module's own command line. It has no console script. None of these commands talks to core, and each that `serve` or `gate` replaces says so on stderr; see [Deploy protection](../protect/index.md#the-observe-commands).

```
usage: python -m nthlayer_workers.observe [-h]
                                          {collect,drift,verify,discover,dependencies,blast-radius,portfolio,scorecard,check-deploy,explain,verify-records} ...
```

### `python -m nthlayer_workers.observe collect`

Collect SLO metrics and produce assessments.

```
usage: python -m nthlayer_workers.observe collect [-h] --specs-dir SPECS_DIR --prometheus-url
                                                  PROMETHEUS_URL [--store STORE]
                                                  [--decision-store DECISION_STORE]
                                                  [--legacy-store | --no-legacy-store]
```

| Argument | Description | Default |
|---|---|---|
| `--specs-dir SPECS_DIR` | Required. Directory of OpenSRM spec YAMLs |  |
| `--prometheus-url PROMETHEUS_URL` | Required. Prometheus server URL |  |
| `--store STORE` | Assessment store path (default: assessments.db) | `assessments.db` |
| `--decision-store DECISION_STORE` | Path to decision record SQLite DB. When set, writes content-addressed records alongside legacy store. |  |
| `--legacy-store, --no-legacy-store` | Write to legacy assessment store (default: enabled). Use --no-legacy-store to disable. |  |

### `python -m nthlayer_workers.observe drift`

Detect SLO budget drift patterns.

```
usage: python -m nthlayer_workers.observe drift [-h] --service SERVICE --prometheus-url
                                                PROMETHEUS_URL [--tier {critical,standard,low}]
                                                [--window WINDOW] [--slo SLO] [--store STORE]
                                                [--decision-store DECISION_STORE]
                                                [--legacy-store | --no-legacy-store]
```

| Argument | Description | Default |
|---|---|---|
| `--service SERVICE` | Required. Service name |  |
| `--prometheus-url PROMETHEUS_URL` | Required. Prometheus server URL |  |
| `--tier {critical,standard,low}` | Service tier (default: standard) | `standard` |
| `--window WINDOW` | Analysis window (e.g., 30d) |  |
| `--slo SLO` | SLO name (default: availability) | `availability` |
| `--store STORE` | Assessment store path (default: assessments.db) | `assessments.db` |
| `--decision-store DECISION_STORE` | Path to decision record SQLite DB. When set, writes content-addressed records alongside legacy store. |  |
| `--legacy-store, --no-legacy-store` | Write to legacy assessment store (default: enabled). Use --no-legacy-store to disable. |  |

### `python -m nthlayer_workers.observe verify`

Verify metric existence in Prometheus.

```
usage: python -m nthlayer_workers.observe verify [-h] --specs-dir SPECS_DIR --prometheus-url
                                                 PROMETHEUS_URL [--store STORE]
                                                 [--decision-store DECISION_STORE]
                                                 [--legacy-store | --no-legacy-store]
```

| Argument | Description | Default |
|---|---|---|
| `--specs-dir SPECS_DIR` | Required. Directory of OpenSRM spec YAMLs |  |
| `--prometheus-url PROMETHEUS_URL` | Required. Prometheus server URL |  |
| `--store STORE` | Assessment store path (default: assessments.db) | `assessments.db` |
| `--decision-store DECISION_STORE` | Path to decision record SQLite DB. When set, writes content-addressed records alongside legacy store. |  |
| `--legacy-store, --no-legacy-store` | Write to legacy assessment store (default: enabled). Use --no-legacy-store to disable. |  |

### `python -m nthlayer_workers.observe discover`

Discover available metrics.

```
usage: python -m nthlayer_workers.observe discover [-h] --prometheus-url PROMETHEUS_URL
                                                   [--service SERVICE] [--format {table,json}]
```

| Argument | Description | Default |
|---|---|---|
| `--prometheus-url PROMETHEUS_URL` | Required. Prometheus server URL |  |
| `--service SERVICE` | Service name to filter by |  |
| `--format {table,json}` | Output format (default: table) | `table` |

### `python -m nthlayer_workers.observe dependencies`

Discover service dependencies.

```
usage: python -m nthlayer_workers.observe dependencies [-h] --service SERVICE
                                                       [--prometheus-url PROMETHEUS_URL]
                                                       [--store STORE]
                                                       [--decision-store DECISION_STORE]
                                                       [--legacy-store | --no-legacy-store]
```

| Argument | Description | Default |
|---|---|---|
| `--service SERVICE` | Required. Service name |  |
| `--prometheus-url PROMETHEUS_URL` | Prometheus server URL |  |
| `--store STORE` | Assessment store path (default: assessments.db) | `assessments.db` |
| `--decision-store DECISION_STORE` | Path to decision record SQLite DB. When set, writes content-addressed records alongside legacy store. |  |
| `--legacy-store, --no-legacy-store` | Write to legacy assessment store (default: enabled). Use --no-legacy-store to disable. |  |

### `python -m nthlayer_workers.observe blast-radius`

Analyze deployment blast radius.

```
usage: python -m nthlayer_workers.observe blast-radius [-h] --service SERVICE
                                                       [--prometheus-url PROMETHEUS_URL]
```

| Argument | Description | Default |
|---|---|---|
| `--service SERVICE` | Required. Service name |  |
| `--prometheus-url PROMETHEUS_URL` | Prometheus server URL |  |

### `python -m nthlayer_workers.observe portfolio`

Aggregate service health from assessments.

```
usage: python -m nthlayer_workers.observe portfolio [-h] [--store STORE] [--format {table,json}]
```

| Argument | Description | Default |
|---|---|---|
| `--store STORE` | Assessment store path (default: assessments.db) | `assessments.db` |
| `--format {table,json}` | Output format (default: table) | `table` |

### `python -m nthlayer_workers.observe scorecard`

Score service reliability from assessments.

```
usage: python -m nthlayer_workers.observe scorecard [-h] [--store STORE] [--format {table,json}]
```

| Argument | Description | Default |
|---|---|---|
| `--store STORE` | Assessment store path (default: assessments.db) | `assessments.db` |
| `--format {table,json}` | Output format (default: table) | `table` |

### `python -m nthlayer_workers.observe check-deploy`

Evaluate deployment gate from assessments.

```
usage: python -m nthlayer_workers.observe check-deploy [-h] --service SERVICE
                                                       [--tier {critical,standard,low}]
                                                       [--store STORE]
                                                       [--decision-store DECISION_STORE]
                                                       [--legacy-store | --no-legacy-store]
```

| Argument | Description | Default |
|---|---|---|
| `--service SERVICE` | Required. Service name |  |
| `--tier {critical,standard,low}` | Service tier (default: standard) | `standard` |
| `--store STORE` | Assessment store path (default: assessments.db) | `assessments.db` |
| `--decision-store DECISION_STORE` | Path to decision record SQLite DB. When set, writes content-addressed records alongside legacy store. |  |
| `--legacy-store, --no-legacy-store` | Write to legacy assessment store (default: enabled). Use --no-legacy-store to disable. |  |

### `python -m nthlayer_workers.observe explain`

Show human-readable budget explanations.

```
usage: python -m nthlayer_workers.observe explain [-h] [--store STORE] [--service SERVICE]
                                                  [--slo SLO] [--format {table,json,markdown}]
```

| Argument | Description | Default |
|---|---|---|
| `--store STORE` | Assessment store path (default: assessments.db) | `assessments.db` |
| `--service SERVICE` | Filter by service name |  |
| `--slo SLO` | Filter by SLO name |  |
| `--format {table,json,markdown}` | Output format (default: table) | `table` |

### `python -m nthlayer_workers.observe verify-records`

Verify decision record chain integrity.

```
usage: python -m nthlayer_workers.observe verify-records [-h] --decision-store DECISION_STORE
                                                         [--chain {assessments,verdicts,evaluations}]
                                                         [--stream STREAM] [--agent AGENT]
                                                         [--incident-id INCIDENT_ID]
                                                         [--incident INCIDENT]
```

| Argument | Description | Default |
|---|---|---|
| `--decision-store DECISION_STORE` | Required. Path to decision record SQLite DB |  |
| `--chain {assessments,verdicts,evaluations}` | Verify a specific record chain |  |
| `--stream STREAM` | Stream identifier (for --chain assessments) |  |
| `--agent AGENT` | Agent name (for --chain verdicts) |  |
| `--incident-id INCIDENT_ID` | Incident ID (for --chain evaluations) |  |
| `--incident INCIDENT` | Incident ID to verify |  |

## nthlayer-bench 1.19.2: `nthlayer-bench`

Tier 3, the operator terminal UI. It has no subcommands.

### `nthlayer-bench`

NthLayer Bench — operator TUI.

Page: [Bench](../runtime/bench.md).

```
usage: nthlayer-bench [-h] [-V] [--core-url CORE_URL] [--case-id CASE_ID] [--operator OPERATOR]
                      [--plaintext-operator] [--keep-notes DAYS]
```

| Argument | Description | Default |
|---|---|---|
| `-V, --version` | show program's version number and exit |  |
| `--core-url CORE_URL` | Core API URL (default: http://localhost:8000) | `http://localhost:8000` |
| `--case-id CASE_ID` | Open the case-detail screen for this case on launch. |  |
| `--operator OPERATOR` | Your name, recorded as the author of your notes and the reviewer of your decisions (default: $NTHLAYER_OPERATOR, else 'operator', which may write notes but not approve or reject). Core records a SHA-256 hash of your name, not the name. Not used when core authenticates you by the token in $NTHLAYER_CORE_TOKEN: it records the token's principal. |  |
| `--plaintext-operator` | Record your name (from --operator or $NTHLAYER_OPERATOR) in core as plain text instead of a hash. Not used either when core authenticates you by a token. |  |
| `--keep-notes DAYS` | How long a note that core did not take is kept on this machine, 1 to 3650 days (default: 7). One core could not take is sent when your Bench next reaches the same core; one it refused is given back to you with its case. An older one is deleted when the Bench starts. | `7` |

## nthlayer-override-adapter 0.4.2: `nthlayer-override-adapter`

The override sidecar.

```
usage: nthlayer-override-adapter [-h] {serve} ...
```

### `nthlayer-override-adapter serve`

run the override-adapter HTTP server.

Page: [Override adapter](../runtime/override-adapter.md).

```
usage: nthlayer-override-adapter serve [-h] [--config CONFIG] [--host HOST] [--port PORT]
```

| Argument | Description | Default |
|---|---|---|
| `--config CONFIG` | path to override-adapter-config.yaml (default: $NTHLAYER_OVERRIDE_ADAPTER_CONFIG) |  |
| `--host HOST` |  | `0.0.0.0` |
| `--port PORT` |  | `8090` |

## Sources

- Every command, usage line, argument, default and description: generated from the argparse parsers of the published packages (nthlayer-generate 7.2.3, nthlayer-core 5.8.0, nthlayer-workers 9.5.0, nthlayer-bench 1.19.2, nthlayer-override-adapter 0.4.2), captured by running each console script's entry point under `uvx` with `parse_args` intercepted and walking the subparser tree; the same parsers print `--help`.
- Console scripts: each package's installed entry points; in source, nthlayer-generate `pyproject.toml:128-130`, nthlayer-core `pyproject.toml:48-49`, nthlayer-workers `pyproject.toml:92-94`, nthlayer-bench `pyproject.toml` (`[project.scripts]`), nthlayer-override-adapter `pyproject.toml:37-38`. Meta-package contents: [Installation](../getting-started/installation.md).
- Parsers: nthlayer-generate `src/nthlayer_generate/demo.py:428-895` (v7.2.3); nthlayer-core `src/nthlayer_core/cli.py` (`build_parser`); nthlayer-workers `src/nthlayer_workers/cli.py` (`build_parser`), `src/nthlayer_workers/learn/cli.py`, `src/nthlayer_workers/observe/cli.py`, `src/nthlayer_workers/observe/__main__.py`; nthlayer-bench `src/nthlayer_bench/cli.py` (`main`); nthlayer-override-adapter `src/nthlayer_override_adapter/cli.py:24-37`.
- `list-services`, `list-teams`, `reconcile-team`, `reconcile-service`: nthlayer-generate `src/nthlayer_generate/demo.py:79-86` (sample data), `:103-175`, `:238-265` (v7.2.3); run with nthlayer-generate 7.2.3 outside a source tree.
- `grafana`: nthlayer-generate `src/nthlayer_generate/demo.py:301-348`, `:387-403` (v7.2.3).
- `prometheus-alerts`: nthlayer-generate `src/nthlayer_generate/demo.py:353-373` (v7.2.3); `nthlayer prometheus-alerts --technology postgres --limit 2` with nthlayer-generate 7.2.3.
- Notes on `identity`, `validate-spec` and the environment commands: the linked command pages and their sources.

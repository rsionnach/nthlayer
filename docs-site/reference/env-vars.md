---
sources:
  env:
    - nthlayer-generate:NTHLAYER_PROMETHEUS_URL
    - nthlayer-generate:PROMETHEUS_URL
    - nthlayer-generate:NTHLAYER_METRICS_USER
    - nthlayer-generate:NTHLAYER_METRICS_PASSWORD
    - nthlayer-generate:NTHLAYER_GRAFANA_URL
    - nthlayer-generate:NTHLAYER_GRAFANA_API_KEY
    - nthlayer-generate:NTHLAYER_GRAFANA_ORG_ID
    - nthlayer-generate:NTHLAYER_GRAFANA_BASE_URL
    - nthlayer-generate:NTHLAYER_GRAFANA_TOKEN
    - nthlayer-generate:MIMIR_RULER_URL
    - nthlayer-generate:MIMIR_TENANT_ID
    - nthlayer-generate:MIMIR_API_KEY
    - nthlayer-generate:MIMIR_USERNAME
    - nthlayer-generate:MIMIR_PASSWORD
    - nthlayer-generate:MIMIR_RULES_API_PATH
    - nthlayer-generate:PAGERDUTY_API_KEY
    - nthlayer-generate:PAGERDUTY_FROM_EMAIL
    - nthlayer-generate:NTHLAYER_BACKSTAGE_URL
    - nthlayer-generate:NTHLAYER_BACKSTAGE_TOKEN
    - nthlayer-generate:NTHLAYER_K8S_NAMESPACE
    - nthlayer-generate:NTHLAYER_ENV
    - nthlayer-generate:NTHLAYER_ENVIRONMENT
    - nthlayer-generate:ENVIRONMENT
    - nthlayer-generate:ENV
    - nthlayer-generate:DEPLOY_ENV
    - nthlayer-generate:K8S_NAMESPACE
    - nthlayer-generate:NAMESPACE
    - nthlayer-generate:AWS_ENV
    - nthlayer-generate:ECS_CLUSTER
    - nthlayer-generate:GITHUB_REF_NAME
    - nthlayer-generate:CI_COMMIT_BRANCH
    - nthlayer-generate:CIRCLE_BRANCH
    - nthlayer-generate:BRANCH_NAME
    - nthlayer-generate:ARGOCD_ENV_ENV
    - nthlayer-generate:FLUX_ENV
    - nthlayer-generate:VAULT_TOKEN
    - nthlayer-generate:VAULT_ROLE_ID
    - nthlayer-generate:VAULT_SECRET_ID
    - nthlayer-generate:DOPPLER_TOKEN
    - nthlayer-generate:NO_COLOR
    - nthlayer-generate:FORCE_COLOR
    - nthlayer-generate:CI
    - nthlayer-generate:GITHUB_ACTIONS
    - nthlayer-generate:JENKINS_URL
    - nthlayer-generate:GITLAB_CI
    - nthlayer-generate:CIRCLECI
    - nthlayer-generate:TRAVIS
    - nthlayer-core:NTHLAYER_STORE_PATH
    - nthlayer-core:NTHLAYER_MANIFESTS_DIR
    - nthlayer-core:NTHLAYER_CORE_TOKENS_FILE
    - nthlayer-core:NTHLAYER_RETENTION_INTERVAL_SECONDS
    - nthlayer-workers:NTHLAYER_MODEL
    - nthlayer-workers:RESPOND_APPROVED_ACTIONS
    - nthlayer-workers:NTHLAYER_WEBHOOK_ALLOWLIST
    - nthlayer-workers:PROMETHEUS_URL
    - nthlayer-workers:PROMETHEUS_USERNAME
    - nthlayer-workers:PROMETHEUS_PASSWORD
    - nthlayer-workers:TEMPO_ORG_ID
    - nthlayer-workers:MEASURE_SLO_AUTONOMY
    - nthlayer-workers:MEASURE_THRESHOLD_AUTONOMY
    - nthlayer-workers:MEASURE_AUTONOMY_*
    - nthlayer-workers:MEASURE_THRESHOLD_INTERVAL
    - nthlayer-workers:MEASURE_THRESHOLD_HEARTBEAT
    - nthlayer-workers:MEASURE_RETENTION_CHECK
    - nthlayer-workers:SLACK_WEBHOOK_URL
    - nthlayer-workers:DEVIN_API_KEY
    - nthlayer-workers:TEMPO_ENDPOINT
    - nthlayer-workers:NTHLAYER_K8S_NAMESPACE
    - nthlayer-workers:KUBECONFIG
    - nthlayer-workers:NTHLAYER_K8S_CONTEXT
    - nthlayer-bench:NTHLAYER_OPERATOR
    - nthlayer-override-adapter:NTHLAYER_OVERRIDE_ADAPTER_CONFIG
    - nthlayer-override-adapter:OTEL_SDK_DISABLED
    - nthlayer-common:NTHLAYER_MODEL
    - nthlayer-common:NTHLAYER_CORE_TOKEN
    - nthlayer-common:NTHLAYER_LLM_TIMEOUT
    - nthlayer-common:NTHLAYER_LLM_STUB
    - nthlayer-common:ANTHROPIC_API_KEY
    - nthlayer-common:OPENAI_API_KEY
    - nthlayer-common:OPENAI_API_BASE
    - nthlayer-common:AZURE_OPENAI_ENDPOINT
    - nthlayer-common:NTHLAYER_DEPLOYMENT_ID
    - nthlayer-common:OTEL_EXPORTER_OTLP_LOGS_ENDPOINT
    - nthlayer-common:OTEL_EXPORTER_OTLP_ENDPOINT
    - nthlayer-common:OTEL_SDK_DISABLED
    - nthlayer-common:OTEL_SERVICE_NAME
---

# Environment variables

Every environment variable each package's source reads, one table per package. "Read at" is the file and line under that package's `src/`. The last column links the page that explains the setting; where it says "none", this table is the only documentation.

Flags beat variables wherever a command has both: the variable is the fallback. Runtime processes read their variables once, when the process or module starts, unless the row says otherwise; change one and restart.

## nthlayer-generate (`nthlayer`)

Paths are under `src/nthlayer_generate/`.

| Variable | Default | Read at | Explained in |
|---|---|---|---|
| `NTHLAYER_PROMETHEUS_URL` | none (`slo collect`: `http://localhost:9090`) | `demo.py:963` (`apply`), `:1037` (`generate-backstage`), `:1224` (`generate-dashboard`); `cli/slo.py:308`; `cli/topology.py:76`; `cli/recommend_metrics.py:101` | [apply](../commands/apply.md), [Dashboards](../commands/generate-dashboard.md), [SLO management](../commands/slo.md), [Metric recommendations](../commands/recommend-metrics.md) |
| `PROMETHEUS_URL` | none | `cli/validate_slo.py:450`, `validate-slo` only | [SLO validation](../commands/validate-slo.md) |
| `NTHLAYER_METRICS_USER`, `NTHLAYER_METRICS_PASSWORD` | none | `cli/slo.py:407-408`, `cli/topology.py:78-79` | [SLO management](../commands/slo.md) |
| `NTHLAYER_GRAFANA_URL`, `NTHLAYER_GRAFANA_API_KEY` | none: `apply --push-grafana` exits 1 | `orchestration/handlers.py:384-385` | [Grafana](../integrations/grafana.md), [apply](../commands/apply.md) |
| `NTHLAYER_GRAFANA_ORG_ID` | `1` for `apply --push-grafana`; none for `nthlayer grafana --org-id` | `orchestration/handlers.py:386`; `demo.py:70` | [Grafana](../integrations/grafana.md) |
| `NTHLAYER_GRAFANA_URL` (Backstage links) | empty | `generators/backstage.py:241` | none |
| `NTHLAYER_GRAFANA_BASE_URL` | `http://localhost:8001/grafana` | `demo.py:65` (`nthlayer grafana --base-url`) | none |
| `NTHLAYER_GRAFANA_TOKEN` | none | `demo.py:66` (`nthlayer grafana --token`) | none |
| `MIMIR_RULER_URL` | none: `apply --push-ruler` exits 1 | `cli/apply.py:370` | [Mimir/Cortex](../integrations/mimir.md) |
| `MIMIR_TENANT_ID`, `MIMIR_API_KEY`, `MIMIR_USERNAME`, `MIMIR_PASSWORD` | none | `cli/apply.py:379-382` | [Mimir/Cortex](../integrations/mimir.md) |
| `MIMIR_RULES_API_PATH` | `/prometheus/config/v1/rules` | `cli/apply.py:384` | [Mimir/Cortex](../integrations/mimir.md) |
| `PAGERDUTY_API_KEY` | none | `cli/pagerduty.py:66` (`setup-pagerduty`), `cli/setup.py:425`, `cli/ownership.py:114`, `orchestration/handlers.py:241` | [Ownership](../commands/ownership.md) |
| `PAGERDUTY_FROM_EMAIL` | `nthlayer@example.com` | `orchestration/handlers.py:242` | none |
| `NTHLAYER_BACKSTAGE_URL`, `NTHLAYER_BACKSTAGE_TOKEN` | none | `cli/ownership.py:101`, `:107` | [Ownership](../commands/ownership.md) |
| `NTHLAYER_K8S_NAMESPACE` | none | `cli/ownership.py:129` | [Ownership](../commands/ownership.md) |
| `KUBECONFIG`, `NTHLAYER_K8S_CONTEXT` | none | `dependencies/providers/kubernetes.py:72-73` (`ownership`, when a namespace is named) | [Ownership](../commands/ownership.md) |
| `NTHLAYER_ENV`, `NTHLAYER_ENVIRONMENT`, `ENVIRONMENT`, `ENV`, `DEPLOY_ENV`, `K8S_NAMESPACE`, `NAMESPACE`, `AWS_ENV`, `ECS_CLUSTER`, `GITHUB_REF_NAME`, `CI_COMMIT_BRANCH`, `CIRCLE_BRANCH`, `BRANCH_NAME`, `ARGOCD_ENV_ENV`, `FLUX_ENV` | none | `specs/environment_detection.py:96-121`, `:143-144`; only with `--auto-env`, first match in this order wins | [SLOs](../commands/generate-slo.md) |
| `VAULT_TOKEN`, `VAULT_ROLE_ID`, `VAULT_SECRET_ID` | none | `config/secrets/backends.py:53`, `:63-64` (Vault token or AppRole auth) | none |
| `DOPPLER_TOKEN` | none | `config/secrets/backends.py:354`; `config/secrets/__init__.py:346` | none |
| `NTHLAYER_<PATH>` | none | `config/secrets/__init__.py:138-166`: the env secret backend maps secret path `grafana/api_key` to `NTHLAYER_GRAFANA_API_KEY` | [Configuration](../commands/config.md) |
| any `${VAR}` | left as written if unset | `specs/alerting.py:172-175` (manifest alerting values); `config/secrets/__init__.py:411` (a secret reference's `env:` fallback) | none |
| `NO_COLOR` | unset | `logging.py:18`; `cli/ux.py:68`, `:84` | none |
| `FORCE_COLOR` | unset | `cli/ux.py:71`, `:83`, `:426` | none |
| `CI`, `GITHUB_ACTIONS`, `JENKINS_URL`, `GITLAB_CI`, `CIRCLECI`, `TRAVIS` | unset | `cli/ux.py:59`: any set means not interactive (no prompts, no color unless `FORCE_COLOR`) | none |

`config/settings.py:12-67` also declares a pydantic `Settings` that reads `NTHLAYER_*` variables and a `.env` file, but no command uses its values.

nthlayer-generate does not read `NTHLAYER_PROFILE`, `PROMETHEUS_USERNAME` or `PROMETHEUS_PASSWORD`.

## nthlayer-core

Paths are under `src/nthlayer_core/`.

| Variable | Default | Read at | Explained in |
|---|---|---|---|
| `NTHLAYER_STORE_PATH` | `nthlayer.db` | `server.py:121` | [Core](../runtime/core.md) |
| `NTHLAYER_MANIFESTS_DIR` | unset: the catalogue is empty | `server.py:135` | [Core](../runtime/core.md) |
| `NTHLAYER_CORE_TOKENS_FILE` | unset: no authentication, and core serves only its own machine | `auth.py:214-215`, at startup | [Core](../runtime/core.md#authentication) |
| `NTHLAYER_RETENTION_INTERVAL_SECONDS` | `86400`; `0` turns retention off | `server.py:1917`, at startup | [Core](../runtime/core.md#retention) |

Core reads nothing else, and never calls a model.

## nthlayer-workers (includes learn)

Paths are under `src/nthlayer_workers/`. The first table is what `nthlayer-workers serve` reads. Settings that come from nthlayer-common (the model, deployment id, telemetry) are in the [nthlayer-common](#nthlayer-common) table; they apply to workers too. The learn module (formerly nthlayer-learn) reads no environment variables.

| Variable | Default | Read at | Explained in |
|---|---|---|---|
| `NTHLAYER_MODEL` | nthlayer-common's default: `anthropic/claude-sonnet-5` | `respond/config.py:9`, through nthlayer-common, at import | [Workers](../runtime/workers.md#language-model) |
| `RESPOND_APPROVED_ACTIONS` | off; on for `1`, `true`, `yes`, `on` | `respond/worker.py:143`, `:166-168` | [Workers](../runtime/workers.md#respond-proposes-you-approve), [Outcomes](../concepts/outcomes.md) |
| `NTHLAYER_WEBHOOK_ALLOWLIST` | unset: every webhook call fails closed | `respond/safe_actions/webhook.py:44`, `:249-252` | [Workers](../runtime/workers.md) |
| `PROMETHEUS_URL` | `http://localhost:9090` | `respond/safe_actions/webhook.py:407-409`, read on each safe action's post-run check whose binding names no `prometheus_url` | [Workers](../runtime/workers.md) |
| any `${VAR}` in a safe-action binding | unresolved: the call is refused | `respond/safe_actions/webhook.py:171-186` | none |
| `PROMETHEUS_USERNAME`, `PROMETHEUS_PASSWORD` | none | `observe/slo/collector.py:200-205`; falls back to `NTHLAYER_METRICS_USER`, `NTHLAYER_METRICS_PASSWORD` | [Workers](../runtime/workers.md), [Prometheus](../integrations/prometheus.md) |
| `TEMPO_ORG_ID` | empty | `correlate/traces/tempo.py:43`, only with `--tempo-endpoint` | [Workers](../runtime/workers.md) |
| `MEASURE_SLO_AUTONOMY` | on; off for `0`, `false`, `no`, `off` | `measure/worker.py:70-83`, `:158` | [Workers](../runtime/workers.md), [Judgment SLOs](../concepts/judgment-slos.md) |
| `MEASURE_THRESHOLD_AUTONOMY` | off; on for `1`, `true`, `yes`, `on` | `measure/worker.py:61-63`, `:153` | [Workers](../runtime/workers.md), [Judgment SLOs](../concepts/judgment-slos.md) |
| `MEASURE_AUTONOMY_LOW`, `_HIGH`, `_CRITICAL`, `_MULTIPLE`, `_MULTIPLE_CRITICAL` | 1 level, 2 levels, `observer`, `advisor`, `observer` | `measure/governance/ratchet.py:96-113` | [Workers](../runtime/workers.md) |
| `MEASURE_THRESHOLD_INTERVAL` | `900` seconds | `measure/worker.py:95-108`, `:142` | [Workers](../runtime/workers.md) |
| `MEASURE_THRESHOLD_HEARTBEAT` | `3600` seconds | `measure/worker.py:95-108`, `:147` | [Workers](../runtime/workers.md) |
| `MEASURE_RETENTION_CHECK` | on; off for `off`, `false`, `0` | `measure/worker.py:56-58`, `:138` | [Workers](../runtime/workers.md) |
| `SLACK_WEBHOOK_URL` | unset | `respond/agents/base.py:727`: checked, but under `serve` no message is sent (the agents have no local verdict store, `:747-749`) | none |

An invalid `MEASURE_*` value falls back to the default and logs `measure_env_invalid`. The interval and heartbeat accept more than 0 and up to 7 days.

Read only by the per-module CLIs (`python -m nthlayer_workers.<module>`), not by `serve`:

| Variable | Default | Read at |
|---|---|---|
| `SLACK_WEBHOOK_URL` | unset | `measure/cli.py:287`, `correlate/cli.py:698`, `respond/notifications.py:187` |
| `NTHLAYER_MODEL` | nthlayer-common's default: `anthropic/claude-sonnet-5` | `measure/config.py:10` and `correlate/config.py:8`, through nthlayer-common, at import; `correlate/reasoning.py:36-38` (with `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`: any set turns reasoning on) |
| `DEVIN_API_KEY` (or the name in an agent's `api_key_env`) | empty | `measure/cli.py:100-102`, `measure/adapters/devin.py:31` |
| `TEMPO_ENDPOINT` | `http://localhost:3200` | `correlate/traces/tempo.py:41` |
| `PROMETHEUS_USERNAME`, `PROMETHEUS_PASSWORD` | none | `observe/verification/verifier.py:35-36` |
| `NTHLAYER_K8S_NAMESPACE`, `KUBECONFIG`, `NTHLAYER_K8S_CONTEXT` | none | `observe/dependencies/providers/kubernetes.py:67-69` |

Read by code nothing constructs or calls: `NTFY_SERVER_URL` (default `https://ntfy.sh`), `NTHLAYER_WEBHOOK_URL` (default `http://localhost:8090`) and `NTFY_AUTH_TOKEN` in `respond/notification_backends/ntfy_backend.py:51-63`; `SLACK_CHANNEL_ID` in `respond/notifications.py:211`.

## nthlayer-bench

| Variable | Default | Read at | Explained in |
|---|---|---|---|
| `NTHLAYER_OPERATOR` | unset: the name is `operator` | `src/nthlayer_bench/sre/operator_identity.py:33`, `:49`; `cli.py:65`. `--operator` wins. | [Bench](../runtime/bench.md) |

## nthlayer-override-adapter

| Variable | Default | Read at | Explained in |
|---|---|---|---|
| `NTHLAYER_OVERRIDE_ADAPTER_CONFIG` | none: `--config` or this is required, else exit 2 | `src/nthlayer_override_adapter/cli.py:52-57`, `:93` | [Override adapter](../runtime/override-adapter.md) |
| `OTEL_SDK_DISABLED` | unset; `true` stops export and responses report `otel: failed` | `app.py:27`; `cli.py:82` (logged) | [Override adapter](../runtime/override-adapter.md) |

The adapter also reads the OTLP variables in the [nthlayer-common](#nthlayer-common) table, used only when its config has no `otel.endpoint`. Its `OTEL_SERVICE_NAME` default is `nthlayer-override-adapter` (`cli.py:21`).

## nthlayer-common

Read inside the library, so they apply to whichever process imports the module: workers for the model and deployment settings, workers, Bench and the override adapter for the core token, workers and the override adapter for telemetry. Paths are under `src/nthlayer_common/`.

| Variable | Default | Read at | Explained in |
|---|---|---|---|
| `NTHLAYER_MODEL` | `anthropic/claude-sonnet-5`, also when set empty | `llm.py:41`, at import | [Workers](../runtime/workers.md#language-model) |
| `NTHLAYER_LLM_TIMEOUT` | `60` seconds, for a call with no limit of its own | `llm.py:42-45`, at import | [Workers](../runtime/workers.md#language-model) |
| `NTHLAYER_LLM_STUB` | unset; `canned` (any case) returns canned responses, no model call | `llm_stub.py:32`, `:44`, checked on every call | [Workers](../runtime/workers.md#language-model) |
| `ANTHROPIC_API_KEY` | none: an `anthropic/*` call fails | `llm.py:252` | [Workers](../runtime/workers.md#language-model) |
| `OPENAI_API_KEY` | `not-needed` | `llm.py:327` | [Workers](../runtime/workers.md#language-model) |
| `OPENAI_API_BASE` | per provider | `llm.py:324`; `llm_structured.py:50` | [Workers](../runtime/workers.md#language-model) |
| `AZURE_OPENAI_ENDPOINT` | none: an `azure/*` call fails unless `OPENAI_API_BASE` is set | `llm.py:382` | [Workers](../runtime/workers.md#language-model) |
| `NTHLAYER_DEPLOYMENT_ID` | `default` | `cloudevents.py:27`, at import | [Workers](../runtime/workers.md) |
| `NTHLAYER_CORE_TOKEN` | unset: no token is sent | `api_client.py:275`, when a core client is made without one | [Bench](../runtime/bench.md#who-core-says-you-are), [Workers](../runtime/workers.md) |
| `OTEL_EXPORTER_OTLP_LOGS_ENDPOINT`, then `OTEL_EXPORTER_OTLP_ENDPOINT` | none: events are not exported | `telemetry.py:240-253`, after any explicit endpoint | [Workers](../runtime/workers.md), [Override adapter](../runtime/override-adapter.md) |
| `OTEL_SDK_DISABLED` | unset; only `true` disables | `telemetry.py:256-259` | [Workers](../runtime/workers.md) |
| `OTEL_SERVICE_NAME` | the calling process's name | `telemetry.py:291` | [Override adapter](../runtime/override-adapter.md) |

A model name without a `provider/` prefix is routed by its name: `claude*` goes to Anthropic (`llm.py:160-166`, `:387-395`).

`config.py:164-207` reads `NTHLAYER_CONFIG`, `NTHLAYER_STORE_PATH`, `NTHLAYER_MODEL`, `NTHLAYER_DEPLOYMENT_ID` and `NTHLAYER_PROMETHEUS_URL` as overrides in `load_config`, but no member package calls that function.

## Sources

- nthlayer-generate (v7.2.3, `e56fe6e2`): every file and line in its table; `grep -rnE "os\.environ|getenv" src/`
- nthlayer-core (v5.7.0, `80bc284`): `src/nthlayer_core/server.py:121`, `:135`, `:1917`; `auth.py:214-215`; `grep -rn environ src/`
- nthlayer-workers (v9.3.0, `99885e3`): every file and line in its tables; `src/nthlayer_workers/cli.py:152-285` (what `serve` constructs), `respond/worker.py:429-454` (agents built with no verdict store), `respond/safe_actions/actions.py:67-71`
- nthlayer-bench (main, `005d4cc`): `src/nthlayer_bench/sre/operator_identity.py:32-60`, `cli.py:65`
- nthlayer-override-adapter (main, `73851f0`): `src/nthlayer_override_adapter/cli.py:21`, `:52-57`, `:82`, `:93`; `app.py:27`
- nthlayer-common (v6.7.1, `45618ff`): every file and line in its table; consumers found with `grep -rn "nthlayer_common.config"` across the member `src/` trees (no hits)

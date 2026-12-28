# nthlayer setup

`nthlayer setup` (from nthlayer-generate) is an interactive wizard that writes a connection file for Prometheus, Grafana and PagerDuty to `~/.nthlayer/config.yaml`, tests those connections, and offers to create a first service file.

You do not need it to generate anything. `plan`, `apply` and the `generate-*` commands do not read `config.yaml`: they take a manifest and write files. The push flags on [apply](apply.md) read environment variables, not this file (see [Environment variables](#environment-variables) below).

## Usage

```
usage: nthlayer setup [-h] [--quick] [--advanced] [--test] [--skip-service]

options:
  -h, --help      show this help message and exit
  --quick         Use simplified setup (default)
  --advanced      Use advanced setup with all options
  --test          Test connections only
  --skip-service  Skip first service creation prompt
```

`--quick` is the default and changes nothing when passed.

## Quick setup

```bash
nthlayer setup
```

The wizard asks, in order:

1. Prometheus URL (default `http://localhost:9090`), and a username and password if Prometheus needs authentication.
2. Grafana (optional): URL (default `http://localhost:3000`) and an API key.
3. PagerDuty (optional): an API key and a default escalation policy.

It saves the file, tests each connection, then asks whether to create your first service. If `~/.nthlayer/config.yaml` already exists, it asks before overwriting it.

Passwords and API keys are not written into `config.yaml`. They go to the secrets backend, and the file refers to them by name (`prometheus/password`, `grafana/api_key`, `pagerduty/api_key`).

Answering yes writes a starter v2 manifest to `services/<name>.yaml`; skip the prompt with `--skip-service`. [Your first service](../getting-started/first-service.md) explains the fields to fill in.

The closing "Next steps" are `plan`, `apply` and `slo collect` on that file.

## Advanced setup

```bash
nthlayer setup --advanced
```

Runs the same wizard as `nthlayer config init`. It asks for:

- a secrets backend: `env` (`NTHLAYER_*` variables), `file` (`~/.nthlayer/credentials.yaml`), `vault`, `aws`, `azure`, `gcp` or `doppler`;
- Grafana: type (`grafana` or `grafana-cloud`), URL and API key;
- Prometheus: type (`prometheus`, `mimir` or `grafana-cloud`) and URL;
- PagerDuty and Slack, each optional.

It configures one `default` profile for Grafana and one for Prometheus. It does not set up several environments.

## Test connections only

```bash
nthlayer setup --test
```

Real output with nothing listening locally:

```
Testing Connections
────────────────────────────────────────

  Prometheus (http://localhost:9090)
    ✗ Connection refused - is Prometheus running?

  Grafana (http://localhost:3000)
    ✗ Connection refused - is Grafana running?

  PagerDuty
    ✗ No API key configured

✗ Some connections failed. Check your configuration.
```

## Exit codes

| Code | When |
|---|---|
| 0 | Setup finished, or you declined to overwrite an existing file. A failed connection test after setup does not change this. |
| 0 / 1 | `--test`: 0 if every configured connection passed, 1 if any failed. |
| 1 | The config directory or a secret could not be written, or the first service could not be created. |

## The config file

Setup looks for the file at `.nthlayer/config.yaml` in the current directory first, then `~/.nthlayer/config.yaml`, and always writes to the home one. It holds one section per integration, each with named profiles and a `default`:

```yaml
version: 1
prometheus:
  default: default
  profiles:
    ...
    default:
      name: default
      type: prometheus
      url: http://localhost:9090
      username: null
      password_secret: null
      tenant_id: null
...
```

To change it later without the wizard, see [nthlayer config](config.md).

## Environment variables

These are what generation and push actually read:

| Variable | Read by |
|---|---|
| `NTHLAYER_PROMETHEUS_URL` | `apply`, `generate-dashboard`, `generate-backstage`, `slo collect`, `topology`, `recommend-metrics`: fallback for `--prometheus-url` |
| `NTHLAYER_GRAFANA_URL`, `NTHLAYER_GRAFANA_API_KEY`, `NTHLAYER_GRAFANA_ORG_ID` | `apply --push-grafana` |
| `MIMIR_RULER_URL`, `MIMIR_TENANT_ID`, `MIMIR_API_KEY`, `MIMIR_USERNAME`, `MIMIR_PASSWORD`, `MIMIR_RULES_API_PATH` | `apply --push-ruler` |

## See also

- [nthlayer config](config.md)
- [apply](apply.md)
- [Your first service](../getting-started/first-service.md)

## Sources

- nthlayer-generate: `src/nthlayer_generate/cli/setup.py:59-122` (flow, overwrite prompt, exit codes), `:125-132` (banner), `:135-246` (quick setup prompts, secrets stored by name, save to `~/.nthlayer/config.yaml`), `:285-337` (`--test`, returns 1 on any failure), `:491-638` (first service written to `services/<name>.yaml`), `:641-684` (starter v2 manifest), `:725-739` (next steps), `:763-794` (flags; `--quick` is `store_true` with `default=True`)
- nthlayer-generate: `src/nthlayer_generate/config/cli.py:379-523` (advanced wizard: backends, one `default` profile each, PagerDuty, Slack)
- nthlayer-generate: `src/nthlayer_generate/config/loader.py:149-180` (config search order); `load_config` is called only from `cli/setup.py`, `config/cli.py` and `config/integrations.py`
- nthlayer-generate: `src/nthlayer_generate/orchestration/handlers.py:371-397` (Grafana push env vars); `src/nthlayer_generate/cli/apply.py:369-384` (Mimir env vars); `src/nthlayer_generate/demo.py:516`, `:744` (`NTHLAYER_PROMETHEUS_URL`)
- Command output: `nthlayer setup --test`, nthlayer-generate 7.2.3, run 2026-12-28, with an empty `HOME`; the config excerpt is from the same run

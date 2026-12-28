# nthlayer config

`nthlayer config` (from nthlayer-generate) shows and edits the connection file that [`nthlayer setup`](setup.md) writes: named Prometheus and Grafana profiles, and PagerDuty and Slack settings.

That file is read only by `nthlayer config show` and `nthlayer setup --test`. `plan`, `apply` and the `generate-*` commands do not read it; the push flags on `apply` read environment variables (`NTHLAYER_GRAFANA_URL`, `NTHLAYER_GRAFANA_API_KEY`, `MIMIR_RULER_URL` and others, listed on the [setup page](setup.md#environment-variables)). So a profile chosen here does not change what `apply` pushes to.

## Usage

```
usage: nthlayer config [-h] {show,set,init} ...

    show           Show current configuration
    set            Set a configuration value
    init           Interactive configuration wizard

usage: nthlayer config show [-h] [--reveal-secrets]

usage: nthlayer config set [-h] [--secret] key [value]
```

`config init` is the same wizard as `nthlayer setup --advanced`; see [setup](setup.md#advanced-setup).

## Where the file is

It reads `.nthlayer/config.yaml` in the current directory if that exists, otherwise `~/.nthlayer/config.yaml`, and `config set` writes back to the file it read (the home one if neither exists). With no file, `show` prints the defaults with `Config file: (using defaults)`.

## Settable keys

`config set` accepts exactly these keys (it prints this list for any other key and exits `1`):

```
prometheus.default
prometheus.profiles.<name>.url
prometheus.profiles.<name>.type
prometheus.profiles.<name>.username
prometheus.profiles.<name>.password
grafana.default
grafana.profiles.<name>.url
grafana.profiles.<name>.type
grafana.profiles.<name>.api_key
grafana.profiles.<name>.org_id
alerting.pagerduty.enabled
alerting.pagerduty.api_key
alerting.pagerduty.escalation_policy
alerting.slack.enabled
alerting.slack.webhook_url
alerting.slack.channel
```

Setting a profile key creates the profile if it does not exist.

## Example

Add a Grafana profile and make it the default:

```bash
nthlayer config set grafana.profiles.prod.url https://grafana.example.com
nthlayer config set grafana.default prod
nthlayer config show
```

```
Config file: /tmp/.../.nthlayer/config.yaml

Prometheus:
  Default profile: local
  [local] *
    Type: prometheus
    URL: http://localhost:9090

Grafana:
  Default profile: prod
  [local]
    Type: grafana
    URL: http://localhost:3000
    Org ID: 1
  [prod] *
    Type: grafana
    URL: https://grafana.example.com
    Org ID: 1
...
```

## Secrets

The `password`, `api_key` and `webhook_url` keys hold the **name** of a secret, not the secret itself: the file stores them as `password_secret`, `api_key_secret` and `webhook_url_secret`. Store the value with `nthlayer secrets set` and point the key at it:

```bash
nthlayer secrets set grafana/prod_api_key          # prompts for the value
nthlayer config set grafana.profiles.prod.api_key grafana/prod_api_key
```

`config show` prints `****` for a configured secret; `--reveal-secrets` resolves it and prints its first 8 and last 4 characters.

`config set --secret` does both in one step: it stores the value in the secrets backend and points the key at it. Leave the value off and it prompts, which keeps it out of your shell history:

```bash
nthlayer config set --secret grafana.profiles.prod.api_key
```

```
Secret stored: grafana/prod/api_key
Updated grafana.profiles.prod.api_key
```

## Exit codes

| Code | When |
|---|---|
| 0 | Shown, or updated |
| 1 | Key not of the form `section.key`, unknown section or key, invalid value, existing file unreadable, or save failed (the file is left as it was, except for a write that fails part-way) |

## Limits

- `apply` and the generators ignore this file (above).
- There is no `NTHLAYER_PROFILE` variable or `--profile` flag.

## Sources

- nthlayer-generate 7.2.3, run 2026-12-28: `--help` for `config`, `config show`, `config set`, `config init`, `secrets set`; `config show`, `config set grafana.url ...` (refused, key list), `config set grafana.profiles.prod.url ...`, `config set grafana.default prod`, `config set grafana.profiles.prod.api_key grafana/prod_api_key`, `config set --secret grafana.profiles.prod.api_key <value>`, run with an empty `HOME`; the resulting `config.yaml` inspected
- nthlayer-generate: `src/nthlayer_generate/demo.py:777-796` (parsers), `:1170-1185` (dispatch)
- nthlayer-generate: `src/nthlayer_generate/config/cli.py:46-114` (show, secret redaction), `:166-236` (settable keys; secret keys write `*_secret`), `:284-376` (set: errors return 1, `--secret` stores the value, strict load, save), `:379-533` (init wizard)
- nthlayer-generate: `src/nthlayer_generate/config/loader.py:149-180` (search order), `:246-248`, `:340-342`, `:438-478` (load and save use the found path, else home)
- nthlayer-generate: `load_config` is called only from `cli/setup.py` and `config/`; `orchestration/handlers.py:384-386` (`apply --push-grafana` reads env vars); `grep -rn NTHLAYER_PROFILE src/` finds nothing

# nthlayer ownership

`nthlayer ownership` (from nthlayer-generate) shows who owns a service: the team declared in the manifest, plus any other ownership signals it can find, each with a confidence, and the owner it settles on.

In practice, in 5.0.14, the only sources that return anything are the manifest and a CODEOWNERS file. The Backstage, PagerDuty and Kubernetes providers fail to load and are dropped without a message (see [limits](#limits)). And because an srm/v2 manifest must declare `spec.owner.group`, the declared team (confidence 1.0) always wins.

## Usage

```
usage: nthlayer ownership [-h] [--env ENVIRONMENT] [--format {table,json}]
                          [--backstage-url BACKSTAGE_URL]
                          [--pagerduty-token PAGERDUTY_TOKEN]
                          [--k8s-namespace K8S_NAMESPACE]
                          [--codeowners-root CODEOWNERS_ROOT] [--demo]
                          service_file

positional arguments:
  service_file          Path to service YAML file

options:
  -h, --help            show this help message and exit
  --env, --environment ENVIRONMENT
                        Environment name (dev, staging, prod)
  --format, -f {table,json}
                        Output format (default: table)
  --backstage-url BACKSTAGE_URL
                        Backstage catalog URL (or set NTHLAYER_BACKSTAGE_URL)
  --pagerduty-token PAGERDUTY_TOKEN
                        PagerDuty API token (or set PAGERDUTY_API_KEY)
  --k8s-namespace, --namespace K8S_NAMESPACE
                        Kubernetes namespace to search
  --codeowners-root CODEOWNERS_ROOT
                        Root directory for CODEOWNERS file (default: current
                        dir)
  --demo                Show demo output with sample data
```

Other environment variables: `NTHLAYER_BACKSTAGE_TOKEN`, `NTHLAYER_K8S_NAMESPACE`. CODEOWNERS is looked for at `CODEOWNERS`, `.github/CODEOWNERS`, `.gitlab/CODEOWNERS` and `docs/CODEOWNERS` under `--codeowners-root`. `--demo` ignores the file and prints a made-up `payment-api` with all five sources.

## How the owner is chosen

The declared owner comes from the manifest: for srm/v2, the name part of `spec.owner.group` (`group:default/sre-checkout` gives `sre-checkout`). See [AUTHORING.md](https://github.com/rsionnach/opensrm/blob/main/spec/v2/AUTHORING.md) for the `owner` block. Each source has a default confidence, and the signal with the highest confidence becomes the owner:

| Source | Confidence |
|---|---|
| declared (manifest) | 1.00 |
| pagerduty | 0.95 |
| backstage | 0.90 |
| codeowners | 0.85 |
| kubernetes | 0.75 |

If no source supplies a Slack channel, it is inferred as `#team-<owner>`.

## Examples

`examples/checkout-api.yaml`, with a `.github/CODEOWNERS` holding `* @acme/checkout`, and a Backstage URL and PagerDuty token that are both ignored:

```bash
nthlayer ownership examples/checkout-api.yaml --codeowners-root . \
  --backstage-url http://127.0.0.1:9 --pagerduty-token x
```

```
┏━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━┳━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━━━━┓
┃ Source     ┃ Owner          ┃ Confidence ┃ Details             ┃
┡━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━╇━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━━━━┩
│ declared   │ sre-checkout   │ ██████████ │ service.yaml (team) │
│ codeowners │ @acme/checkout │ ████████░░ │ .github/CODEOWNERS  │
└────────────┴────────────────┴────────────┴─────────────────────┘

Resolved: sre-checkout (declared, confidence: 100%)

Contact:
  Slack: #team-sre-checkout
```

JSON, without CODEOWNERS:

```bash
nthlayer ownership examples/checkout-api.yaml --format json
```

```json
{
  "service": "checkout-api",
  "owner": "sre-checkout",
  "owner_type": "team",
  "confidence": 1.0,
  "source": "declared",
  "signals": [
    {
      "source": "declared",
      "owner": "sre-checkout",
      "confidence": 1.0,
      "owner_type": "team",
      "metadata": {
        "field": "team"
      }
    }
  ],
  "contact": {
    "slack_channel": "#team-sre-checkout",
    "email": null,
    "pagerduty_escalation": null,
    "opsgenie_team": null
  }
}
```

So `jq -r .owner` gives the owner and `jq -r .contact.slack_channel` the channel.

## Exit codes

| Code | When |
|---|---|
| 0 | An owner was resolved |
| 1 | Signals found but no owner resolved |
| 2 | The manifest does not load, resolution failed, or no signals at all |

## Limits

- **Backstage, PagerDuty and Kubernetes return nothing.** Their providers import modules that are not in any installed package (`nthlayer.dependencies.providers.backstage`, `nthlayer.providers.pagerduty`, `nthlayer.dependencies.providers.kubernetes`, left over from the pre-split `nthlayer` package). The import fails when the provider is queried, and the resolver discards provider exceptions, so passing `--backstage-url` or `--pagerduty-token` changes nothing and prints no warning (opensrm-tyid).
- The details column says `service.yaml (team)` for the declared signal whatever the file is called.
- `--env` has no effect on an srm/v2 manifest.

## Sources

- nthlayer-generate 5.0.14: `nthlayer ownership --help`; runs on `docs-site/examples/checkout-api.yaml` (table, JSON, with CODEOWNERS and dummy Backstage and PagerDuty settings) and `--demo`
- nthlayer-generate: `src/nthlayer_generate/cli/ownership.py:69-84` (load, declared team), `:89-137` (providers, env vars), `:139-163` (resolve, exit codes), `:197-198` (`service.yaml (team)`), `:243-252` (demo), `:255-298` (flags)
- nthlayer-generate: `src/nthlayer_generate/identity/ownership_providers/codeowners.py:19-24` (CODEOWNERS paths)
- nthlayer-common: `src/nthlayer_common/identity/ownership.py:35-46` (default confidences), `:87-102` (`to_dict`), `:170-205` (providers queried, exceptions ignored, highest confidence wins), `:224-225` (inferred Slack channel)
- nthlayer-common: `src/nthlayer_common/identity/ownership_providers/backstage.py:54`, `pagerduty.py:53`, `kubernetes.py:66` (imports of modules that do not exist; `ModuleNotFoundError` confirmed in the nthlayer-generate 5.0.14 environment, nthlayer-common 5.25.0)
- nthlayer-common: `src/nthlayer_common/manifest/parser/v2.py:201-207`, `:409-431` (team from `spec.owner.group`); `src/nthlayer_common/manifest/parser/loader.py:139-145` (`environment` legacy only)

# nthlayer ownership

`nthlayer ownership` (from nthlayer-generate) shows who owns a service: the team declared in the manifest, plus any other ownership signals it can find, each with a confidence, and the owner it settles on.

The other sources are CODEOWNERS, Backstage, PagerDuty and Kubernetes. Because an srm/v2 manifest must declare `spec.owner.group`, the declared team (confidence 1.0) always wins, so for v2 the command is a way to compare that team with what the other sources say.

## Usage

```
usage: nthlayer ownership [-h] [--ref-root DIR] [--env ENVIRONMENT]
                          [--format {table,json}]
                          [--backstage-url BACKSTAGE_URL]
                          [--pagerduty-token PAGERDUTY_TOKEN]
                          [--k8s-namespace K8S_NAMESPACE]
                          [--codeowners-root CODEOWNERS_ROOT] [--demo]
                          service_file

positional arguments:
  service_file          Path to service YAML file

options:
  -h, --help            show this help message and exit
  --ref-root DIR        Load root: a v2 manifest inside DIR may $ref any file
                        inside DIR (default: the manifest's directory)
  --env, --environment ENVIRONMENT
                        Environment name (dev, staging, prod)
  --format, -f {table,json}
                        Output format (default: table)
  --backstage-url BACKSTAGE_URL
                        Backstage catalog URL (or set NTHLAYER_BACKSTAGE_URL)
  --pagerduty-token PAGERDUTY_TOKEN
                        PagerDuty API token (or set PAGERDUTY_API_KEY)
  --k8s-namespace, --namespace K8S_NAMESPACE
                        Kubernetes namespace to search (or set
                        NTHLAYER_K8S_NAMESPACE); Kubernetes is queried only
                        when one is named
  --codeowners-root CODEOWNERS_ROOT
                        Root directory for CODEOWNERS file (default: current
                        dir)
  --demo                Show demo output with sample data
```

Other environment variables: `NTHLAYER_BACKSTAGE_TOKEN`, `NTHLAYER_K8S_NAMESPACE`. CODEOWNERS is looked for at `CODEOWNERS`, `.github/CODEOWNERS`, `.gitlab/CODEOWNERS` and `docs/CODEOWNERS` under `--codeowners-root`. Kubernetes also needs the client library: `pip install 'nthlayer-generate[kubernetes]'`. `--demo` ignores the file and prints a made-up `payment-api` with all five sources.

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

`examples/checkout-api.yaml`, with a `.github/CODEOWNERS` holding `* @acme/checkout`, and a Backstage that does not answer:

```bash
nthlayer ownership examples/checkout-api.yaml --codeowners-root . \
  --backstage-url http://127.0.0.1:9
```

```
backstage ownership lookup failed for checkout-api: BackstageDepProviderError('Request failed: All connection attempts failed')
...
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

A source that fails is reported and left out; the run goes on and still exits `0`. When Backstage answers, its owner is a row of its own, with `catalog owner` as the detail.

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

- The details column says `service.yaml (team)` for the declared signal whatever the file is called.
- `--env` has no effect on an srm/v2 manifest.

## Sources

- nthlayer-generate 7.2.3, run 2026-12-28: `nthlayer ownership --help`; runs on `docs-site/examples/checkout-api.yaml` (table, JSON, with CODEOWNERS, with an unreachable Backstage, with a local stand-in for the Backstage catalog API, and with `--k8s-namespace` without the Kubernetes library) and `--demo`
- nthlayer-generate: `src/nthlayer_generate/cli/ownership.py:74-92` (load, declared team), `:100-151` (providers, env vars), `:153-184` (resolve, exit codes), `:225-248` (table and details), `:272-281` (demo), `:284-331` (flags)
- nthlayer-generate: `src/nthlayer_generate/identity/ownership_providers/codeowners.py:19-24` (CODEOWNERS paths)
- nthlayer-common: `src/nthlayer_common/identity/ownership.py` in 6.6.0: `:172-191` (providers queried, a failure logged), `:193-205` (highest confidence wins), `:235-237` (inferred Slack channel)
- nthlayer-common: `src/nthlayer_common/identity/ownership_providers/backstage.py:110-113`, `pagerduty.py:91-94`, `kubernetes.py:106-109` in 6.6.0 (a failed lookup is logged)
- nthlayer-common: `src/nthlayer_common/manifest/parser/v2.py:201-207`, `:409-431` (team from `spec.owner.group`); `src/nthlayer_common/manifest/parser/loader.py:139-145` (`environment` legacy only)

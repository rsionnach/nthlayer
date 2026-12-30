# Deploy protection

Two things protect a deploy today: the deployment gate, which runs against core, and a set of one-shot observe commands, which do not.

## The gate: `nthlayer-workers gate`

```bash
nthlayer-workers gate --service checkout-api --commit-sha "$GIT_SHA" --core-url http://core:8000
```

It reads the `slo_status` assessments that `nthlayer-workers serve` writes to core, compares the remaining error budget with the service's tier thresholds, records its decision in core, and exits `0` (deploy, including a warning), `2` (blocked) or `1` (could not decide). It needs core, a running `nthlayer-workers serve`, and nthlayer-generate's recording rules in Prometheus. Thresholds, decisions and caveats: [Deployment gates](../concepts/deployment-gates.md). Pipeline wiring: [CI/CD](../integrations/cicd.md).

## The observe commands

The observe module also has a command line of its own, from before workers was consolidated. It has no console script and still calls itself `nthlayer-observe`; run it as a module (opensrm-dhd5):

```bash
python -m nthlayer_workers.observe <command> ...
```

**None of these commands talks to core.** None takes a core URL. They read manifest files (`--specs-dir`) and Prometheus, and write a local SQLite file (`--store`, default `assessments.db`). What they produce never reaches core, bench or the gate above.

Run with nthlayer-workers 5.7.1 (`check-deploy`: 9.1.0) against the two [example manifests](../examples/checkout-api.yaml) and an empty Prometheus:

| Command | Reads | What happened |
|---|---|---|
| `collect --specs-dir --prometheus-url` | Manifests, Prometheus | Wrote 6 `slo_status` rows to the local store: `checkout-api: 2 SLOs, 0.0% consumed, 0 with data`. |
| `verify --specs-dir --prometheus-url` | Manifests, Prometheus | `checkout-api: 0/2 metrics verified (MISSING)`. `refund-approver` was not checked: it declares no queries. |
| `drift --service --prometheus-url [--slo --tier --window]` | Prometheus | `Drift analysis failed: Failed to query Prometheus: No data returned for checkout-api/checkout-availability`. Exit 1. `--slo` defaults to `availability`, so pass the SLO's name. |
| `dependencies --service [--prometheus-url]` | Prometheus | JSON, `"dependencies_discovered": 0`. Exit 0. |
| `blast-radius --service [--prometheus-url]` | Prometheus | JSON, `"risk_level": "low"`, `"tier": null`. Writes nothing. |
| `discover --prometheus-url [--service]` | Prometheus | `Discovered 0 metrics for checkout-api`. |
| `portfolio` | Local store | Both services listed, every SLO `NO_DATA`. |
| `scorecard` | Local store | `checkout-api: 0/100 (NO_DATA, 2 SLOs)`. |
| `check-deploy --service [--tier]` | Local store | `"decision": "WARNING"`, `"No budget data for 2 SLOs"`, exit 1. Against an empty store: `COULD_NOT_EVALUATE`, exit 1. |

Two differences from `nthlayer-workers gate` matter if you script `check-deploy`: it reads the local store, not core, and it exits `1` on a warning, where the gate exits `0`. `--tier` defaults to `standard` rather than the manifest's tier.

The same jobs run inside `nthlayer-workers serve` against core: SLO collection and portfolio every 60 seconds, drift every 30 minutes, blast radius daily. See [Workers](../runtime/workers.md). Whether to expose these commands as `nthlayer-workers` subcommands or retire them is open (opensrm-dhd5).

## Not available

Earlier versions of this page documented `nthlayer check-deploy`, `drift`, `portfolio` and `scorecard`, an `--include-drift` flag, and a `kind: DeploymentGate` resource. `nthlayer` is nthlayer-generate's CLI and has none of these commands, and the v2 schema has no gate resource, so only the tier defaults apply.

## Sources

- nthlayer-workers: `src/nthlayer_workers/cli.py:80-87`, `_run_gate` (gate flags, exit codes)
- nthlayer-workers: `src/nthlayer_workers/observe/__main__.py`; `src/nthlayer_workers/observe/cli.py:601-605` (`prog="nthlayer-observe"`), `:609-704` (subcommands and flags; no core URL), `:74-135` (`collect`), `:193-259` (`verify` skips services with no metrics), `:374-423` (`check-deploy` exit codes 0/1/2)
- nthlayer-workers: `src/nthlayer_workers/observe/worker.py:1-9` (the same jobs as serve modules), `src/nthlayer_workers/cli.py:124-130` (their intervals)
- nthlayer-workers `pyproject.toml` (console scripts: `nthlayer-workers`, `nthlayer-learn` only)
- Bead: opensrm-dhd5; docs-site audit `docs/superpowers/specs/2026-12-20-docs-site-audit.md` (protect row: commands absent from generate, no v2 gate resource)
- Output: each command above, run from published nthlayer-workers 5.7.1 with `--specs-dir docs-site/examples` against an empty Prometheus 2.51; `check-deploy` again from 9.1.0, run 2026-12-30

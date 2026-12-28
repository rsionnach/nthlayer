# One manifest per service

Each service gets one OpenSRM v2 manifest. The same file feeds both halves of NthLayer: `nthlayer-generate` compiles it at build time, and `nthlayer-core` serves it to the runtime. What goes in the file is on [The OpenSRM manifest](opensrm.md); this page covers where the file goes after you write it.

## At build time: generate

`nthlayer apply` (nthlayer-generate) takes one manifest and writes everything it can build from it:

```console
$ nthlayer apply checkout-api.yaml --output-dir out
  ✓ SLOs         2 created
  ✓ Recording    15 rules
  ✓ Backstage    1 created
  ✓ Alerts       2 generated
  ✓ Dashboard    1 generated

Applied 21 resources in 0.0s → out/
```

```text
out/
├── alerts.yaml             Prometheus alert rules
├── backstage.json          Backstage entity, with the tier's gate thresholds
├── dashboard.json          Grafana dashboard
├── recording-rules.yaml    Prometheus recording rules, including the error budget
└── sloth/checkout-api.yaml Sloth spec for burn-rate alerts
```

It takes one file per run, so a repo of services is one `apply` per manifest. What the SLO rules contain: [SLOs and error budgets](slos.md). Every flag: [apply](../commands/apply.md).

## At run time: core serves the manifests

`nthlayer-core serve` loads every `*.yaml` and `*.yml` file in the directory named by `NTHLAYER_MANIFESTS_DIR` and keys each manifest by service name. A file that does not load is logged and skipped. Core reads the directory once; after you change a manifest, `POST /manifests/-/reload` makes it re-read changed, new and deleted files.

The workers never open the YAML. They ask core:

| Reader | What it takes from the manifest |
|---|---|
| `nthlayer-workers serve`, measure | SLOs and judgment SLOs to evaluate |
| `nthlayer-workers serve`, correlate | Contracts to compare with observed reliability ([Contracts](contracts.md)) |
| `nthlayer-workers gate` | The service's tier, when `--tier` is not given ([Tiers](tiers.md)) |

All of them go through `GET /manifests` or `GET /manifests/{service}`. See [core](../runtime/core.md) and [workers](../runtime/workers.md).

## Keep one copy

Generate and core must read the same file. If the manifest in your repo says `tier: critical` and the copy in core's directory says `standard`, your alerts page and your deploy gate disagree about the same service. Point both at one directory, or deploy the manifests to core from the same commit you generated from.

## Sources

- `nthlayer apply` output and file list: published nthlayer-generate 7.2.3, run 2026-12-28, `nthlayer apply docs-site/examples/checkout-api.yaml`
- nthlayer-generate: `src/nthlayer_generate/demo.py:465` (`apply` takes one `service_yaml`), `src/nthlayer_generate/orchestration/handlers.py:23-59` (SLOs written under `sloth/`), `:337` (Backstage handler)
- nthlayer-core: `src/nthlayer_core/server.py:101-107` (catalogue from `NTHLAYER_MANIFESTS_DIR`, loaded once), `:1175-1179` (reload endpoint), `:1325-1328` (routes)
- nthlayer-core: `src/nthlayer_core/catalogue.py:1-13` (workers read manifests from core), `:50-60` (`*.yaml`/`*.yml`), `:118-126` (a failing file is skipped)
- nthlayer-common: `src/nthlayer_common/api_client.py:406-410` (`get_manifests`, `get_manifest`)
- nthlayer-workers: `src/nthlayer_workers/measure/worker.py:236` (measure reads manifests from core), `src/nthlayer_workers/correlate/worker.py:546-565` (contracts from core), `src/nthlayer_workers/cli.py:217-227` (gate takes tier from core's manifest)

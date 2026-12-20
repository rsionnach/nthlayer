# NthLayer

NthLayer records decisions that no test can check, waits for the outcome, and turns how often they hold up into SLOs and alerts in the Prometheus and Grafana you already run. For why that matters and where the project stands, see [nthlayer.io](https://nthlayer.io).

These docs are in two halves. **Build time** is the compiler, `nthlayer-generate`: a manifest goes in, recording rules, alerts and dashboards come out, and nothing has to be running. **Runtime** is four processes that record decisions and settle them: `nthlayer-core`, `nthlayer-workers`, `nthlayer-bench` and `nthlayer-override-adapter`.

## Start where you are

<div class="grid cards" markdown>

-   **Leadership**

    ---

    The loop in one line: **manifest** (what "right" means for a service) → **generate** (rules, alerts, dashboards) → **runtime verdicts** (each decision recorded) → **outcomes** (overridden, confirmed or expired). How often decisions hold up is itself an SLO.

    [:octicons-arrow-right-24: The architecture hub](architecture/index.html)

-   **Architects**

    ---

    The parts, what talks to what, and what each one never does.

    [:octicons-arrow-right-24: The system map](architecture/system-map.html)

    [:octicons-arrow-right-24: Concepts: the manifest](concepts/opensrm.md), [verdicts](concepts/verdicts.md), [outcomes](concepts/outcomes.md), [judgment SLOs](concepts/judgment-slos.md)

-   **Engineers**

    ---

    Take an example manifest through the compiler in a few minutes, then go to the part you run.

    [:octicons-arrow-right-24: Quick start](getting-started/quick-start.md)

    [:octicons-arrow-right-24: Build time: `nthlayer apply`](commands/apply.md)

    [:octicons-arrow-right-24: Runtime: core, workers, bench, adapter](runtime/index.md)

</div>

## The manifest

Everything starts from one OpenSRM v2 manifest per service. This is the top of the [checkout-api example](https://github.com/rsionnach/nthlayer/blob/main/docs-site/examples/checkout-api.yaml) the docs use throughout:

```yaml
apiVersion: opensrm.nthlayer.io/v2
kind: ServiceManifest
metadata:
  name: checkout-api
  labels:
    tier: critical
spec:
  owner:
    group: "group:default/sre-checkout"
  service:
    name: checkout-api
    type: api
  slo:
    - apiVersion: openslo/v1
      kind: SLO
      metadata:
        name: checkout-availability
      spec:
        service: checkout-api
        objectives:
          - displayName: "99.95% of checkout sessions served successfully"
            target: 0.9995
    - $ref: "./slos/checkout-latency-p99.yaml"
...
```

A service that makes decisions (type `ai-gate`) also declares judgment SLOs. [The manifest](concepts/opensrm.md) explains the shape; the field-by-field guide is the spec's [AUTHORING.md](https://github.com/rsionnach/opensrm/blob/main/spec/v2/AUTHORING.md). Still on `srm/v1`? `nthlayer migrate-manifest` upgrades it.

## The packages

| Package | Command | Half |
|---|---|---|
| nthlayer-generate | `nthlayer` | [Build time](commands/index.md): compile manifests. No state, no server. |
| nthlayer-core | `nthlayer-core serve` | [Runtime](runtime/core.md), tier 1: the HTTP API and the only process that opens the verdict store. |
| nthlayer-workers | `nthlayer-workers serve`, `nthlayer-workers gate` | [Runtime](runtime/workers.md), tier 2: observe, measure, correlate, respond and learn, on timers, through core. |
| nthlayer-bench | `nthlayer-bench` | [Runtime](runtime/bench.md), tier 3: the operator's terminal UI. |
| nthlayer-override-adapter | `nthlayer-override-adapter serve` | [Runtime](runtime/override-adapter.md), sidecar: takes human overrides and binds each to its verdict. |

`nthlayer-common` is the library they share, and `pip install nthlayer` installs generate, core, workers and bench together. Every environment variable they read is in [Environment variables](reference/env-vars.md).

## Sources

- nthlayer (front door): `README.md` (pitch, compiler vs runtime, ecosystem table, meta-package); `docs-site/architecture/index.html` (the loop, four parts); `docs-site/examples/checkout-api.yaml:12-47` (excerpt, trimmed)
- nthlayer-generate: `nthlayer migrate-manifest` (`src/nthlayer_generate/cli/migrate_manifest.py:37-40`)
- nthlayer-core: `src/nthlayer_core/server.py:90` (the store path core opens)
- nthlayer-workers: `src/nthlayer_workers/cli.py:33`, `:81` (`serve`, `gate`), `:106-180` (the five modules `serve` registers)
- Runtime page table: `docs-site/runtime/index.md`

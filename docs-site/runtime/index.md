# Runtime

The runtime is what runs after [nthlayer-generate](../getting-started/installation.md) has compiled your manifests: three tiers and one sidecar, each its own package and process. They never share a database or call each other. Every read and write goes through core's HTTP API, and core is the only process that opens the verdict store.

| Part | Package and command | What it does | Never does |
|---|---|---|---|
| [Core](core.md), tier 1: record | `nthlayer-core serve` | HTTP API and the SQLite verdict store. Serves manifests to the others. | Call a model, or edit a verdict once written. |
| [Workers](workers.md), tier 2: think | `nthlayer-workers serve` (and `nthlayer-workers gate` for deploy gates) | Five modules: observe, measure, correlate, respond, learn. One process runs them all, or several share them. | Touch the store directly, or act without approval by default. |
| [Bench](bench.md), tier 3: decide | `nthlayer-bench` | The operator's terminal UI: case queue, situation board, approve or reject respond's proposals. | Bypass core: a rejection is recorded as an override. |
| [Override adapter](override-adapter.md), sidecar | `nthlayer-override-adapter serve` | Takes human overrides from any tool that can send a webhook and binds each to its verdict. | Store overrides itself: core keeps the record. |

All four talk to core through nthlayer-common's `CoreAPIClient`. Workers and bench take `--core-url` (default `http://localhost:8000`, core's default port); the override adapter reads core's URL from `core.url` in its config file.

For the picture, open the [system map](../architecture/system-map.html) in the [architecture hub](../architecture/index.html).

## Start order

1. **Core.** Wait until `GET /ready` answers 200. Point `NTHLAYER_MANIFESTS_DIR` at your manifests, because workers read them from core, not from disk.
2. **Workers.** Their modules start posting assessments, verdicts and heartbeats to core.
3. **Bench**, when an operator wants it. It is interactive, not a service.
4. **Override adapter**, if overrides arrive from outside bench (a webhook from another tool).

`pip install nthlayer` installs core, workers, bench and generate together; see [Installation](../getting-started/installation.md).

Core serves only its own machine until you give it a tokens file. To run the parts on different hosts, set one up first and give each part a token: see [Authentication](core.md#authentication).

## With the demo

`demo/demo.sh start` runs core, then workers once core's `/health` answers, and `demo/demo.sh demo` opens bench against that core. The demo does not run the override adapter: overrides in the scenario come from bench. See [Run the stack locally](../getting-started/run-locally.md).

## Sources

- Architecture hub: `docs-site/architecture/index.html` (the four parts and what each never does)
- nthlayer-core: `src/nthlayer_core/cli.py:16-18` (`serve`, port 8000), `src/nthlayer_core/store.py:1-8` (store owned by core alone), `src/nthlayer_core/catalogue.py:1-5` (workers read manifests from core)
- nthlayer-workers: `src/nthlayer_workers/cli.py:33-35` (`serve`, `--core-url`), `:81-87` (`gate`)
- nthlayer-bench: `src/nthlayer_bench/cli.py:48-49` (`--core-url`)
- nthlayer-override-adapter: `src/nthlayer_override_adapter/cli.py:29-36` (`serve`), `config.py:80-86` (`core.url`), `app.py:52` (`CoreAPIClient`)
- nthlayer-common: `src/nthlayer_common/api_client.py:49` (default base URL)
- nthlayer: `demo/demo.sh:679-696` (core, then wait for `/health`), `:698` on (workers), `:771` (bench in `demo`); no override adapter in `demo.sh`
- nthlayer: `meta-package/pyproject.toml` (what `pip install nthlayer` pulls in)

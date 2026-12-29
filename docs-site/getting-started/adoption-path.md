# Adoption path

Adopt NthLayer in the order its parts depend on each other: the compiler first, because it needs nothing deployed, then the runtime, which reads what the compiler produced. Each phase is useful on its own, and you can stop at any of them.

## Phase 1: generate locally

Install only the compiler and run it on one service.

```bash
pip install nthlayer-generate
nthlayer validate checkout-api.yaml
nthlayer apply checkout-api.yaml --output-dir generated/checkout-api
```

```
generated/checkout-api/
├── alerts.yaml
├── backstage.json
├── dashboard.json
├── recording-rules.yaml
└── sloth/
    └── checkout-api.yaml
```

Load the rule files into Prometheus and the dashboard into Grafana, and compare them with what you run today. [Quick start](quick-start.md) walks through this with the example manifest, and [Your first service](first-service.md) through writing your own.

## Phase 2: generate in CI

Keep manifests next to the code and regenerate on every change. Nothing here needs a running NthLayer.

```yaml
- name: Generate reliability config
  run: |
    pip install nthlayer-generate==7.2.3
    nthlayer validate services/checkout-api.yaml
    nthlayer apply services/checkout-api.yaml --output-dir generated/checkout-api --skip backstage
    git diff --exit-code generated/
```

`validate` and `apply` exit 1 on a manifest that does not load. The `git diff` step fails when someone changed a manifest without committing the regenerated files; `backstage.json` is skipped because it carries a timestamp that changes every run. `apply --lint` also checks the generated alerts with [pint](https://github.com/cloudflare/pint), which must be installed. `apply` takes one manifest, so run it once per service.

## Phase 3: run the runtime

The runtime records decisions as verdicts and watches the error budgets your generated recording rules compute. Workers read `slo:error_budget_remaining:ratio` from Prometheus, so phase 1's rules must be loaded first.

1. **Core.** Start `nthlayer-core serve` (port 8000 by default) with `NTHLAYER_MANIFESTS_DIR` pointing at your manifests and `NTHLAYER_STORE_PATH` at its SQLite file. See [Core](../runtime/core.md).
2. **Workers.** Start `nthlayer-workers serve --core-url <core> --prometheus-url <prometheus>`. Its five modules run on timers and reach the record only through core. See [Workers](../runtime/workers.md).
3. **The deploy gate.** In your deploy pipeline, run:

    ```bash
    nthlayer-workers gate --service checkout-api --core-url http://core:8000
    ```

    It prints a JSON decision and exits 0 for `APPROVED` or `WARNING`, 2 for `BLOCKED`, and 1 when it could not evaluate. The thresholds come from the manifest's tier: a `critical` service blocks when 10% of its error budget is left; `standard` and `low` only warn. Start by logging the decision without failing the deploy, and enforce exit 2 once you trust it. See [Deploy protection](../protect/index.md).
4. **Operators.** Run `nthlayer-bench --core-url <core> --operator <name>` (or with a [core token](../runtime/bench.md#who-core-says-you-are)) for the case queue, and the [override adapter](../runtime/override-adapter.md) to bind human overrides to the verdicts they overturn.

To try phase 3 before deploying anything, [run the stack locally](run-locally.md).

## Sources

- nthlayer: `README.md:82-91` (start with the compiler, nothing deployed); `demo/demo.sh:62-65` and `docs/integration-testing.md:242-250` (observe's error budgets come from generate's recording rules); `demo/demo.sh:681-684` (core env vars), `:393-406` (workers serve), `:1087-1091` (gate)
- nthlayer-generate: `src/nthlayer_generate/demo.py:465-517` (apply, `--output-dir`, `--lint`); `src/nthlayer_generate/orchestration/handlers.py:52, 93, 146, 186, 356` (output files); validate and apply exit codes from nthlayer-generate 7.2.3, run 2026-12-28
- nthlayer-core: `src/nthlayer_core/cli.py:16-18` (serve, default port 8000); `src/nthlayer_core/server.py:87-108` (`NTHLAYER_STORE_PATH`, `NTHLAYER_MANIFESTS_DIR`)
- nthlayer-workers: `src/nthlayer_workers/cli.py:33-38` (serve flags), `:81-87` (gate flags), `:193-201`, `:276-281` (gate exit codes); `src/nthlayer_workers/measure/adapters/prometheus.py:249` (reads the error-budget series); `src/nthlayer_workers/observe/gate/evaluator.py:13-24` (thresholds from tier)
- nthlayer-common: `src/nthlayer_common/tiers.py:63-93` (critical blocks at 10%, standard and low advisory); `src/nthlayer_common/manifest/slo_series.py:69` (`ERROR_BUDGET_REMAINING`)
- nthlayer-bench: `src/nthlayer_bench/cli.py:48` (`--core-url`)

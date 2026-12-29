# Run the stack locally

`demo/demo.sh` in the [nthlayer repository](https://github.com/rsionnach/nthlayer) runs the whole system on one machine: core and workers on the host, Prometheus, Alertmanager, an OpenTelemetry collector and Grafana in Docker, and eight fake services that the scenario degrades. It runs every component from source checkouts, not from PyPI.

```
./demo/demo.sh {start|demo|scenario|reviewer|teardown}
```

## Prerequisites

- `docker`, `python3`, `curl`, `uv` and `jq` on your `PATH`. `start` checks for each and stops if one is missing.
- The component repos checked out **beside** `nthlayer`, in one parent directory: `nthlayer-core`, `nthlayer-workers`, `nthlayer-bench`, `nthlayer-common` and `nthlayer-generate`. The script finds them as `../<repo>` and runs each with `uv run --frozen`, from that repo's own lockfile.
- Free ports: 8000 (core, or set `CORE_PORT`), 3000 (Grafana, or set `NTHLAYER_TEST_GRAFANA_PORT`), 9090 (Prometheus), and 8001-8008 (the fake services).
- Optional: `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` or `NTHLAYER_MODEL` for real model calls. With none set, the demo uses a canned stub (`NTHLAYER_LLM_STUB=canned`), so runs are deterministic.

On Linux, a firewall that allows Docker traffic only on `docker0` stops Prometheus from scraping the fake services, and `start` names the targets that are down. Allow the compose network's subnet:

```bash
subnet=$(docker network inspect test_default -f '{{(index .IPAM.Config 0).Subnet}}')
sudo ufw allow from "$subnet" to any port 8001:8008 proto tcp
```

## Start

```bash
./demo/demo.sh start
```

In order, `start`:

1. Runs nthlayer-generate over the manifests in `demo/specs`, writing recording rules and dashboards. Workers read their error budgets from those rules and nothing else, so a manifest generate refuses fails the start.
2. Starts the Docker stack and waits until Prometheus has loaded every rule file and Grafana has stored every dashboard.
3. Starts the eight fake services and waits until Prometheus is scraping all of them.
4. Starts `nthlayer-core serve`, with `demo/specs` as its manifests and a SQLite store under `demo-output/`.
5. Starts `nthlayer-workers serve` with short intervals, and waits for its first heartbeat in core.

It refuses to run if a previous start is still running; run `teardown` first.

## Watch: the live view

```bash
./demo/demo.sh demo
```

This opens Grafana and Prometheus's graph of `slo:error_budget_remaining:ratio` in your browser, and runs `nthlayer-bench --core-url http://localhost:8000 --operator <you>` in the terminal (`q` quits). `<you>` is `$NTHLAYER_OPERATOR`, or your login name: Bench takes a reject or an approval only from a [named operator](../runtime/bench.md#who-core-says-you-are), and core records a hash of the name. It needs core to be answering.

## Run the scenario

In a second terminal:

```bash
./demo/demo.sh scenario
```

The scenario degrades the fake services in a cascading failure and follows the pipeline through core, in eight steps:

1. Portfolio health baseline.
2. Trigger the incident.
3. Detect the breach: measure records a `quality_breach` verdict for `fraud-detect`.
4. Explain the error budget.
5. Correlate: a correlation snapshot.
6. Respond and learn: a triage verdict and a case in the operator queue. **This step waits for you:** in bench, open the case and press `x` to reject respond's proposal, which records an override and resolves the case. Learn then writes the incident's retrospective. The wait is 600 seconds (`CASE_RESOLVE_WAIT`).
7. Deploy gate: `nthlayer-workers gate --service payment-api --tier critical` against the demo core.
8. Portfolio health after the incident.

`DEMO_PAUSE` sets the pause between steps (default 3 seconds). The scenario exits non-zero if any step failed and lists which.

To run it again, run `teardown` then `start` first. Measure records a breach only when an SLO moves into breach, so while `fraud-detect` is still breached from the last run, step 3 times out after 180 seconds.

`reviewer` is a separate demo: it replays archived records of NthLayer's own code-review gate as decisions of an ai-gate, and needs those records on disk (`R5_RECORDS_DIR`).

## Tear down

```bash
./demo/demo.sh teardown
```

This stops workers, core and the fake services, runs `docker compose down` (Prometheus has no volume, so its data goes too) and deletes `demo-output/`.

## Sources

- nthlayer: `demo/demo.sh:4` (subcommands), `:36-42` (`CORE_PORT`, Prometheus, `NTHLAYER_TEST_GRAFANA_PORT`), `:52-66` (sibling repos, `uv run --frozen`), `:86-99` (Docker services, fake services and ports), `:121-137` (model selection and canned stub), `:158-187` (prerequisite commands and directories), `:445-730` (`cmd_start`: generate, Docker, scrape wait, core with `NTHLAYER_STORE_PATH`/`NTHLAYER_MANIFESTS_DIR`, workers, heartbeat), `:393-406` (workers intervals), `:744-772` (`cmd_demo`), `:798-1165` (`cmd_scenario`: steps, `DEMO_PAUSE`, `CASE_RESOLVE_WAIT`, gate, failed-step exit), `:1193-1238` (`cmd_teardown`), `:1243-1290` (`reviewer`), `:1360-1374` (usage)
- nthlayer: `docs/integration-testing.md:198-286` (start guards, generate step, Grafana, live view, re-running the scenario), `:311-326` (Linux hosts)
- nthlayer: `demo/_paths.sh` (workspace root is the parent of the repo)
- nthlayer: `test/docker-compose.yml:7`, `:47` (Prometheus and Grafana ports)

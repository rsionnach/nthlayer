# Core

`nthlayer-core serve` runs tier 1: an HTTP API in front of a SQLite store. It is the only process that opens the store. Workers, bench and the override adapter read and write verdicts, assessments, cases and the rest through its routes, never through the file. Core never calls a model, and it never edits a verdict once written: there is no `PUT` or `PATCH` on `/verdicts`, and an outcome or override is stored as a new child verdict (see [Verdicts](../concepts/verdicts.md) and [Outcomes and overrides](../concepts/outcomes.md)).

## Install and start

```bash
pip install nthlayer-core
NTHLAYER_STORE_PATH=/var/lib/nthlayer/nthlayer.db \
NTHLAYER_MANIFESTS_DIR=/etc/nthlayer/manifests \
nthlayer-core serve --host 127.0.0.1 --port 8000
```

Startup output from nthlayer-core 4.6.1, run against the two example manifests in `docs-site/examples/`:

```
INFO:     Started server process [2041650]
INFO:     Waiting for application startup.
INFO:     Application startup complete.
INFO:     Uvicorn running on http://127.0.0.1:18731 (Press CTRL+C to quit)
INFO:     127.0.0.1:57064 - "GET /health HTTP/1.1" 200 OK
2026-12-20 22:08:47 [info     ] catalogue_loaded               count=2 directory=.../docs-site/examples
```

Two things are lazy. The store file is created on the first request that touches it, not at startup, and the manifest catalogue is loaded on the first request that needs it (the `catalogue_loaded` line above came from the first `GET /manifests`). A bad store path therefore shows up on the first real request, not when the process starts.

The repo also ships a container image: `ENTRYPOINT ["nthlayer-core", "serve"]`, listening on `0.0.0.0:8000`, with `NTHLAYER_STORE_PATH=/data/nthlayer.db` and `/data` as a volume.

To run the whole stack on one machine instead, see [Run the stack locally](../getting-started/run-locally.md).

## Configuration

Two flags and two environment variables. There is no config file.

| Setting | Default | What it does | Read at |
|---|---|---|---|
| `--host` | `0.0.0.0` | Address to bind. | `cli.py:17` |
| `--port` | `8000` | Port to bind. | `cli.py:18` |
| `NTHLAYER_STORE_PATH` | `nthlayer.db` | SQLite file. A relative path resolves against the working directory. SQLite adds `-wal` and `-shm` files beside it. | `server.py:90` |
| `NTHLAYER_MANIFESTS_DIR` | unset | Directory of OpenSRM manifests. Unset, missing or not a directory: the catalogue is empty and nothing fails. | `server.py:104` |

Set `NTHLAYER_MANIFESTS_DIR` to a path or leave it unset. An empty string is not the same as unset: it resolves to the working directory, and core loads whatever YAML is there.

Run one `nthlayer-core serve` per store file. The store opens SQLite in WAL mode with a 5 second busy timeout, which covers brief contention between threads, not two servers writing one file.

## Manifests and reload

Core loads every `*.yaml` and `*.yml` file at the top level of `NTHLAYER_MANIFESTS_DIR` (no subdirectories) and keys each by the manifest's `name`, not the filename. Workers read manifests from core's `/manifests` routes rather than from disk. Write the manifests as described in [OpenSRM](../concepts/opensrm.md); `nthlayer migrate-manifest` (from nthlayer-generate) upgrades a srm/v1 file.

Core does not watch the directory. After you add, change or delete a file, ask it to rescan:

```
$ curl -s -X POST http://127.0.0.1:18731/manifests/-/reload
{"changed":[],"total":2}
```

`changed` lists the services whose files were new, newer or deleted since the last scan; `total` is the catalogue size after it. Restarting core also reloads.

A file that fails to load is skipped with a `catalogue_load_failed` warning in the log, and its service is simply absent from `GET /manifests`. The API does not report it (opensrm-e3tz). A file edited into an invalid state keeps its previous, valid entry.

## HTTP API

All bodies are JSON. List routes take `limit` (default 100, capped at 1000). The full schema, with every field and error, is served at `GET /openapi.json` (OpenAPI 3.1) and checked in as [`docs/api/openapi.json`](https://github.com/rsionnach/nthlayer-core/blob/main/docs/api/openapi.json).

| Resource | Method and path | What it does |
|---|---|---|
| Health | `GET /health` | Returns `{"status":"ok"}`. |
| | `GET /openapi.json` | The API schema. |
| Verdicts | `POST /verdicts` | Store a verdict. 409 if the id exists. |
| | `GET /verdicts` | Filter by `service`, `type`, `created_after`, `created_before`; `order`. |
| | `GET /verdicts/{verdict_id}` | One verdict, with its outcome in effect. |
| | `GET /verdicts/{verdict_id}/ancestors` | Walk the lineage up (`max_hops`). |
| | `GET /verdicts/{verdict_id}/descendants` | Walk it down. |
| | `POST /verdicts/{verdict_id}/outcome` | Settle it: writes an `outcome_resolution` child. |
| | `POST /verdicts/{verdict_id}/override` | Record a human override as a child. Called by the override adapter and bench. |
| Assessments | `POST /assessments` | Store an observation that is not a decision (an SLO reading, a correlation snapshot). |
| | `GET /assessments` | Filter by `service`, `kind`. |
| Changes | `POST /changes` | Store a deploy, config, flag or infra change. Core sets `received_at`. |
| | `GET /changes` | Changes for one or more `service` params between `occurred_after` and `occurred_before` (all required), optional `environment`; paged with `offset`, `truncated`, `next_offset`. |
| Cases | `POST /cases` | Open a case on an underlying verdict (respond does this). |
| | `GET /cases` | Filter by `state`, `priority`, `service`. |
| | `GET /cases/{case_id}` | One case. |
| | `PUT /cases/{case_id}/lease` | Take a lease (`holder`, `expires_at`). Exactly one concurrent caller wins. |
| | `DELETE /cases/{case_id}/lease` | Release it. Any caller may. |
| | `PUT /cases/{case_id}/resolve` | Close it with a resolution verdict (`resolution_id`). |
| Change freezes | `POST /change-freezes` | Declare one (`name`, `declared_by`, `declared_at`, `active_from`, `active_until`). |
| | `GET /change-freezes` | Active freezes only. |
| | `PUT /change-freezes/{freeze_name}/lift` | Lift one early (`lifted_by`). |
| Heartbeats | `POST /heartbeats` | A component reports in (`component`, `instance_id`, optional `state`). |
| | `GET /heartbeats` | Every component with `health`: `healthy`, or `degraded` once older than `threshold` seconds (default 30). |
| Manifests | `GET /manifests` | Every loaded manifest. |
| | `GET /manifests/{service}` | One, or 404. |
| | `POST /manifests/-/reload` | Rescan the directory (above). |
| Suppressions | `POST /suppressions` | Workers record a verdict they suppressed, and why. |
| | `GET /suppressions` | Filter by `component`, `created_after`, `created_before`. |
| Component state | `PUT /component-state/{component}` | A worker saves its processing state after each cycle. |
| | `GET /component-state/{component}` | Read it back on restart. |
| Monitoring | `GET /monitoring/stuck-action-requests` | `action_request` verdicts older than `threshold` seconds (default 60) with no case: a sign case creation is failing. |

`POST /verdicts`, `/assessments` and `/changes` take either a bare record or a CloudEvents 1.0 envelope, detected by a top-level `specversion`. A malformed envelope is a 400, a bad record a 422. The response codes for verdicts are on the [Verdicts](../concepts/verdicts.md#posting-a-verdict-to-core) page.

## How the other parts reach it

Workers, bench and the override adapter all use nthlayer-common's `CoreAPIClient`, which maps one method to each route above. Workers and bench default to `--core-url http://localhost:8000`; the override adapter takes core's URL from `core.url` in its config file. See [Workers](workers.md), [Bench](bench.md) and [Override adapter](override-adapter.md).

## Health and logs

`GET /health` answers `{"status":"ok"}` whenever the process is serving. It does not open the store or the catalogue, so it says the server is up, not that the store is writable. For the rest of the system, `GET /heartbeats` shows which components have reported recently, and `GET /monitoring/stuck-action-requests` should normally return `{"count":0,"stuck":[]}`.

Logs go to standard output and error: uvicorn's access log, plus structured events such as `catalogue_loaded`, `catalogue_changed`, `catalogue_load_failed` and `core_store_error`. A store error is logged in full, while the client gets a generic `500 internal_error` with no SQLite detail.

## Limits

- **No authentication, authorization or TLS.** Any client that can reach the port can write verdicts and override them. Bind to `127.0.0.1`, or put core behind a reverse proxy that handles auth and TLS.
- **One process, one SQLite file.** No replication or clustering. Back up the file (with its WAL) yourself.
- **Nothing prunes the store.** The store defines retention windows (verdicts and cases 365 days, assessments, lifted freezes and suppressions 90, heartbeats 1; deploy changes are never pruned), but `nthlayer-core serve` never runs that routine, so the store grows until you prune it (opensrm-inf4).
- **Manifest load failures are only in the log** (opensrm-e3tz).
- **Dependencies lose detail.** The catalogue serves each dependency as name, type and critical only, so guarantees declared on a dependency do not reach workers (opensrm-sxur).

Install, troubleshooting and deployment notes in more depth: [nthlayer-core `docs/deploying.md`](https://github.com/rsionnach/nthlayer-core/blob/main/docs/deploying.md).

## Sources

- nthlayer-core: `src/nthlayer_core/cli.py:12-19` (`serve`, `--host`, `--port`, `--version`), `:26-29`
- nthlayer-core: `src/nthlayer_core/server.py:1-10` (no PUT/PATCH on verdicts, outcomes as children), `:61-77` (store errors logged, generic 500), `:87-92` (`NTHLAYER_STORE_PATH`, lazy store), `:101-107` (`NTHLAYER_MANIFESTS_DIR`, lazy catalogue), `:139-186` (CloudEvents detection, 400/422), `:216` (`LIMIT_CAP`), `:267-279` (health, OpenAPI), `:559-566` (override used by the adapter), `:693-705` (assessment filters), `:726-734`, `:798-860` (changes), `:887-1046` (cases, lease, resolve), `:1048-1121` (freezes; GET returns active only), `:1123-1152` (heartbeats, 30 s threshold), `:1156-1179` (manifests, reload), `:1182-1224` (suppressions), `:1227-1274` (component state), `:1276-1286` (stuck action requests), `:1293-1337` (route table), `:1342-1343` (uvicorn)
- nthlayer-core: `src/nthlayer_core/catalogue.py:176-183` (dependencies served as name, type, critical)
- nthlayer-core: `src/nthlayer_core/catalogue.py:50-62` (top-level `*.yaml`/`*.yml`, keyed by name), `:64-100` (`poll`: new, changed, deleted), `:114-128` (failed file skipped with a warning)
- nthlayer-core: `src/nthlayer_core/store.py:279-292` (WAL, busy timeout), `:1336-1349` (`DEFAULT_RETENTION`; no `changes` entry), `:1412` (`run_retention`; no caller in `server.py` or `cli.py`)
- nthlayer-core: `src/nthlayer_core/store.py:1154-1175` (heartbeat health)
- nthlayer-core: `Dockerfile:38-46` (image store path, volume, entrypoint, port)
- nthlayer-core: `docs/deploying.md:185-198` (empty `NTHLAYER_MANIFESTS_DIR`), `:322-336` (no auth or TLS; reverse proxy)
- nthlayer-common: `src/nthlayer_common/api_client.py:49` (default base URL), `:187-425` (one client method per route)
- nthlayer-workers: `src/nthlayer_workers/cli.py:34`; nthlayer-bench: `src/nthlayer_bench/cli.py:48` (`--core-url` default)
- nthlayer-workers: `src/nthlayer_workers/respond/worker.py` (`create_case`, `resolve_case`); nthlayer-bench: `src/nthlayer_bench/sre/remediation_reject.py` (`apply_override`, `resolve_case`); nthlayer-override-adapter: `src/nthlayer_override_adapter/emission.py` (`apply_override`), `config.py:80-86` (`core.url`)
- Real output: nthlayer-core 4.6.1 from PyPI (`uvx --from nthlayer-core==4.6.1`), `NTHLAYER_MANIFESTS_DIR=docs-site/examples`
- Beads: opensrm-e3tz, opensrm-sxur

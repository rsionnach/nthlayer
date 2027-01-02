---
sources:
  path:
    - nthlayer-core/docs/deploying.md
    - nthlayer-core/docs/api/openapi.json
    - nthlayer-core/Dockerfile
  symbol:
    - nthlayer-core/src/nthlayer_core/auth.py::resolve_auth
    - nthlayer-core/src/nthlayer_core/server.py::ready
    - nthlayer-core/src/nthlayer_core/server.py::whoami
    - nthlayer-core/src/nthlayer_core/server.py::get_events
    - nthlayer-core/src/nthlayer_core/server.py::get_verdict_referrers
    - nthlayer-core/src/nthlayer_core/server.py::post_lease
    - nthlayer-core/src/nthlayer_core/server.py::put_component_state
    - nthlayer-core/src/nthlayer_core/server.py::retention_interval
  env:
    - nthlayer-core:NTHLAYER_STORE_PATH
    - nthlayer-core:NTHLAYER_MANIFESTS_DIR
    - nthlayer-core:NTHLAYER_CORE_TOKENS_FILE
    - nthlayer-core:NTHLAYER_RETENTION_INTERVAL_SECONDS
  command:
    - nthlayer-core:nthlayer-core serve --host --port --insecure-no-auth
---

# Core

`nthlayer-core serve` runs tier 1: an HTTP API in front of a SQLite store. It is the only process that opens the store. Workers, bench and the override adapter read and write verdicts, assessments, cases and the rest through its routes, never through the file. Core never calls a model, and it never edits a verdict once written: there is no `PUT` or `PATCH` on `/verdicts`, and an outcome or override is stored as a new child verdict (see [Verdicts](../concepts/verdicts.md) and [Outcomes and overrides](../concepts/outcomes.md)).

## Install and start

```bash
pip install nthlayer-core
NTHLAYER_STORE_PATH=/var/lib/nthlayer/nthlayer.db \
NTHLAYER_MANIFESTS_DIR=/etc/nthlayer/manifests \
nthlayer-core serve --host 127.0.0.1 --port 8000
```

Startup output from nthlayer-core 5.7.0, run against the two example manifests in `docs-site/examples/`:

```
[info     ] core_auth_open_loopback        host=127.0.0.1
INFO:     Started server process [303068]
INFO:     Waiting for application startup.
INFO:     Application startup complete.
INFO:     Uvicorn running on http://127.0.0.1:18731 (Press CTRL+C to quit)
[info     ] core_retention_run             deleted={'verdicts': 0, 'assessments': 0, ...}
[info     ] catalogue_loaded               count=2 directory=.../docs-site/examples
```

The manifest catalogue is loaded on the first request that needs it: the `catalogue_loaded` line above came from the first `GET /manifests/checkout-api`. A bad store path does not stop the start either. Ask `GET /ready`, which reads the store, before you send traffic.

The repo also ships a container image: `ENTRYPOINT ["nthlayer-core", "serve"]`, listening on `0.0.0.0:8000`, with `NTHLAYER_STORE_PATH=/data/nthlayer.db` and `/data` as a volume. Because it listens beyond the machine, it needs a tokens file to start: see [Authentication](#authentication).

To run the whole stack on one machine instead, see [Run the stack locally](../getting-started/run-locally.md).

## Configuration

Three flags and four environment variables. There is no config file.

| Setting | Default | What it does |
|---|---|---|
| `--host` | `127.0.0.1` | Address to bind. Anything but loopback needs a tokens file or `--insecure-no-auth`. |
| `--port` | `8000` | Port to bind. |
| `--insecure-no-auth` | off | Admit every caller without a token, on any address. Logged as a warning at startup. |
| `NTHLAYER_STORE_PATH` | `nthlayer.db` | SQLite file. A relative path resolves against the working directory. SQLite adds `-wal` and `-shm` files beside it. |
| `NTHLAYER_MANIFESTS_DIR` | unset | Directory of OpenSRM manifests. Unset, missing or not a directory: the catalogue is empty and nothing fails. |
| `NTHLAYER_CORE_TOKENS_FILE` | unset | JSON file of token hashes, principals and roles. A file that cannot be read or is malformed stops the start. |
| `NTHLAYER_RETENTION_INTERVAL_SECONDS` | `86400` | Seconds between [retention](#retention) runs. `0` turns them off. |

Set `NTHLAYER_MANIFESTS_DIR` to a path or leave it unset. An empty string is not the same as unset: it resolves to the working directory, and core loads whatever YAML is there.

Run one `nthlayer-core serve` per store file. The store opens SQLite in WAL mode with a 5 second busy timeout, which covers brief contention between threads, not two servers writing one file.

## Authentication

With no tokens file, core serves only its own machine, and every caller is `anonymous` with every role. To serve other machines, give it a tokens file; without one it refuses to start:

```
$ nthlayer-core serve --host 0.0.0.0
nthlayer-core: refusing to bind 0.0.0.0 without authentication: set NTHLAYER_CORE_TOKENS_FILE, bind 127.0.0.1, or pass --insecure-no-auth
```

The file holds the SHA-256 of each token, never the token, and is read at startup:

```json
{"tokens": [
  {"sha256": "<sha256 of the workers token>", "principal": "workers", "roles": ["writer"]},
  {"sha256": "<sha256 of another token>", "principal": "bench-alice", "roles": ["operator"]}
]}
```

Every request then sends `Authorization: Bearer <token>`. Workers, bench and the override adapter take theirs from `NTHLAYER_CORE_TOKEN`.

| Role | May call | Give it to |
|---|---|---|
| `reader` | `GET` routes | Dashboards, scripts that only look |
| `writer` | Every route, but may not post an `approval` | Workers, the override adapter, `nthlayer-workers gate` |
| `operator` | Every route, approvals included | A person at bench |

A missing or unknown token gets 401, and a role that does not allow the call gets 403. `GET /health` and `GET /ready` need no token. `GET /whoami` says who core takes you for.

Core stamps the caller's principal on what it stores, as `recorded_by`, and replaces any `recorded_by` the body carried. That stamp is what makes an approval count: see [Who can approve](workers.md#who-can-approve). Core speaks plain HTTP, so put TLS in front of it before a token crosses a network. How to make tokens, and the full rules: [core's authentication reference](https://github.com/rsionnach/nthlayer-core/blob/main/docs/deploying.md#authentication).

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
| Health | `GET /health` | Returns `{"status":"ok"}` while the process runs. |
| | `GET /ready` | Reads the store. 503 `not_ready` when it cannot. |
| | `GET /whoami` | The caller's `principal`, `roles` and the `auth` mode. |
| | `GET /openapi.json` | The API schema. |
| Verdicts | `POST /verdicts` | Store a verdict. An outcome or override child is refused: use the two routes below. |
| | `GET /verdicts` | Filter by `service`, `type`, `created_after`, `created_before`; `order`. |
| | `GET /verdicts/{verdict_id}` | One verdict, with its outcome in effect. |
| | `GET /verdicts/{verdict_id}/ancestors` | Walk the lineage up (`max_hops`). |
| | `GET /verdicts/{verdict_id}/descendants` | Walk it down. |
| | `GET /verdicts/{verdict_id}/referrers` | The verdicts whose `relations` name this one, oldest first (from 5.9.0). See [What names a verdict](#what-names-a-verdict). |
| | `POST /verdicts/{verdict_id}/outcome` | Settle it: writes an `outcome_resolution` child. |
| | `POST /verdicts/{verdict_id}/override` | Record a human override as a child. Called by the override adapter and bench. |
| | `GET /verdicts/-/noncanonical` | Per producer, how many verdicts core accepted that nthlayer-common's own reader refuses. |
| Assessments | `POST /assessments` | Store an observation that is not a decision (an SLO reading, a correlation snapshot). |
| | `GET /assessments` | Filter by `service`, `kind`. |
| | `GET /assessments/{assessment_id}` | One assessment. |
| Changes | `POST /changes` | Store a deploy, config, flag or infra change. Core sets `received_at`. |
| | `GET /changes` | Changes for one or more `service` params between `occurred_after` and `occurred_before` (all required), optional `environment`; paged with `offset`, `truncated`, `next_offset`. |
| Cases | `POST /cases` | Open a case on an underlying verdict (respond does this). |
| | `GET /cases` | Filter by `state`, `priority`, `service`. `state=open` (from 5.8.0) is every case not resolved; an older core answers it with an empty list. A case whose lease has expired counts as `pending`. |
| | `GET /cases/{case_id}` | One case. |
| | `PUT /cases/{case_id}/lease` | Take a lease (`holder`, `expires_at`). Exactly one concurrent caller wins. |
| | `DELETE /cases/{case_id}/lease` | Release it. Any caller may. |
| | `PUT /cases/{case_id}/resolve` | Close it with a resolution verdict (`resolution_id`). |
| Change feed | `GET /events` | What was stored, in order, after a cursor. See [The change feed](#the-change-feed). |
| Leases | `POST /leases/{name}` | Take a named lease, or renew your own (`holder`, `ttl_seconds`). 409 while another holder has it. |
| | `GET /leases/{name}` | Who holds it, or 404. |
| | `DELETE /leases/{name}` | Give it up. Only its holder may. |
| Change freezes | `POST /change-freezes` | Declare one (`name`, `declared_by`, `declared_at`, `active_from`, `active_until`). |
| | `GET /change-freezes` | Active freezes only. |
| | `PUT /change-freezes/{freeze_name}/lift` | Lift one early (`lifted_by`). |
| Heartbeats | `POST /heartbeats` | A component reports in (`component`, `instance_id`, optional `state`). |
| | `GET /heartbeats` | Every component with `health`: `healthy`, or `degraded` once older than `threshold` seconds (default 30). |
| Manifests | `GET /manifests` | Every loaded manifest. An SLO that declares a latency bound carries it as `threshold_ms` (from 5.9.0). When its `slo_type` is `latency`, `target` is the percentage of requests to finish within that bound: 99.0 and 300.0 mean 99% within 300 ms. |
| | `GET /manifests/{service}` | One, or 404. |
| | `POST /manifests/-/reload` | Rescan the directory (above). |
| Suppressions | `POST /suppressions` | Workers record a verdict they suppressed, and why. |
| | `GET /suppressions` | Filter by `component`, `created_after`, `created_before`. |
| Component state | `PUT /component-state/{component}` | A worker saves its processing state after each cycle. Optional `lease` and `holder` (from 5.9.0): see [Saving under a lease](#saving-under-a-lease). |
| | `GET /component-state/{component}` | Read back by the process that takes the module's lease. |
| Monitoring | `GET /monitoring/stuck-action-requests` | `action_request` verdicts older than `threshold` seconds (default 60) with no case: a sign case creation is failing. |

`POST /verdicts`, `/assessments` and `/changes` take either a bare record or a CloudEvents 1.0 envelope, detected by a top-level `specversion`. A malformed envelope is a 400, a bad record a 422. So is a record core could not send back: one with NaN or Infinity, text that is not valid Unicode, or more than 512 levels of nesting (from 5.7.1). Sending a stored id again with the same content is a 200 that writes nothing, so a retry is safe; with different content it is a 409. The response codes for verdicts are on the [Verdicts](../concepts/verdicts.md#posting-a-verdict-to-core) page.

## What names a verdict

`GET /verdicts/{verdict_id}/referrers` (nthlayer-core 5.9.0 or later) returns every verdict whose `relations` name this one: an operator's note by `annotates`, an outcome by `outcome_of`, an override by `reverses` and `outcome_of`, an autonomy change by `cause`. `kinds` keeps only the relations you name, repeated or comma-separated: `annotates`, `cause`, `evidence`, `outcome_of`, `reverses`, `trigger`. With an override and a note stored on `vrd-1`, the note posted with the `annotates` relation and no `parent_ids`:

```
$ curl -s 'http://127.0.0.1:18731/verdicts/vrd-1/referrers' | jq -c '[.[].id]'
["note-1","override-vrd-1"]
$ curl -s 'http://127.0.0.1:18731/verdicts/vrd-1/referrers?kinds=annotates' | jq -c '[.[].id]'
["note-1"]
```

It does not read `parent_ids`: that is the chain, which `/descendants` walks. So `/descendants` leaves out this note, which has no parent. It does return the notes that Bench 1.19.2 writes, because they name the verdict both ways. Records from older releases have only `parent_ids`, so look for them with `/descendants`: notes from a Bench before 1.12.4, outcomes written by a core before 4.2.0, and autonomy changes from workers before 5.0.0. A core before 4.3.0 wrote an override onto the verdict itself, so neither route lists it: that verdict's `derived.reversed` is `true`.

The list takes no `limit`. An id that no verdict names is an empty list, even when core has no such verdict. So is an assessment's id, even when a verdict names it as `evidence`: only relations to a verdict count. An unknown kind is a 422.

## The change feed

Every verdict, assessment and case core stores adds a row to one feed, and so does a case's lease, release or resolve. `GET /events?after=<seq>` returns the rows after a cursor, oldest first:

```
$ curl -s 'http://127.0.0.1:18731/events?after=0&limit=1'
{"events":[{"seq":1,"kind":"assessment","id":"asm-2026-12-30-c93c8360-00001","op":"created","at":"2026-12-30T15:28:33.720973+00:00"}],"next":1,"last_seq":13}
```

Pass `next` as the following call's `after`. Rows are numbered in the order they were committed, so a reader that keeps its cursor misses none.

| Parameter | What it does |
|---|---|
| `after` | Return rows with a greater `seq`. `0` reads from the start. |
| `kinds` | Only these kinds (`verdict`, `assessment`, `case`), repeated or comma-separated. |
| `include=record` | Add each row's stored record (nthlayer-core 5.7.0 or later). |
| `wait` | With nothing to return, hold the call up to this many seconds (at most 30) and answer as soon as a row lands. |
| `limit` | Most rows to return, at most 1000. |

`last_seq` is the newest row's number. A cursor above it means the store was replaced by an older copy, not that you are caught up. Correlate, respond and learn read their records this way: see [How modules get their work](workers.md#how-modules-get-their-work).

## Leases

A named lease lets several processes agree on which of them runs something. Core decides by its own clock, in one transaction, so of two processes that ask at once exactly one gets it:

```
$ curl -s http://127.0.0.1:18731/leases/workers:correlate
{"name":"workers:correlate","holder":"workers-1/bb6d429017d0","acquired_at":"2026-12-30T15:28:33.027773+00:00","renewed_at":"2026-12-30T15:28:33.027773+00:00","expires_at":"2026-12-30T15:29:03.027773+00:00"}
```

Workers takes one per module, named `workers:<module>`, and runs the module only while it holds it. See [More than one process](workers.md#more-than-one-process). A lease on a case is separate: that one says which operator is deciding it.

### Saving under a lease

From nthlayer-core 5.9.0, `PUT /component-state/{component}` takes `lease` and `holder`. Core then stores the state only if that holder has that lease at the moment it writes. Otherwise it answers 409, stores nothing, and says who has the lease now (`holder` and `expires_at` are `null` when no one does):

```
$ curl -s -X PUT 'http://127.0.0.1:18731/component-state/correlate?lease=workers:correlate&holder=workers-2/bbb' -d '{"cursor":41}'
{"error":"lease_not_held","detail":{"name":"workers:correlate","holder":"workers-1/aaa","expires_at":"2027-01-02T10:14:33.140556+00:00"}}
```

A process that lost its lease therefore cannot overwrite what its successor saved, unless it takes the lease again: `holder` names a process, not one term of the lease, so a save it began in its first term is then accepted. Give each process its own `holder`, and read the state back after taking a lease, before the first save. Each refusal is logged as `component_state_lease_not_held`. Give both parameters or neither: one alone is a 422. A save does not renew the lease, and a save that names no lease is not checked. A core older than 5.9.0 ignores both parameters and stores the state unchecked. Workers 9.6.0 does not name its lease yet (opensrm-e1ku7).

## Retention

Core prunes its store once at startup and then daily, or every `NTHLAYER_RETENTION_INTERVAL_SECONDS`:

| Records | Kept for |
|---|---|
| Verdicts, cases | 365 days |
| Assessments, suppressions, lifted change freezes | 90 days |
| Heartbeats | 1 day |
| Deploy and config changes, active freezes | Not pruned |

An older verdict is kept while a stored case was opened on it, or while a kept verdict still reaches it, through `parent_ids` or an `outcome_of`, `reverses`, `annotates` or `cause` relation. So a lineage does not lose its beginning. Each run logs `core_retention_run` with what it deleted. A run that fails logs `core_retention_failed`, and the next one tries again.

## How the other parts reach it

Workers, bench and the override adapter all use nthlayer-common's `CoreAPIClient`, which has a method for most of the routes above (6.7.2 has none for `/referrers`, and its state save cannot name a lease: opensrm-pj5h5). Workers and bench default to `--core-url http://localhost:8000`; the override adapter takes core's URL from `core.url` in its config file. See [Workers](workers.md), [Bench](bench.md) and [Override adapter](override-adapter.md).

## Health and logs

Use `GET /health` as the liveness probe and `GET /ready` as the readiness probe. `/health` answers whenever the process is serving. `/ready` also reads the store, and says how many manifests are loaded:

```
$ curl -s http://127.0.0.1:18731/ready
{"status":"ready","checks":{"store":"ok","catalogue":{"manifests":2,"directory":".../docs-site/examples"}}}
```

An empty catalogue does not make core unready, so check that number yourself after a deploy. For the rest of the system, `GET /heartbeats` shows which components have reported recently, and `GET /monitoring/stuck-action-requests` should normally return `{"count":0,"stuck":[]}`.

Logs go to standard output and error: uvicorn's access log, plus structured events such as `catalogue_loaded`, `catalogue_changed`, `catalogue_load_failed` and `core_store_error`. With a tokens file, every write is also logged as `core_write` with its principal. A store error is logged in full, while the client gets a generic `500 internal_error` with no SQLite detail.

## Limits

- **No TLS, rate limits, token expiry or SSO.** Tokens are static, and core speaks plain HTTP. Put a reverse proxy in front of it.
- **One process, one SQLite file.** No replication or clustering. Back up the file (with its WAL) yourself.
- **Manifest load failures are only in the log** (opensrm-e3tz).

Install, troubleshooting and deployment notes in more depth: [nthlayer-core `docs/deploying.md`](https://github.com/rsionnach/nthlayer-core/blob/main/docs/deploying.md).

## Sources

- nthlayer-core 5.7.0: `src/nthlayer_core/cli.py` (`build_parser`: `serve` and its three flags)
- nthlayer-core 5.7.0: `src/nthlayer_core/auth.py` (`resolve_auth`: when core refuses to start; roles; `recorded_by`), `docs/deploying.md` (Authentication, Environment variables)
- nthlayer-core 5.7.0: `src/nthlayer_core/server.py` (route table; `ready`, `whoami`, `get_events`, `post_lease`, `delete_lease`, `get_lease`; `NTHLAYER_STORE_PATH`, `NTHLAYER_MANIFESTS_DIR`; `retention_interval`, `run_retention_once`), `docs/api/openapi.json` (every route, parameter and status code above)
- nthlayer-core 5.7.0: `src/nthlayer_core/store.py` (WAL and busy timeout; `DEFAULT_RETENTION`; which verdicts a run keeps; heartbeat health)
- nthlayer-core 5.7.0: `src/nthlayer_core/catalogue.py` (top-level `*.yaml` and `*.yml`, keyed by name; reload; a failed file skipped with a warning)
- nthlayer-core 5.7.0: `Dockerfile` (image store path, volume, entrypoint, address)
- nthlayer-common 6.7.0: `src/nthlayer_common/api_client.py` (default base URL, `NTHLAYER_CORE_TOKEN`)
- nthlayer-workers: `src/nthlayer_workers/respond/worker.py` (`create_case`, `resolve_case`); nthlayer-bench: `src/nthlayer_bench/sre/remediation_reject.py` (`apply_override`, `resolve_case`); nthlayer-override-adapter: `src/nthlayer_override_adapter/emission.py` (`apply_override`), `config.py` (`core.url`)
- Output: published nthlayer-core 5.7.0 with published nthlayer-workers 9.1.0, `NTHLAYER_MANIFESTS_DIR` = `docs-site/examples`, with and without a tokens file, run 2026-12-30
- nthlayer-core 5.8.0: `docs/api/openapi.json` (`GET /cases`: `state=open`, a lapsed lease), `docs/architecture.md` ("What no response could carry"); `GET /cases?state=open` run on published 5.8.0, 2027-01-01
- nthlayer-core 5.9.0: `docs/api/openapi.json` (`GET /verdicts/{verdict_id}/referrers`; `lease` and `holder` on `PUT /component-state/{component}`), `docs/architecture.md` (`threshold_ms` in `/manifests`), `src/nthlayer_core/store.py` (`_mark_kept_verdicts`: which older verdicts are kept); every 5.9.0 behaviour above run on published 5.9.0 with `docs-site/examples`, 2027-01-02
- nthlayer-common 6.7.2: `src/nthlayer_common/api_client.py` (a method for most routes; `put_component_state` takes no lease; no referrers method)
- Beads: opensrm-e3tz, opensrm-e1ku7, opensrm-pj5h5

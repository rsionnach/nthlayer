# Decision: workers as event-triggered reconcilers with leases

**Status:** PROPOSED 2026-12-20, awaiting Rob. Nothing here applies until it
is DECIDED; the implementation beads are filed deferred under epic opensrm-emlf.

**Context:** the docs restructure (opensrm-wwfc.2, checkpoint 4) wrote the
workers operator page from the published 5.7.1 package and found that the
whole tier is one process running ten jobs on timers, that only one such
process may run per core (opensrm-8e06), and that correlate can miss a burst.
Rob asked for the implementation that best matches industry practice.

## How workers runs today

- **One loop, serial.** `ModuleRunner` (`nthlayer-workers/src/nthlayer_workers/runner.py:190-215`)
  ticks every second and, for each registered module whose interval has
  passed, awaits `process_cycle` **in turn**. A slow cycle (a respond LLM
  call, a drift query) delays every module behind it, measure included.
- **Ten jobs on timers** (`cli.py:40-78`): collect 60 s, drift 1800 s,
  topology 86400 s, correlate 10 s, topology drift 3600 s, contract 3600 s,
  measure 60 s, outcome 60 s, retrospective 30 s, respond 30 s.
- **The pattern inside each module is already right.** restore state, run a
  cycle, persist state to core (`runner.py:1-16`). That is a reconciler with a
  durable checkpoint, the shape Kubernetes controllers use.
- **Cursors are timestamps.** Correlate pages verdicts with
  `created_after=<last created_at>` (`correlate/worker.py:112-141`); core orders
  by `created_at, id` (`nthlayer-core/src/nthlayer_core/store.py:599-633`).
  Assessments are read newest first with a `LIMIT` and no cursor
  (`store.py:908`), which is the newest-100 window opensrm-8e06 records. A
  timestamp cursor also skips a row committed after a later-stamped one.
- **Single instance by contract.** Respond owns its incidents in memory
  (`respond/worker.py:1-12`) and takes no lease, so a second process opens
  duplicate incidents (`respond/worker.py:258`, opensrm-8e06).
- **Core already has the primitives this needs, for cases only:** an atomic
  lease (`store.py:187-188`, `acquire_lease` at `:1017`), exposed over HTTP but
  called by no workers or bench code at main (only `nthlayer-common`'s
  `api_client.py` wraps it), WAL
  mode with `BEGIN IMMEDIATE` writes (`store.py:271-288`), and
  `component_state` for checkpoints.

Timers are not the fault. Three things are missing: a way to be woken by a
change rather than a clock, a way for more than one process to run safely, and
writes that are safe to repeat.

## Decision

Keep the reconciler shape. Make it **level-triggered, event-woken and
leader-elected**, the Kubernetes controller pattern, built on core with no new
infrastructure.

1. **Core publishes a change feed.** Every verdict, assessment and case write
   takes a monotonic `seq` from one counter, assigned inside the write
   transaction. `GET /events?after=<seq>&kinds=<...>&wait=<s>` returns the
   rows after `seq` in order, long-polling up to `wait` seconds when there are
   none. Core is the single writer, so this is a transactional outbox at almost
   no cost, and the sequence cannot skip a committed row the way a timestamp
   can.
2. **Modules split by trigger.**
   - **Pull-from-the-world jobs stay on timers:** observe's collect, drift and
     topology, and measure. They query Prometheus, and a periodic pull is the
     correct model there.
   - **React-to-core jobs consume the feed:** correlate, respond and learn.
     Each keeps a `seq` cursor in `component_state`, wakes when the feed
     returns rows, and still runs a slow **resync** on a timer (level-triggered
     safety net: if an event is missed or a module was down, the resync
     reconciles from current state). This is the situation-shaped trigger with
     a fallback for upstream degradation that the workers design already
     asks for.
3. **Leases in core for modules.** Generalise the case lease, first fixing how it compares time: lease expiry
   is stored as sent and compared as text, so a non-UTC offset grants a lease
   twice (architecture review 2026-12-20; canonicalise with `utc_key`, as
   `/changes` already does). Then: one lease per
   module (later per module and service shard) with an expiry and renewal,
   exposed as `POST /leases/{name}` acquire/renew and `DELETE` release. A
   module runs only while it holds its lease. Any number of workers processes
   may run; one holds each lease, and a standby takes over within the lease
   window after a crash. opensrm-8e06's one-process rule goes away.
4. **Idempotent writes.** Incident, snapshot and child-verdict ids are derived
   deterministically from their inputs (trigger ids, window, parent), and core
   treats a repeated `put` with the same id and content as success. A retry,
   a takeover mid-cycle or a resync can then never create a duplicate.
5. **Modules run as independent tasks.** The runner gives each module its own
   asyncio task, so a slow respond cycle no longer delays measure, and
   `nthlayer-workers serve --modules respond,learn` selects which modules a
   process runs. The default stays all modules in one process, so the demo and
   small installs are unchanged.

## Canonical alternatives, and why not now

- **A message broker (Kafka, NATS, Redis Streams).** The standard answer at
  scale, but core is one SQLite process and the only writer, so a broker adds
  a second source of truth and an operational dependency for no gain today.
  The `/events` API is the seam: a broker can back it later without changing
  any worker.
- **A durable workflow engine (Temporal, Restate).** Fits respond's propose,
  approve, execute flow, a long-running human-in-the-loop workflow, and is
  worth revisiting for respond alone. Too heavy for the other modules, and it
  would move incident state out of core.
- **A stream-processing dataflow (Bytewax), the v2 plan for correlation**
  (front-door `CLAUDE.md`, v1.5 vs v2 table). Compatible with this decision:
  a dataflow would read the same `/events` feed as its source. It stays
  optional and later.
- **One process per module (separate Deployments).** Gives isolation, but the
  same image with `--modules` gives it too, without five packages to release.
- **Shorter intervals.** Cuts latency and multiplies empty polls; fixes none
  of single-instance, burst loss or serial blocking.
- **Push from core to workers (webhooks).** Needs core to know its consumers
  and retry them; a pull feed with long-polling keeps core passive, which is
  its role.

## What's routed to no-ops

Until the beads land, nothing changes: timers, one process per core,
timestamp cursors and the newest-100 read all stay, and the workers page keeps
saying so (opensrm-8e06). Sharding leases by service is deferred to after
per-module leases; the epic carries it as a note, not a bead.

## When the decision unwinds

- If core moves off a single SQLite writer, back `/events` with a broker or a
  database change stream; the worker side stays.
- If respond adopts a workflow engine, respond leaves the feed and leases for
  that engine's own; the other modules stay.

## Cross-references

- Epic opensrm-emlf (deferred until DECIDED), its beads in work order:
  - core: opensrm-8fn6 (change feed), opensrm-s85o (module leases),
    opensrm-rmf9 (idempotent put)
  - common: opensrm-4m8e (client feed iterator and lease helpers)
  - workers: opensrm-xko6 (independent tasks, `--modules`), opensrm-iibu
    (feed consumers with resync), opensrm-6aww (leases, deterministic ids)
  - front door: opensrm-24jv (docs and hub)
- opensrm-8e06 (workers runtime gaps), opensrm-inf4 (core retention and
  health: retention must keep `seq` order and not prune rows a cursor has not
  passed).
- Front-door pages to update when it lands: `docs-site/runtime/workers.md`,
  `docs-site/runtime/core.md` (new routes), the hub's
  `docs-site/architecture/inside-workers.html`.
- Order of work: core and common first, gated and released, then workers
  (root `CLAUDE.md`, "Cross-repo beads: gate the shared repo first").

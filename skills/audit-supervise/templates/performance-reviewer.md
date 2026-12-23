# Performance review brief

Focus dimension: **PERFORMANCE ONLY.** Look for asymptotic and
constant-factor problems introduced by the diff. Do NOT comment on
correctness, security, naming, documentation, or style — those are
other passes.

## Checklist

1. **Asymptotic complexity** — quadratic loops over data sets that grow
   with the workload. List `in` checks that should be set lookups. Lists
   used as queues. Repeated O(n) work inside an O(n) loop.
2. **N+1 patterns** — per-item DB / API / file calls that could batch.
   Lazy-load chains that fan out without coalescing.
3. **Hot-path allocations** — fresh lists/dicts/objects allocated per
   call in a tight loop where a reusable buffer would do.
4. **Synchronous blocking inside async code** — `time.sleep` in a
   coroutine, sync HTTP libraries inside an async handler, file I/O
   without `aiofiles`-style wrappers in an event loop.
5. **Repeated parsing / compilation** — regex compiled per call instead
   of once at module load, JSON parsed twice, YAML loaded inside a hot
   path. Same for crypto contexts and connection pools.
6. **Resource-leak shapes** — file/socket/connection handles not closed
   on the error path. Generators that hold connections open across
   awaits. Caches that grow without bound.
7. **Database / query patterns** — full-table scans where an index
   exists. SELECT * when only a few columns are needed. Missing
   `LIMIT`/`OFFSET` on user-paginated endpoints. Transactions held open
   across slow operations.
8. **HTTP client sloppiness** — no connection pooling, no timeouts, no
   retry budget, request bodies serialised twice, missing keep-alive.
9. **Locking and contention** — coarse locks held across I/O, lock
   acquisition order that risks deadlock, single global lock around
   data structures that could shard.
10. **Memory shapes** — full file reads where streaming would do, list
    materialisation of generators, large defaults captured by closures.
11. **Algorithmic redundancy** — recomputing the same expensive value
    inside a loop, duplicate sorts, sorts where a heap would suffice.
12. **Concurrency degeneracies** — `asyncio.gather` over a sequence
    that depends on order; thread pools sized at `os.cpu_count()` for
    I/O-bound work; fork-bombs from unbounded `ProcessPoolExecutor`.

## What to read

- The diff.
- Profile data, benchmarks, or load-test fixtures referenced near the
  change. If the change claims to be "performance-driven," verify with
  actual numbers, not vibes.
- The surrounding hot-path. Performance issues compound — a quadratic
  loop one function up is the relevant context for a constant-factor
  improvement here.

## What to skip

- Premature micro-optimisations on cold paths.
- "Could be faster with X" suggestions when X is significantly more
  complex and the current path is already adequate.
- Style preferences dressed up as performance (`for` vs comprehension
  with no measured difference).

## Output format

Bullet list with three tiers. Quantify when possible — "this turns the
60-row case from O(n) into O(n²)" beats "this is slow."

```
**CRITICAL** (will degrade under realistic load)
- ...

**IMPORTANT** (measurable cost; should fix)
- ...

**MINOR** (advisory)
- ...
```

"No performance issues found" is a valid result. Under 350 words.

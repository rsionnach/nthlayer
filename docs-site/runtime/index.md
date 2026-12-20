# Runtime

!!! note "Being written"
    This page is part of the docs restructure (opensrm-wwfc.2). Until it lands, the [architecture hub](../architecture/index.html) is the reference.

The runtime is three tiers plus one sidecar. Each reads and writes the record only through core.

- [Core](core.md): tier 1, record. The HTTP API and the only process that opens the verdict store.
- [Workers](workers.md): tier 2, think. One process, five modules on timers: observe, measure, correlate, respond and learn.
- [Bench](bench.md): tier 3, decide. The operator's terminal UI.
- [Override adapter](override-adapter.md): the sidecar that binds human overrides to their verdicts.

# Core

!!! note "Being written"
    This page is part of the docs restructure (opensrm-wwfc.2). Until it lands, the [architecture hub](../architecture/index.html) is the reference.

`nthlayer-core serve` runs the HTTP API and is the only process that opens the verdict store (SQLite). Verdicts, assessments and cases all pass through it. It never calls a model, and never edits a verdict once written.

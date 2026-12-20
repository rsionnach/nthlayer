# Override adapter

!!! note "Being written"
    This page is part of the docs restructure (opensrm-wwfc.2). Until it lands, the [architecture hub](../architecture/index.html) is the reference.

`nthlayer-override-adapter serve` takes human overrides over HTTP (one canonical override, a batch, or any tool's webhook through a configured field mapping), masks private fields once, and binds each override to its verdict by decision ID. It stores nothing itself: core keeps the record.

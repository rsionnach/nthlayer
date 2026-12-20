# Workers

!!! note "Being written"
    This page is part of the docs restructure (opensrm-wwfc.2). Until it lands, the [architecture hub](../architecture/index.html) is the reference.

`nthlayer-workers serve` runs five modules on timers: observe, measure, correlate, respond and learn. They read and write only through core, and respond does not act without approval by default.

The deployment gate is `nthlayer-workers gate`, which checks a deploy against the assessments in core. Drift, blast radius, metric verification, portfolio and scorecard, documented on earlier versions of this site as `nthlayer` commands, are in the workers observe module; this page will say which of them are supported.

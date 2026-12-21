"""Which cluster runs next, and the cooldown rule (opensrm-ukja).

Spec: docs/superpowers/specs/2026-12-16-night-shift-design.md, "Scheduling
and isolation". Incidents run one at a time. No incident starts on a cluster
that had any change posted within the last lookback + skew + 60 s, so an
earlier incident's changes never land in a later one's window. Of the free
clusters, the one idle longest goes next (never-used first, by name).

Starts are also at least ``MIN_SPACING_SECONDS`` apart across the fleet:
correlate skips a breach at or before its cursor, and the harness times an
incident to the whole second (``eval.harness.post_signals``), so two incidents
started in one second would lose the second one's breaches.

The clock is the caller's: ``next_start`` and ``record`` take times in
seconds, so the run loop passes ``time.monotonic()`` and tests pass whatever
they like.
"""
from __future__ import annotations

from sim.recipes import LOOKBACK_SECONDS, SKEW_SECONDS

COOLDOWN_SECONDS = LOOKBACK_SECONDS + SKEW_SECONDS + 60
MIN_SPACING_SECONDS = 1.0


class Scheduler:
    def __init__(self, clusters: list[str], cooldown: float = COOLDOWN_SECONDS) -> None:
        if not clusters:
            raise ValueError("a schedule needs at least one cluster")
        if len(set(clusters)) != len(clusters):
            raise ValueError("cluster names must be unique")
        self.cooldown = cooldown
        self._last_change: dict[str, float | None] = dict.fromkeys(sorted(clusters))
        self._last_start: float | None = None

    def next_start(self, now: float) -> tuple[str, float]:
        """The cluster to run next and the earliest time it may start
        (``now`` or later): the idle-longest free cluster, else the one that
        frees first."""
        def free_at(name: str) -> float:
            last = self._last_change[name]
            return float("-inf") if last is None else last + self.cooldown

        # Never-used clusters sort first (-inf), then by when they were last
        # changed; sorted() is stable, so ties go by name.
        name = min(self._last_change, key=free_at)
        start = max(now, free_at(name))
        if self._last_start is not None:
            start = max(start, self._last_start + MIN_SPACING_SECONDS)
        return name, start

    def record(self, cluster: str, posted_at: float) -> None:
        """``cluster``'s incident posted its changes at ``posted_at``. Record
        the time posting finished, so the cooldown counts from the last one."""
        if cluster not in self._last_change:
            raise KeyError(f"unknown cluster {cluster!r}")
        last = self._last_change[cluster]
        self._last_change[cluster] = posted_at if last is None else max(last, posted_at)
        self._last_start = posted_at if self._last_start is None else max(self._last_start, posted_at)

    def ceiling(self, hours: float) -> int:
        """At most this many incidents fit in ``hours``: each cluster takes
        one per cooldown."""
        per_cluster = int(hours * 3600 // self.cooldown) + 1 if hours > 0 else 0
        return len(self._last_change) * per_cluster

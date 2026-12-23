"""Which cluster runs next, and the cooldown rule (opensrm-ukja).

Spec: docs/superpowers/specs/2026-12-16-night-shift-design.md, "Scheduling
and isolation". Incidents run one at a time. No incident's first breach is
within lookback + skew + 60 s of any change posted on its cluster, so an
earlier incident's changes never land in a later one's window: the cooldown
counts from the last change, plus the new incident's lead (a cascade's first
breach is that long before its start). Of the free
clusters, the one idle longest goes next (never-used first, by name).

Starts are also spaced across the fleet so that each incident's first breach
falls after the previous incident's last: correlate skips a breach at or before
its cursor, which the previous incident left at its last breach, and the harness
posts an incident's first breach ``signal_lead(case)`` seconds before its start
and times it to the whole second (``eval.harness.post_signals``). So a start is
at least the previous one plus the new incident's lead plus
``MIN_SPACING_SECONDS``. Without the lead, a cascade (its scored breach a
minute or more after the dependency's) started soon after another incident
lost its dependency breach.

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
        self._last_posted: float | None = None

    def _free_at(self, name: str) -> float:
        last = self._last_change[name]
        return float("-inf") if last is None else last + self.cooldown

    def next_cluster(self) -> str:
        """The cluster to run next: the idle-longest free cluster, else the one
        that frees first. It does not depend on the incident's lead, so a
        caller can pick the cluster, build its incident, then ask
        ``start_time`` with that incident's lead."""
        # Never-used clusters sort first (-inf), then by when they were last
        # changed; min() keeps the first of equals, and the dict is by name.
        return min(self._last_change, key=self._free_at)

    def start_time(self, cluster: str, now: float, lead: float = 0) -> float:
        """The earliest time an incident whose signals span ``lead`` seconds
        (``eval.cases.signal_lead``) may start on ``cluster``: ``now`` or
        later, at least the cluster's cooldown plus ``lead`` after its last
        change, and at least ``lead`` plus ``MIN_SPACING_SECONDS`` after the
        latest time ``record`` was given on any cluster. The cooldown takes the lead too: correlate
        opens a service's window lookback before its first breach, which
        sits ``lead`` seconds before the start."""
        if cluster not in self._last_change:
            raise KeyError(f"unknown cluster {cluster!r}")
        if lead < 0:
            raise ValueError(f"lead must not be negative, got {lead}")
        start = max(now, self._free_at(cluster) + lead)
        if self._last_posted is not None:
            start = max(start, self._last_posted + lead + MIN_SPACING_SECONDS)
        return start

    def next_start(self, now: float, lead: float = 0) -> tuple[str, float]:
        """``next_cluster`` and its ``start_time`` together."""
        name = self.next_cluster()
        return name, self.start_time(name, now, lead)

    def record(self, cluster: str, posted_at: float) -> None:
        """``cluster``'s incident posted its changes at ``posted_at``. Record
        the time posting finished, so the cooldown counts from the last one;
        it is never before the ``now`` the incident was posted against, so
        the next start's spacing counts from at least that."""
        if cluster not in self._last_change:
            raise KeyError(f"unknown cluster {cluster!r}")
        last = self._last_change[cluster]
        self._last_change[cluster] = posted_at if last is None else max(last, posted_at)
        self._last_posted = posted_at if self._last_posted is None else max(self._last_posted, posted_at)

    def ceiling(self, hours: float) -> int:
        """At most this many incidents fit in ``hours``: each cluster takes
        one per cooldown."""
        per_cluster = int(hours * 3600 // self.cooldown) + 1 if hours > 0 else 0
        return len(self._last_change) * per_cluster

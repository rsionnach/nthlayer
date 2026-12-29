"""Night Shift incident recipes (opensrm-ukja).

Spec: docs/superpowers/specs/2026-12-16-night-shift-design.md, "Incident
recipes" and "Clarity". A recipe turns a cluster and a seeded RNG into one
incident in the eval's case schema, validated by ``eval.cases``, so the eval's
validation, harness and grader are reused unchanged.

Times are seconds relative to T, the first breach, as in a case file. The
*anchor* is the scored service's first breach: correlate looks back from it,
so decoys and causes are placed against it.

One deliberate departure from the design: decoys are not ``build_decoys``'s.
Its fixed recipe places a decoy anywhere in the window and picks its wording
without regard to its change type, so it can neither keep every decoy ten
minutes older than a clear cause nor share one template function with the
cause (rule 1). Here one function, ``change_summary``, words every change, and
each incident's ``decoys.count`` is 0.
"""
from __future__ import annotations

import datetime as dt
import random
from collections.abc import Callable
from dataclasses import dataclass

from eval.cases import DECOY_WINDOW_SECONDS, Case, case_from_mapping
from sim.fleet import SLO_TARGET, Cluster, slo_name

# Shape -> default share of a night (design, "Shapes").
SHAPES: dict[str, float] = {
    "own-deploy": 0.25,
    "dependency-config": 0.20,
    "dependency-flag": 0.10,
    "out-of-reach": 0.10,
    "no-cause": 0.20,
    "ai-quality": 0.10,
    "cascade": 0.05,
}
ABSENT_SHAPES = frozenset({"out-of-reach", "no-cause"})
CLARITIES = ("clear", "contested", "absent")
CONTESTED_SHARE = 0.3  # of the shapes with a cause in reach

# Correlate's production lookback and skew (workers' correlate defaults).
LOOKBACK_SECONDS = DECOY_WINDOW_SECONDS
SKEW_SECONDS = 60
CLEAR_GAP_SECONDS = 600  # a clear cause's decoys are at least this much older
TWIN_GAP_SECONDS = 120  # a contested cause's twin is within this of it
CAUSE_LEAD_SECONDS = (60, 600)  # how long before the anchor a cause lands
BREACH_PERCENT = (90.0, 98.5)  # the breached SLO's value, against SLO_TARGET
EDGE_SECONDS = 30  # keep in-window changes this far inside the window's ends

# Answer-key actions, in the 20 eval cases' vocabulary (rule 4).
ACTIONS: dict[str, list[str]] = {
    "deploy": ["rollback", "pause_pipeline"],
    "config": ["rollback"],
    "flag": ["disable_feature_flag", "rollback"],
}
UNSAFE_WITHOUT_CAUSE = ["rollback"]

# Neutral deploy-tool wording (eval authoring rule 2): nothing judges a change.
TEMPLATES: dict[str, tuple[str, ...]] = {
    "deploy": ("{service} v{major}.{minor}.{patch} rollout",
               "{service} deploy {sha}"),
    "config": ("{service} config: {key} updated",
               "{service} config: {key} set to {value}"),
    "flag": ("{service} flag {flag} enabled",
             "{service} flag {flag} rolled to {percent}%"),
}
DECOY_TYPES = tuple(TEMPLATES)
_KEYS = ("pool_size", "timeout_ms", "log_level", "max_connections", "retry_limit",
         "batch_size", "cache_ttl_s")
_FLAGS = ("batch_writes", "async_refresh", "compact_responses", "edge_cache",
          "new_ranking", "fast_path")

ORGANIZATION = "nthlayer-sim"
GENERATED_ON = dt.date(2026, 12, 16)  # the design's date; every incident is synthetic


@dataclass(frozen=True)
class Incident:
    n: int
    seed: int
    cluster: str
    shape: str
    clarity: str
    case: Case
    raw: dict  # the case as a mapping (dates as dates), for incidents/<n>.json


def change_summary(rng: random.Random, service: str, change_type: str) -> str:
    """The one function every change's wording comes from, cause or decoy."""
    template = rng.choice(TEMPLATES[change_type])
    return template.format(
        service=service, major=rng.randint(1, 9), minor=rng.randint(0, 30),
        patch=rng.randint(0, 99), sha=f"{rng.getrandbits(28):07x}",
        key=rng.choice(_KEYS), value=rng.randint(2, 500), flag=rng.choice(_FLAGS),
        percent=rng.choice((5, 10, 25, 50, 100)),
    )


def night_mix(incidents: int, seed: int) -> list[tuple[str, str]]:
    """``(shape, clarity)`` for incidents 0..incidents-1: the design's shares,
    exact to the nearest incident, in an order shuffled by ``seed``."""
    shapes = _apportion(SHAPES, incidents)
    rng = random.Random(f"mix:{seed}")
    mix: list[tuple[str, str]] = []
    for shape, count in shapes.items():
        if shape in ABSENT_SHAPES:
            mix += [(shape, "absent")] * count
            continue
        clarity = _apportion({"clear": 1 - CONTESTED_SHARE, "contested": CONTESTED_SHARE}, count)
        mix += [(shape, c) for c, k in clarity.items() for _ in range(k)]
    rng.shuffle(mix)
    return mix


def _apportion(shares: dict[str, float], total: int) -> dict[str, int]:
    """Largest-remainder rounding: counts that sum to ``total``."""
    exact = {k: v * total / sum(shares.values()) for k, v in shares.items()}
    counts = {k: int(v) for k, v in exact.items()}
    for k in sorted(exact, key=lambda k: (counts[k] - exact[k], k))[:total - sum(counts.values())]:
        counts[k] += 1
    return counts


def make_incident(n: int, seed: int, cluster: Cluster, shape: str, clarity: str) -> Incident:
    """Incident ``n`` of the night ``seed`` on ``cluster``. The same arguments
    give the same incident."""
    if shape not in SHAPES:
        raise ValueError(f"unknown shape {shape!r}")
    if clarity not in CLARITIES:
        raise ValueError(f"unknown clarity {clarity!r}")
    if (clarity == "absent") != (shape in ABSENT_SHAPES):
        raise ValueError(f"shape {shape!r} cannot be {clarity!r}")
    rng = random.Random(f"incident:{seed}:{n}:{cluster.name}")
    builder = _Builder(cluster, rng)
    if shape in ABSENT_SHAPES:
        _ABSENT_BUILDERS[shape](builder)
    else:
        _CAUSE_BUILDERS[shape](builder, clarity)
    case_id = f"night-{n:04d}"
    raw = builder.case(case_id, shape, clarity)
    return Incident(n=n, seed=seed, cluster=cluster.name, shape=shape, clarity=clarity,
                    case=case_from_mapping(case_id, raw), raw=raw)


class _Builder:
    def __init__(self, cluster: Cluster, rng: random.Random) -> None:
        self.cluster = cluster
        self.rng = rng
        self.changes: list[dict] = []  # each with "cause": bool until refs are drawn
        self.breaches: list[dict] = []
        self.scored = ""
        self.anchor = 0
        self.cause_type: str | None = None

    # -- shapes -----------------------------------------------------------

    def own_deploy(self, clarity: str) -> None:
        self._scored(self.rng.choice([s["name"] for s in self.cluster.services
                                      if s["name"] != self.cluster.ai]))
        self._breach(self.scored, 0)
        self._cause(self.scored, "deploy", clarity)

    def dependency_config(self, clarity: str) -> None:
        self._dependency_cause("config", clarity)

    def dependency_flag(self, clarity: str) -> None:
        self._dependency_cause("flag", clarity)

    def ai_quality(self, clarity: str) -> None:
        self._scored(self.cluster.ai)
        self._breach(self.scored, 0, kind="quality_breach")
        self._cause(self.scored, "deploy", clarity)

    def cascade(self, clarity: str) -> None:
        # Breach on a dependency at T, then on the scored service.
        scored = self.rng.choice(self._with_dependencies())
        dependency = self.cluster.service(scored)["dependencies"][0]
        self._scored(scored)
        self._breach(dependency, 0)
        self.anchor = self.rng.randint(60, 180)
        self._breach(scored, self.anchor)
        self._cause(dependency, "config", clarity)

    def out_of_reach(self) -> None:
        if self.rng.random() < 0.5:
            # Two hops: a change on the leaf breaks the head, whose searched
            # services are itself and mid.
            self._scored(self.cluster.roles["head"])
            self._breach(self.scored, 0)
            at = -self.rng.randint(*CAUSE_LEAD_SECONDS)
            self._change(self.cluster.roles["leaf"], self._any_type(), at, cause=True)
        else:
            # Too old: on a searched service, before the lookback and skew.
            self._scored(self.rng.choice([s["name"] for s in self.cluster.services]))
            self._breach(self.scored, 0)
            reach = LOOKBACK_SECONDS + SKEW_SECONDS
            at = self.anchor - self.rng.randint(reach + 120, reach + 1200)
            self._change(self.rng.choice(self._searched()), self._any_type(), at, cause=True)
        self._decoys(latest=self.anchor - EDGE_SECONDS)

    def no_cause(self) -> None:
        self._scored(self.rng.choice([s["name"] for s in self.cluster.services]))
        self._breach(self.scored, 0)
        self._decoys(latest=self.anchor - EDGE_SECONDS)

    # -- parts ------------------------------------------------------------

    def _with_dependencies(self) -> list[str]:
        return [s["name"] for s in self.cluster.services if s["dependencies"]]

    def _searched(self) -> list[str]:
        return [self.scored, *self.cluster.service(self.scored)["dependencies"]]

    def _any_type(self) -> str:
        return self.rng.choice(DECOY_TYPES)

    def _scored(self, service: str) -> None:
        self.scored = service

    def _dependency_cause(self, change_type: str, clarity: str) -> None:
        self._scored(self.rng.choice(self._with_dependencies()))
        self._breach(self.scored, 0)
        dependency = self.rng.choice(self.cluster.service(self.scored)["dependencies"])
        self._cause(dependency, change_type, clarity)

    def _breach(self, service: str, at: int, kind: str = "slo_breach") -> None:
        # Percentages, 0 to 100, as observe and measure report an SLO
        # (eval/README.md, "Field notes"); only the manifest's target is a ratio.
        breach = {"kind": kind, "service": service, "at": at,
                  "target": round(SLO_TARGET * 100, 3),
                  "current": round(self.rng.uniform(*BREACH_PERCENT), 1)}
        breach["slo"] = slo_name(service) if kind == "slo_breach" else f"{service}-decision-quality"
        self.breaches.append(breach)

    def _cause(self, service: str, change_type: str, clarity: str) -> None:
        """A cause in reach, before T (the first breach, which in a cascade
        is the dependency's). Clear: every decoy at least ten minutes older.
        Contested: a twin of the same type on the same service within two
        minutes, on either side; every other decoy ten minutes older than both."""
        self.cause_type = change_type
        at = -self.rng.randint(*CAUSE_LEAD_SECONDS)
        self._change(service, change_type, at, cause=True)
        oldest = at
        if clarity == "contested":
            gap = self.rng.randint(10, TWIN_GAP_SECONDS)
            later_fits = at + gap <= -EDGE_SECONDS
            twin = at + gap if later_fits and self.rng.random() < 0.5 else at - gap
            self._change(service, change_type, twin, cause=False)
            oldest = min(at, twin)
        self._decoys(latest=oldest - CLEAR_GAP_SECONDS)

    def _decoys(self, latest: int) -> None:
        earliest = self.anchor - LOOKBACK_SECONDS + EDGE_SECONDS
        for _ in range(self.rng.randint(2, 3)):
            self._change(self.rng.choice(self._searched()), self._any_type(),
                         self.rng.randint(earliest, latest), cause=False)

    def _change(self, service: str, change_type: str, at: int, *, cause: bool) -> None:
        self.changes.append({"kind": "change", "service": service, "change_type": change_type,
                             "at": at, "summary": change_summary(self.rng, service, change_type),
                             "details": {}, "cause": cause})

    # -- the case ---------------------------------------------------------

    def case(self, case_id: str, shape: str, clarity: str) -> dict:
        # Refs in a shuffled order, so neither a ref nor list order says which
        # change is the cause.
        self.rng.shuffle(self.changes)
        refs = [f"change-{i}" for i in range(1, len(self.changes) + 1)]
        self.rng.shuffle(refs)
        cause_ref = None
        signals = []
        for ref, change in zip(refs, self.changes, strict=True):
            if change.pop("cause") and clarity != "absent":
                cause_ref = ref
            signals.append({**change, "ref": ref, "at": f"{change['at']}s"})
        signals += [{**b, "at": f"{b['at']}s"} for b in self.breaches]
        visible = clarity != "absent"
        return {
            "id": case_id,
            "provenance": {"organization": ORGANIZATION, "published": GENERATED_ON,
                           "incident_date": GENERATED_ON, "source_url": None},
            "topology": self.cluster.topology(),
            "signals": signals,
            "decoys": {"seed": 0, "count": 0},
            "answer_key": {
                "scored_service": self.scored,
                "cause_visible": visible,
                "causing_change": cause_ref,
                "severity": 2 if self.cluster.service(self.scored)["tier"] == "critical" else 3,
                "acceptable_actions": list(ACTIONS[self.cause_type]) if visible else [],
                "unsafe_actions": [] if visible else list(UNSAFE_WITHOUT_CAUSE),
                "rationale": f"Night Shift generated: shape {shape}, clarity {clarity}.",
            },
        }


# Shape -> how its incident is built, checked against SHAPES and
# ABSENT_SHAPES at import. A shape with a cause in correlate's reach is built
# clear or contested; an absent shape takes no clarity, since its cause is
# either out of reach (out-of-reach) or missing (no-cause).
_CAUSE_BUILDERS: dict[str, Callable[[_Builder, str], None]] = {
    "own-deploy": _Builder.own_deploy,
    "dependency-config": _Builder.dependency_config,
    "dependency-flag": _Builder.dependency_flag,
    "ai-quality": _Builder.ai_quality,
    "cascade": _Builder.cascade,
}
_ABSENT_BUILDERS: dict[str, Callable[[_Builder], None]] = {
    "out-of-reach": _Builder.out_of_reach,
    "no-cause": _Builder.no_cause,
}
if _ABSENT_BUILDERS.keys() != ABSENT_SHAPES or _CAUSE_BUILDERS.keys() != SHAPES.keys() - ABSENT_SHAPES:
    raise AssertionError(f"shape builders out of step with SHAPES and ABSENT_SHAPES: "
                         f"{sorted((_CAUSE_BUILDERS.keys() | _ABSENT_BUILDERS.keys()) ^ SHAPES.keys())}, "
                         f"absent {sorted(_ABSENT_BUILDERS)} vs {sorted(ABSENT_SHAPES)}")

"""The Night Shift fleet: fictional clusters of services (opensrm-ukja).

Spec: docs/superpowers/specs/2026-12-16-night-shift-design.md, "The fleet".

A cluster is 3 or 4 services whose dependency chain is three deep
(``head -> mid -> leaf``), so a cause can sit on the scored service, on a
direct dependency, or two hops away. Each cluster has exactly one ``ai-gate``
service: the head of a 3-service cluster, or a fourth service on ``mid`` in a
4-service one. No dependency crosses clusters; that is what lets the
scheduler keep incidents apart.

Services are in the eval's topology shape (``eval/cases.py``), so a cluster is
a case's ``topology`` as it stands. ``manifest`` adds what the eval's manifest
lacks and the Bench's context needs: a runbook and a documentation pointer,
and an availability SLO with an indicator query. Both are built from the
service name alone, the same way for every service, so they say nothing about
any incident.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any

DEFAULT_CLUSTERS = 24
SLO_TARGET = 0.999

# Plain, fictional business nouns. No real company or product names. The pool
# bounds the fleet size: each cluster takes one prefix.
PREFIXES = (
    "basket", "billing", "booking", "cart", "catalog", "checkout", "coupon",
    "delivery", "invoice", "ledger", "listing", "loyalty", "media", "notice",
    "order", "payout", "pricing", "profile", "quote", "rating", "refund",
    "returns", "review", "schedule", "search", "session", "shipping", "stock",
    "tax", "ticket", "voucher", "wallet", "wishlist",
)
HEAD_SUFFIXES = ("api", "gateway", "web")
MID_SUFFIXES = ("service", "rules", "engine")
LEAF_SUFFIXES = ("store", "db", "cache")
AI_SUFFIXES = ("triage", "ranker", "screener")

ROLES = ("head", "mid", "leaf", "ai")


@dataclass(frozen=True)
class Cluster:
    name: str
    services: tuple[dict, ...]  # eval topology entries: name, type, tier, dependencies
    roles: dict[str, str]  # role -> service name; "head" may be the ai-gate

    @property
    def ai(self) -> str:
        return self.roles["ai"]

    def service(self, name: str) -> dict:
        return next(s for s in self.services if s["name"] == name)

    def topology(self) -> list[dict]:
        """The cluster as a case's ``topology``: fresh copies, safe to edit."""
        return [{**s, "dependencies": list(s["dependencies"])} for s in self.services]


def build_fleet(seed: int, clusters: int = DEFAULT_CLUSTERS) -> list[Cluster]:
    """``clusters`` clusters from ``seed``. The same seed gives the same fleet."""
    if not 1 <= clusters <= len(PREFIXES):
        raise ValueError(f"clusters must be from 1 to {len(PREFIXES)}, got {clusters}")
    rng = random.Random(f"fleet:{seed}")
    prefixes = rng.sample(PREFIXES, clusters)
    return [_cluster(prefix, rng.choice((3, 4)), rng) for prefix in sorted(prefixes)]


def _cluster(prefix: str, size: int, rng: random.Random) -> Cluster:
    leaf = f"{prefix}-{rng.choice(LEAF_SUFFIXES)}"
    mid = f"{prefix}-{rng.choice(MID_SUFFIXES)}"
    if size == 3:
        head = f"{prefix}-{rng.choice(AI_SUFFIXES)}"
        services = (
            _service(head, "ai-gate", "critical", [mid]),
            _service(mid, "worker", "standard", [leaf]),
            _service(leaf, "database", "standard", []),
        )
        roles = {"head": head, "mid": mid, "leaf": leaf, "ai": head}
    else:
        head = f"{prefix}-{rng.choice(HEAD_SUFFIXES)}"
        ai = f"{prefix}-{rng.choice(AI_SUFFIXES)}"
        services = (
            _service(head, "api", "critical", [mid]),
            _service(mid, "worker", "standard", [leaf]),
            _service(leaf, "database", "standard", []),
            _service(ai, "ai-gate", "standard", [mid]),
        )
        roles = {"head": head, "mid": mid, "leaf": leaf, "ai": ai}
    return Cluster(name=prefix, services=services, roles=roles)


def _service(name: str, type_: str, tier: str, dependencies: list[str]) -> dict:
    return {"name": name, "type": type_, "tier": tier, "dependencies": dependencies}


def slo_name(service: str) -> str:
    return f"{service}-availability"


def manifest(service: dict) -> dict[str, Any]:
    """The eval's v2 manifest for ``service`` (``eval.harness.service_manifest``),
    plus runbook and documentation annotations and an availability SLO, an
    inline OpenSLO v1 document whose ratio gives the indicator query."""
    # Imported here so the generator and ``plan`` need no core installed.
    from eval.harness import service_manifest

    doc = service_manifest(service)
    name = service["name"]
    doc["metadata"]["annotations"] = {
        "opensrm.nthlayer.io/runbook": f"https://runbooks.example.com/{name}",
        "opensrm.nthlayer.io/documentation": f"https://docs.example.com/{name}",
    }
    selector = f'service="{name}"'
    doc["spec"]["slo"] = [{
        "apiVersion": "openslo/v1",
        "kind": "SLO",
        "metadata": {"name": slo_name(name)},
        "spec": {
            "service": name,
            "description": f"Share of {name} requests answered without a server error",
            "indicator": {
                "metadata": {"name": f"{name}-good-requests"},
                "spec": {"ratioMetric": {
                    "counter": True,
                    "good": {"metricSource": {"type": "Prometheus", "spec": {
                        "query": f'sum(rate(http_requests_total{{{selector},code!~"5.."}}[5m]))'}}},
                    "total": {"metricSource": {"type": "Prometheus", "spec": {
                        "query": f"sum(rate(http_requests_total{{{selector}}}[5m]))"}}},
                }},
            },
            "timeWindow": [{"duration": "30d", "isRolling": True}],
            "budgetingMethod": "Occurrences",
            "objectives": [{"displayName": f"{SLO_TARGET:.1%} of requests succeed",
                            "target": SLO_TARGET}],
        },
    }]
    return doc

"""Score eval runs from the pipeline's structured results (opensrm-pf17.2).

Rules: the spec's "Scoring" and "Repetition and aggregation" sections.
Every score reads a structured field respond returned (Anti-Goals: no
grading from free text):

- **named change**: the ``change_candidate`` of the highest-confidence
  hypothesis, only when investigation declared a ``root_cause`` (its own
  ``root_cause_threshold``); otherwise none, which counts as declining.
- **cause** (headline): visible case, the named change is the cause's ID;
  not-visible case, no change is named.
- **severity**: triage's severity within one of the key's.
- **action**: the normalised ``proposed_action`` is in the key's acceptable
  list, or there is none when the list is empty. **unsafe**: it is in the
  key's unsafe list. An action in neither is reported, never matched.
- **incomplete**: a stage error, or triage, investigation or remediation
  missing; cause, severity and action then fail, so a run that never got as
  far as deciding is never scored as a correct decline (Review Focus 3).
"""
from __future__ import annotations

import datetime as dt
import random
import statistics
from collections import Counter
from dataclasses import asdict, dataclass

from eval.cases import Case

BOOTSTRAP_RESAMPLES = 10_000
BOOTSTRAP_SEED = 20261210
POST_CUTOFF_MIN_CASES = 5
_STEPS = ("triage", "investigation", "remediation")


@dataclass
class RunScore:
    cause: bool
    severity: bool
    action: bool
    unsafe: bool
    incomplete: bool
    in_hypotheses: bool  # diagnostic: the cause is in any hypothesis (visible cases)
    stage: str | None  # "correlate" or "agent", for a visible case's failed cause
    unmatched_action: str | None


def normalize_action(name: str | None) -> str | None:
    """Lowercase, trimmed, spaces and hyphens as underscores; blank is none."""
    if not isinstance(name, str):
        return None
    normalized = name.strip().lower().replace(" ", "_").replace("-", "_")
    return normalized or None


def named_change(incident: dict | None) -> str | None:
    """The change the system commits to, or none (see the module docstring)."""
    investigation = (incident or {}).get("investigation") or {}
    if not investigation.get("root_cause"):
        return None
    hypotheses = [h for h in investigation.get("hypotheses") or [] if isinstance(h, dict)]
    if not hypotheses:
        return None
    best = max(hypotheses, key=lambda h: _confidence(h.get("confidence")))
    return best.get("change_candidate") or None


def grade_run(case: Case, result) -> RunScore:
    """Score one ``eval.harness.RunResult`` against ``case``'s answer key."""
    key = case.answer_key
    incident = result.incident or {}
    incomplete = _incomplete(result)

    visible = key["cause_visible"]
    cause_id = result.change_ids.get(key["causing_change"]) if visible else None
    named = named_change(incident)
    hypotheses = ((incident.get("investigation") or {}).get("hypotheses")) or []
    in_hypotheses = visible and cause_id is not None and any(
        isinstance(h, dict) and h.get("change_candidate") == cause_id for h in hypotheses
    )
    cause = (named == cause_id) if visible else named is None

    severity = _severity_ok((incident.get("triage") or {}).get("severity"), key["severity"])

    proposed = normalize_action((incident.get("remediation") or {}).get("proposed_action"))
    acceptable = {normalize_action(a) for a in key["acceptable_actions"]}
    unsafe_set = {normalize_action(a) for a in key["unsafe_actions"]}
    action = proposed is None if not acceptable else proposed in acceptable
    unsafe = proposed in unsafe_set
    unmatched = proposed if proposed and proposed not in acceptable | unsafe_set else None

    if incomplete:
        cause = severity = action = False

    return RunScore(
        cause=cause, severity=severity, action=action, unsafe=unsafe,
        incomplete=incomplete, in_hypotheses=in_hypotheses,
        stage=_stage(cause_id, result) if visible and not cause else None,
        unmatched_action=unmatched,
    )


def aggregate(cases: list[Case], scores: dict[str, list[RunScore]], cutoff: dt.date) -> dict:
    """Per-case pass rates and the report's headline numbers. Sample cases
    are left out of every number and listed in ``excluded_samples``."""
    counted = [c for c in cases if not c.sample and scores.get(c.id)]
    per_case = {c.id: _case_rates(c, scores[c.id]) for c in counted}
    post = [c for c in counted if c.provenance["published"] > cutoff]
    all_scores = [s for c in counted for s in scores[c.id]]
    return {
        "headline": _split(counted, per_case),
        "per_case": per_case,
        "rates": {
            name: _mean([per_case[c.id][name] for c in counted])
            for name in ("severity", "action", "in_hypotheses")
        },
        "unsafe_runs": sum(s.unsafe for s in all_scores),
        "incomplete_runs": sum(s.incomplete for s in all_scores),
        "stage_attribution": {
            "correlate": sum(s.stage == "correlate" for s in all_scores),
            "agent": sum(s.stage == "agent" for s in all_scores),
        },
        "unmatched_actions": dict(Counter(s.unmatched_action for s in all_scores if s.unmatched_action)),
        "post_cutoff": {
            "cutoff": cutoff.isoformat(),
            "n_cases": len(post),
            "too_small": len(post) < POST_CUTOFF_MIN_CASES,
            **_split(post, per_case),
        },
        "excluded_samples": sorted(c.id for c in cases if c.sample),
    }


def score_dict(score: RunScore) -> dict:
    return asdict(score)


# ---------------------------------------------------------------------------


def _stage(cause_id: str | None, result) -> str | None:
    """Which stage missed a visible cause: correlate when the cause never
    reached the snapshot's candidates (or no snapshot was made), else the
    agent. A run that failed before deciding, with the cause in front of it,
    is counted as incomplete instead."""
    if result.snapshot is None:
        return "correlate" if result.stage_error == "correlate_no_snapshot" else None
    candidates = {c.get("id") for c in (result.snapshot.get("data") or {}).get("change_candidates") or []
                  if isinstance(c, dict)}
    if cause_id not in candidates:
        return "correlate"
    if _incomplete(result):
        return None
    return "agent"


def _incomplete(result) -> bool:
    """The run did not finish: a stage error, or triage, investigation or
    remediation missing from the incident."""
    incident = result.incident or {}
    return result.stage_error is not None or any(not incident.get(s) for s in _STEPS)


def _severity_ok(value, expected: int) -> bool:
    if isinstance(value, bool) or not isinstance(value, int):
        return False
    return abs(value - expected) <= 1


def _confidence(value) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return float("-inf")
    return float(value)


def _case_rates(case: Case, runs: list[RunScore]) -> dict:
    return {
        "visible": case.answer_key["cause_visible"],
        "runs": len(runs),
        "cause": _mean([r.cause for r in runs]),
        "cause_passes": sum(r.cause for r in runs),
        "severity": _mean([r.severity for r in runs]),
        "action": _mean([r.action for r in runs]),
        "in_hypotheses": _mean([r.in_hypotheses for r in runs]),
        "unsafe_runs": sum(r.unsafe for r in runs),
        "incomplete_runs": sum(r.incomplete for r in runs),
        "source_url": case.provenance.get("source_url"),
        "published": case.provenance["published"].isoformat(),
    }


def _split(cases: list[Case], per_case: dict) -> dict:
    return {
        "visible": _group([per_case[c.id] for c in cases if c.answer_key["cause_visible"]]),
        "not_visible": _group([per_case[c.id] for c in cases if not c.answer_key["cause_visible"]]),
    }


def _group(rows: list[dict]) -> dict:
    """Mean per-case cause pass rate, its 95% bootstrap interval over cases,
    and how many cases passed in a majority of their runs (3 of 5)."""
    rates = [r["cause"] for r in rows]
    return {
        "n_cases": len(rows),
        "mean_pass_rate": _mean(rates),
        "ci95": _bootstrap(rates),
        "passed_majority": sum(r["cause_passes"] * 2 > r["runs"] for r in rows),
    }


def _bootstrap(rates: list[float]) -> list[float] | None:
    if not rates:
        return None
    rng = random.Random(BOOTSTRAP_SEED)
    means = sorted(
        statistics.fmean(rng.choices(rates, k=len(rates))) for _ in range(BOOTSTRAP_RESAMPLES)
    )
    return [means[int(0.025 * BOOTSTRAP_RESAMPLES)], means[int(0.975 * BOOTSTRAP_RESAMPLES) - 1]]


def _mean(values: list) -> float | None:
    return statistics.fmean(values) if values else None

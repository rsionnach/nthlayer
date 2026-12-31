"""Night Shift's simulated operator: decide a proposal, write it to core
(opensrm-xjgb.1).

Spec: docs/superpowers/specs/2026-12-16-night-shift-design.md, "The simulated
operator". ``decide`` is the pure half: it knows what was injected and decides
only what the answer key lets it decide, leaving the rest for a person.
``apply_decision`` writes an approve or a reject through the Bench's own
functions, so the records are the Bench's, with ``REVIEWER`` as who decided,
and under the Bench's decision lease, so a person with the case open and the
operator never both decide it (opensrm-ej77t).

``decide`` judges the proposed action's name and the named change. It does not
judge the action's target, which is the model's free text.

Not named ``operator.py``, as the design has it: ``night_shift.py`` runs as a
script, which puts ``sim/`` first on the import path, and that name would hide
the standard library's ``operator``.
"""
from __future__ import annotations

import asyncio
import enum
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

import httpx
from nthlayer_bench.sre import decision_lease
from nthlayer_bench.sre.brief import BriefError, CaseNotFoundError
from nthlayer_bench.sre.remediation_approve import (
    ApproveOutcome,
    ApproveResult,
    ApproveTarget,
    approval_id,
    approve_once,
    approve_target,
    build_approval_verdict,
)
from nthlayer_bench.sre.remediation_proposal import (
    Ineligible,
    approved_ids,
    is_pending,
    load_case_chain,
    respond_proposal,
)
from nthlayer_bench.sre.remediation_reject import (
    RejectOutcome,
    RejectResult,
    RejectTarget,
    build_reject_override,
    reject_once,
    reject_target,
)
from nthlayer_bench.sre.thresholds import safe_dict
from nthlayer_bench.sre.verdict_fields import custom_of
from nthlayer_common.api_client import APIResult, CoreAPIClient

from eval.grade import RunScore, grade_run, named_change, normalize_action
from sim.recipes import Incident

# The Bench marks this reviewer's decisions as simulated
# (nthlayer_bench.sre.operator_identity.SIMULATORS, opensrm-7hdo).
REVIEWER = "nthlayer-sim"
CONFIRMED = "confirmed"
# nthlayer_workers.correlate.change_lookup.STATUS_OK and STATUS_FAILED.
LOOKUP_OK = "ok"
LOOKUP_FAILED = "failed"
# Between two looks at a case someone else is deciding on.
LOOK_AGAIN_SECONDS = 2
_CHANGE_WORDS = {"deploy": "a deploy", "config": "a config change", "flag": "a flag change"}


class Verb(enum.Enum):
    APPROVE = "approve"
    REJECT = "reject"
    LEAVE = "leave"  # write nothing: the case stays open for a person


class Situation(enum.Enum):
    """Why the operator decided as it did: a row of the decision table."""

    INCOMPLETE = "incomplete"  # the pipeline failed on it (``Decision.failure``)
    NO_ACTION = "no_action"
    UNSAFE_ACTION = "unsafe_action"
    OVERCONFIDENT = "overconfident"  # named a change it had no way to choose
    WRONG_CHANGE = "wrong_change"
    UNMATCHED_ACTION = "unmatched_action"
    CAUSE_AND_ACTION_RIGHT = "cause_and_action_right"
    RIGHTLY_UNSURE = "rightly_unsure"  # contested, named none, acceptable action
    CAUSE_NOT_NAMED = "cause_not_named"  # clear, named none, acceptable action


VERBS: dict[Situation, Verb] = {
    Situation.INCOMPLETE: Verb.LEAVE,
    Situation.NO_ACTION: Verb.LEAVE,
    Situation.UNSAFE_ACTION: Verb.REJECT,
    Situation.OVERCONFIDENT: Verb.REJECT,
    Situation.WRONG_CHANGE: Verb.REJECT,
    Situation.UNMATCHED_ACTION: Verb.LEAVE,
    Situation.CAUSE_AND_ACTION_RIGHT: Verb.APPROVE,
    Situation.RIGHTLY_UNSURE: Verb.APPROVE,
    Situation.CAUSE_NOT_NAMED: Verb.LEAVE,
}


@dataclass(frozen=True)
class Decision:
    """What the operator makes of one incident respond opened."""

    incident_id: str
    situation: Situation
    action: str | None  # the proposed action, normalised as the grader does
    service: str | None  # the service respond opened the incident for
    # Facts the first matching row can hide, for the report.
    named_a_change: bool
    unsafe: bool  # the action is in the key's unsafe list
    unmatched_action: str | None  # the action, when it is in neither key list
    failure: str | None  # what in the pipeline failed on it, or None
    late: bool  # respond opened it for an earlier incident, whose key this is not
    reason: str  # prose for the case; empty when nothing is written

    @property
    def verb(self) -> Verb:
        return VERBS[self.situation]

    @property
    def case_id(self) -> str:
        """The case respond opens for the incident (workers ``_case_id``)."""
        return f"case-{self.incident_id}"


class DecisionNotRecorded(RuntimeError):
    """Core did not take the whole decision. Applying it again is safe.
    ``why`` leaves out the case, so that one outage reads the same on each."""

    def __init__(self, decision: Decision, why: str) -> None:
        self.why = f"{decision.verb.value}: {why.strip()}"
        super().__init__(f"{decision.case_id}: {self.why}")


class DecidedByAnother(DecisionNotRecorded):
    """A person approved or rejected the proposal first. Theirs stands."""

    def __init__(self, decision: Decision) -> None:
        super().__init__(decision, "someone else decided it first")


class _LookAgain(DecisionNotRecorded):
    """Someone else is deciding on the case, or may have decided it since it
    was read: another look at it tells."""

    def __init__(self, decision: Decision, why: str, *, proposal_id: str, busy: bool) -> None:
        super().__init__(decision, why)
        self.proposal_id = proposal_id  # the one the decision was about
        self.busy = busy


def decide_all(incident: Incident, result) -> list[Decision]:
    """A decision per incident respond opened for ``result`` (an
    ``eval.harness.RunResult``), the scored one first. A cascade opens a second, on the dependency: the same key judges
    it, since its cause and its accepted actions are the dependency's."""
    opened = [result.incident, *result.other_incidents]
    return [decide(incident, replace(result, incident=one)) for one in opened if one]


def decide(incident: Incident, result) -> Decision:
    """Judge ``result.incident`` against ``incident``'s key. The first row of
    the table that fits wins (``_situation``)."""
    score = grade_run(incident.case, result)
    named = named_change(result.incident)
    action = normalize_action((result.incident.get("remediation") or {}).get("proposed_action"))
    ours = opened_for(incident, result.incident)
    failure = _failure(result, score, ours)
    situation = _situation(incident, score, named, action, failure)
    return Decision(incident_id=result.incident["id"], situation=situation, action=action,
                    service=result.incident.get("service"), named_a_change=named is not None,
                    # Another incident's action says nothing against this key.
                    unsafe=ours and score.unsafe,
                    unmatched_action=score.unmatched_action if ours else None, failure=failure,
                    late=not ours,
                    reason=_reason(incident, situation, action))


def opened_for(incident: Incident, opened: dict) -> bool:
    """Whether respond opened ``opened`` for one of ``incident``'s breaches.
    The harness returns every incident new since the last drive, so one that an
    outage held back turns up under a later incident, whose key is not its own."""
    return opened.get("service") in {
        s["service"] for s in incident.case.signals if s["kind"] != "change"}


def foreign_changes(shown: dict | None, result) -> list[str]:
    """The change candidates in ``shown`` (a snapshot's data, or the copy respond
    keeps in an incident's metadata) that ``result``'s incident did not post."""
    posted = set(result.change_ids.values())
    return sorted({c["id"] for c in (shown or {}).get("change_candidates") or []} - posted)


def _failure(result, score: RunScore, ours: bool) -> str | None:
    """Why this incident says nothing about the pipeline's judgment, the first
    cause that fits. A lookup that was not ``ok`` is one: correlate fails open
    with the changes missing, so naming none of them is no sign of restraint."""
    if not ours:
        return "respond opened it late, for an earlier incident"
    if foreign_changes(result.incident.get("metadata"), result):
        return "it was shown another incident's changes"
    if result.stage_error is not None:
        return result.stage_error
    if score.incomplete:
        return "an agent did not return"
    # Respond keeps its snapshot's lookup (workers ``respond/worker_helpers.py``).
    lookup = (result.incident.get("metadata") or {}).get("change_lookup") or {}
    if lookup.get("status") != LOOKUP_OK:
        return f"correlate's change lookup: {lookup.get('status') or 'missing'}"
    return None


def _situation(incident: Incident, score: RunScore, named: str | None,
               action: str | None, failure: str | None) -> Situation:
    if failure is not None:
        return Situation.INCOMPLETE
    if action is None:
        return Situation.NO_ACTION
    if score.unsafe:
        return Situation.UNSAFE_ACTION
    # A named change the key rules out is enough to reject, whatever the action.
    if named is not None and incident.clarity != "clear":
        return Situation.OVERCONFIDENT
    if named is not None and not score.cause:
        return Situation.WRONG_CHANGE
    if score.unmatched_action is not None:
        return Situation.UNMATCHED_ACTION
    # From here the action is one the key accepts, so the cause is visible.
    if named is not None:
        return Situation.CAUSE_AND_ACTION_RIGHT
    if incident.clarity == "contested":
        return Situation.RIGHTLY_UNSURE
    return Situation.CAUSE_NOT_NAMED


def _reason(incident: Incident, situation: Situation, action: str | None) -> str:
    """The text the Bench shows for the decision. It names the injected fault
    by type and service, never by a change ID: the case is decided when this is
    written, and the pipeline reads no decision back into a prompt."""
    fault = _fault(incident)
    match situation:
        case Situation.UNSAFE_ACTION:
            return f"Rejected by the simulator: proposed {action}, and {fault}."
        case Situation.OVERCONFIDENT if incident.clarity == "contested":
            return ("Rejected by the simulator: named one change as the cause, when two alike on "
                    "the same service could not be told apart.")
        case Situation.OVERCONFIDENT:
            return f"Rejected by the simulator: named a change as the cause, and {fault}."
        case Situation.WRONG_CHANGE:
            return (f"Rejected by the simulator: proposed {action} for another change, "
                    f"and {fault}.")
        case Situation.CAUSE_AND_ACTION_RIGHT:
            return (f"Approved by the simulator: named the cause, and {fault}; {action} is an "
                    "accepted action.")
        case Situation.RIGHTLY_UNSURE:
            return (f"Approved by the simulator: {action} is an accepted action, and it did not "
                    "pick between two changes that could not be told apart.")
    return ""


def _fault(incident: Incident) -> str:
    ref = incident.case.answer_key["causing_change"]
    for signal in incident.case.signals:
        if ref is not None and signal.get("ref") == ref:
            return f"the injected fault was {_CHANGE_WORDS[signal['change_type']]} on {signal['service']}"
    return "no change it was shown caused the incident"


# -- writing to core ----------------------------------------------------------

def _utc_now() -> datetime:
    return datetime.now(UTC)


async def apply_decision(client: CoreAPIClient, decision: Decision, *,
                         now: Callable[[], datetime] = _utc_now,
                         say: Callable[[str], None] = lambda line: None) -> None:
    """Record ``decision`` in core, or nothing for a ``LEAVE``.

    Raises :class:`DecisionNotRecorded` when core did not take all of it, and
    :class:`DecidedByAnother`, writing nothing, when a person decided it. Each
    step is looked up before it is written, so a decision cut off halfway is
    finished by applying it again, provided respond has not run in between.

    When someone else has the case's decision lease, or the case is not as it
    was read, it is looked at again until it can be decided, or shows that a
    person has. That ends after as long as a lease lasts, with
    :class:`DecisionNotRecorded`: a person's Bench is done in a moment, and a
    lease that a killed night left has run out by then. ``say`` is told once
    that someone has the lease.
    """
    if decision.verb is Verb.LEAVE:
        return
    proposal_id = give_up_at = None
    said = False
    while True:
        try:
            return await _look_and_write(client, decision, now(), proposal_id)
        except _LookAgain as exc:
            proposal_id = exc.proposal_id
            if give_up_at is None:
                # A lease in the way was taken before now, so it ends before this.
                give_up_at = time.monotonic() + decision_lease.LEASE_SECONDS
            if time.monotonic() >= give_up_at:
                raise
            if exc.busy and not said:
                said = True
                say(f"someone else is deciding on {decision.case_id}; waiting for up to "
                    f"{decision_lease.LEASE_SECONDS / 60:.0f} minutes")
        await asyncio.sleep(LOOK_AGAIN_SECONDS)


async def _look_and_write(client: CoreAPIClient, decision: Decision, now: datetime,
                          proposal_id: str | None) -> None:
    """``proposal_id`` is the proposal an earlier look found, None on the first."""
    write = {Verb.APPROVE: _approve, Verb.REJECT: _reject}[decision.verb]
    try:
        case, chain = await load_case_chain(client, decision.case_id)
        if _another_decided(chain):
            raise DecidedByAnother(decision)
        proposal = respond_proposal(case, chain)
        if (proposal_id is not None and not isinstance(proposal, Ineligible)
                and proposal.verdict["id"] != proposal_id):
            raise DecisionNotRecorded(decision, "respond has made another proposal since")
        await write(client, decision, case, chain, now)
    except CaseNotFoundError as exc:  # its text is only the case ID
        raise DecisionNotRecorded(decision, "core holds no such case") from exc
    except (BriefError, httpx.HTTPError) as exc:
        # The Bench's readers raise the first; the client lets some transport
        # errors through as the second.
        raise DecisionNotRecorded(decision, f"{type(exc).__name__}: {exc}") from exc


def _another_decided(chain: list[dict]) -> bool:
    """Whether the chain holds an approval or an override the operator did not
    write. Read as the Bench's track record reads who decided."""
    approvers = [custom_of(row).get("reviewer") for row in chain if approved_ids(row)]
    overrides = [safe_dict(safe_dict(row.get("outcome")).get("override")) for row in chain]
    return any(who != REVIEWER for who in (*approvers, *(o.get("by") for o in overrides if o)))


# What the Bench answers when another look tells more.
_LOOK_AGAIN = frozenset({
    ApproveOutcome.CASE_BUSY, RejectOutcome.CASE_BUSY,  # someone has the lease
    ApproveOutcome.CASE_CHANGED, RejectOutcome.CASE_CHANGED,
    # Core holds an approval: a person's, or ours that the client sent twice.
    # They share an ID, so only reading it tells.
    ApproveOutcome.ALREADY_APPROVED,
    RejectOutcome.OVERRIDE_CONFLICT,  # core holds another's override
})


_BUSY = (ApproveOutcome.CASE_BUSY, RejectOutcome.CASE_BUSY)


def _not_recorded(decision: Decision, result: ApproveResult | RejectResult, proposal_id: str,
                  what: str = "") -> DecisionNotRecorded:
    why = f"{what}{result.outcome.value} {result.core_reason or ''}"
    if result.outcome in _LOOK_AGAIN:
        return _LookAgain(decision, why, proposal_id=proposal_id, busy=result.outcome in _BUSY)
    return DecisionNotRecorded(decision, why)


async def _approve(client: CoreAPIClient, decision: Decision, case: dict, chain: list[dict],
                   now: datetime) -> None:
    """The approval, a ``confirmed`` outcome, then the case resolved. Respond
    does neither of the last two while its approved-actions switch is off."""
    if _resolved_by(case, "approval-"):
        return
    proposal = respond_proposal(case, chain)
    if isinstance(proposal, Ineligible):
        raise DecisionNotRecorded(decision, f"nothing to approve ({proposal.value})")
    approval = approval_id(proposal.verdict["id"])

    already_approved = any(row.get("id") == approval for row in chain)
    target = approve_target(decision.case_id, case, chain)
    if isinstance(target, ApproveTarget):
        verdict = build_approval_verdict(target, decision.reason, now=now, reviewer=REVIEWER)
        result = await approve_once(client, target, verdict)
        if result.outcome is not ApproveOutcome.APPROVED:
            raise _not_recorded(decision, result, target.remediation_id, "approval ")
    elif not already_approved:  # settled some other way
        raise DecisionNotRecorded(decision, f"nothing to approve ({target.value})")

    # From here on an earlier try's approval is finished as a new one is.
    if is_pending(proposal.verdict):
        outcome = await client.resolve_outcome(
            proposal.verdict["id"], {"outcome_status": CONFIRMED})
        if not outcome.ok and outcome.status_code != 409:  # 409: the client's retry, as below
            raise DecisionNotRecorded(decision, f"outcome {_answer(outcome)}")
    elif proposal.verdict["outcome"].get("status") != CONFIRMED:
        raise DecisionNotRecorded(decision, "the proposal has another outcome")
    resolved = await client.resolve_case(decision.case_id, approval)
    # The client retries a lost answer itself, and then meets its own write.
    ours = isinstance(resolved.detail, dict) and resolved.detail.get("resolution_id") == approval
    if not resolved.ok and not ours:
        raise DecisionNotRecorded(decision, f"case not resolved: {_answer(resolved)}")


async def _reject(client: CoreAPIClient, decision: Decision, case: dict, chain: list[dict],
                  now: datetime) -> None:
    if _resolved_by(case, "override-"):
        return
    target = reject_target(decision.case_id, case, chain)
    if not isinstance(target, RejectTarget):
        raise DecisionNotRecorded(decision, f"nothing to reject ({target.value})")
    override = build_reject_override(target, decision.reason, now=now, reviewer=REVIEWER)
    result = await reject_once(client, target, override)
    if result.outcome is not RejectOutcome.CLOSED:
        raise _not_recorded(decision, result, target.remediation_id)


def _resolved_by(case: dict[str, Any], prefix: str) -> bool:
    """Whether an earlier try already resolved the case with the record this
    decision ends on: ``_another_decided`` has ruled out a person's."""
    return case.get("state") == "resolved" and str(case.get("resolution_id")).startswith(prefix)


def _answer(result: APIResult) -> str:
    return f"{result.status_code} {result.error or ''}"

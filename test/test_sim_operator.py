"""Night Shift's simulated operator (opensrm-xjgb.1).

Spec: docs/superpowers/specs/2026-12-16-night-shift-design.md, "The simulated
operator" and "Tests" (Operator table, Same records as the Bench). Each row of
the table is a generated incident driven through real core, correlate and
respond in one process, with the model's answers scripted: the results
``decide`` reads are respond's own, and the records it writes are read back
from core. CI: night-shift.yml, in core's environment with workers and bench.
"""
from __future__ import annotations

import asyncio
import random
import sys
import time
from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import NamedTuple

import httpx
import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from nthlayer_bench.sre import decision_lease  # noqa: E402
from nthlayer_bench.sre.remediation_approve import (  # noqa: E402
    approve_once,
    build_approval_verdict,
    load_approve_target,
)
from nthlayer_bench.sre.remediation_reject import (  # noqa: E402
    build_reject_override,
    load_reject_target,
    reject_once,
)
from nthlayer_bench.sre.track_record import (  # noqa: E402
    Decision as Recorded,
)
from nthlayer_bench.sre.track_record import (  # noqa: E402
    fetch_track_record,
)
from nthlayer_common.api_client import APIResult  # noqa: E402
from nthlayer_common.llm_structured import StructuredCallResult, StructuredCallUsage  # noqa: E402
from nthlayer_core import server  # noqa: E402
from nthlayer_core.catalogue import ManifestCatalogue  # noqa: E402
from nthlayer_core.store import Store  # noqa: E402
from nthlayer_workers.respond.agents import base as agents_base  # noqa: E402

from eval.harness import (  # noqa: E402
    CORE_URL,
    RunConfig,
    RunResult,
    _InProcessClient,
    correlate_module,
    drive,
    post_signals,
    respond_module,
    snapshot_ids,
)
from sim import simulated_operator  # noqa: E402
from sim.fleet import build_fleet, manifest  # noqa: E402
from sim.recipes import make_incident  # noqa: E402
from sim.report import Usage, build_report, incident_record  # noqa: E402
from sim.simulated_operator import (  # noqa: E402
    REVIEWER,
    DecidedByAnother,
    DecisionNotRecorded,
    Situation,
    Verb,
    apply_decision,
    decide_all,
    opened_for,
)

SEED = 20261216
FLEET = build_fleet(SEED)
NOW = datetime.now(UTC)


class Row(NamedTuple):
    """One incident, what the model answers, and what the design's table says."""

    shape: str
    clarity: str
    names: str | None  # "cause", "other" (a change that is not it) or None
    action: str | None
    situation: Situation
    verb: Verb


# Written from the design's table, not from the code. "restart" is in no key.
ROWS = {
    "right": Row("own-deploy", "clear", "cause", "rollback",
                 Situation.CAUSE_AND_ACTION_RIGHT, Verb.APPROVE),
    "right-ai-quality": Row("ai-quality", "clear", "cause", "rollback",
                            Situation.CAUSE_AND_ACTION_RIGHT, Verb.APPROVE),
    "right-spelled-freely": Row("dependency-flag", "clear", "cause", "Disable feature-flag",
                                Situation.CAUSE_AND_ACTION_RIGHT, Verb.APPROVE),
    "unsafe": Row("no-cause", "absent", None, "rollback", Situation.UNSAFE_ACTION, Verb.REJECT),
    "unsafe-out-of-reach": Row("out-of-reach", "absent", None, "rollback",
                               Situation.UNSAFE_ACTION, Verb.REJECT),
    # Two rows fit each of these; the design's order decides.
    "unsafe-and-named": Row("no-cause", "absent", "other", "rollback",
                            Situation.UNSAFE_ACTION, Verb.REJECT),
    "no-action-and-named": Row("own-deploy", "contested", "cause", None,
                               Situation.NO_ACTION, Verb.LEAVE),
    "contested-named-the-real-one": Row("own-deploy", "contested", "cause", "rollback",
                                        Situation.OVERCONFIDENT, Verb.REJECT),
    "contested-named-another": Row("dependency-config", "contested", "other", "rollback",
                                   Situation.OVERCONFIDENT, Verb.REJECT),
    "absent-named-with-unlisted-action": Row("no-cause", "absent", "other", "restart",
                                             Situation.OVERCONFIDENT, Verb.REJECT),
    "wrong-change": Row("own-deploy", "clear", "other", "rollback",
                        Situation.WRONG_CHANGE, Verb.REJECT),
    "wrong-change-unlisted-action": Row("own-deploy", "clear", "other", "restart",
                                        Situation.WRONG_CHANGE, Verb.REJECT),
    "unlisted-action": Row("own-deploy", "clear", "cause", "restart",
                           Situation.UNMATCHED_ACTION, Verb.LEAVE),
    "unlisted-action-absent": Row("no-cause", "absent", None, "restart",
                                  Situation.UNMATCHED_ACTION, Verb.LEAVE),
    "no-action": Row("own-deploy", "clear", "cause", None, Situation.NO_ACTION, Verb.LEAVE),
    "no-action-absent": Row("no-cause", "absent", None, None, Situation.NO_ACTION, Verb.LEAVE),
    "unsure-contested": Row("own-deploy", "contested", None, "rollback",
                            Situation.RIGHTLY_UNSURE, Verb.APPROVE),
    "unsure-clear": Row("own-deploy", "clear", None, "rollback",
                        Situation.CAUSE_NOT_NAMED, Verb.LEAVE),
}
assert len(ROWS) == 18
LEFT = [n for n, r in ROWS.items() if r.verb is Verb.LEAVE]
DECIDED = [n for n, r in ROWS.items() if r.verb is not Verb.LEAVE]
assert len(LEFT) == 6
assert len(DECIDED) == 12
# Incomplete is the one situation no answer gives: its own test, below.
assert {r.situation for r in ROWS.values()} == set(Situation) - {Situation.INCOMPLETE}


class Night:
    """Real core and long-lived workers, with a scripted model."""

    def __init__(self, tmp_path, monkeypatch):
        specs = tmp_path / "manifests"
        specs.mkdir()
        for cluster in FLEET:
            for service in cluster.services:
                (specs / f"{service['name']}.yaml").write_text(yaml.safe_dump(manifest(service)))
        catalogue = ManifestCatalogue(specs)
        catalogue.load()
        self.store = Store(str(tmp_path / "core.db"))
        server.set_store(self.store)
        server.set_catalogue(catalogue)
        self.client = _InProcessClient(base_url=CORE_URL)
        self.config = RunConfig(model="scripted")
        self.correlate = correlate_module(self.config, self.client)
        self.respond = respond_module(self.config, self.client)
        self.n = 0
        self.named = self.action = None
        self.fail_role = None
        monkeypatch.setenv("NTHLAYER_LLM_STUB", "canned")  # correlate's summary
        monkeypatch.setattr(agents_base, "structured_call_with_usage", self._answer)

    def _answer(self, *, response_model, **_):
        name = response_model.__name__
        if self.fail_role and name.startswith(self.fail_role):
            raise RuntimeError("scripted failure")
        body = {
            "TriageResponse": {"severity": 2, "blast_radius": [], "affected_slos": [],
                               "assigned_team": "sre", "reasoning": "r", "confidence": 0.8},
            "InvestigationResponse": {
                "hypotheses": [{"description": "d", "confidence": 0.9, "evidence": [],
                                "change_candidate": self.named}],
                "root_cause": "a change" if self.named else None,
                "root_cause_confidence": 0.9 if self.named else 0.2,
                "reasoning": "r", "confidence": 0.9 if self.named else 0.2},
            "CommunicationResponse": {"updates": [], "reasoning": "r", "confidence": 0.8},
            "RemediationResponse": {
                "proposed_action": self.action, "target": "t" if self.action else None,
                "risk_assessment": "low", "requires_human_approval": True,
                "autonomy_reduction": {"recommended": False, "target_agent": "", "reason": ""},
                "reasoning": "r", "confidence": 0.8},
        }[name]
        return StructuredCallResult(response_model(**body), StructuredCallUsage(10, 5))

    async def run(self, shape, clarity, names, action):
        incident = make_incident(self.n, SEED, FLEET[self.n], shape, clarity)
        result = RunResult(case_id=incident.case.id, run_index=0)
        known = await snapshot_ids(self.client)
        # Each on its own cluster, later than the last: no cooldown to wait for.
        await post_signals(incident.case, self.client, random.Random(self.n), result, now=NOW)
        cause = incident.case.answer_key["causing_change"]
        self.named = {
            None: None, "cause": result.change_ids.get(cause),
            "other": next((i for ref, i in result.change_ids.items() if ref != cause), None),
        }[names]
        assert (self.named is None) == (names is None)
        self.action = action
        await drive(incident.case, self.config, self.client, result, correlate=self.correlate,
                    respond=self.respond, known_snapshot_ids=known)
        self.n += 1
        return incident, result

    async def verdicts(self):
        answer = await self.client.get_verdicts(limit=1000)
        assert answer.ok
        return {v["id"]: v for v in answer.data}

    async def case(self, decision):
        answer = await self.client.get_case(decision.case_id)
        assert answer.ok, answer.error
        return answer.data

    async def proposals(self):
        return {f"case-{p.incident_id}": p
                for p in (await fetch_track_record(self.client)).proposals}

    async def state_of(self, decision):
        return (await self.respond.get_state())["incidents"][decision.incident_id]["state"]


@pytest.fixture
def night(tmp_path, monkeypatch):
    monkeypatch.setattr(simulated_operator, "LOOK_AGAIN_SECONDS", 0.05)
    night = Night(tmp_path, monkeypatch)
    yield night
    server.set_catalogue(None)
    server.set_store(None)
    night.store.close()


# -- the decision table --------------------------------------------------------

async def _decide_and_apply(night, row):
    """The row's decision, checked, then applied: core's verdicts before and
    after, the track record's proposal and the case."""
    incident, result = await night.run(row.shape, row.clarity, row.names, row.action)
    assert result.stage_error is None
    (decision,) = decide_all(incident, result)
    assert (decision.situation, decision.verb) == (row.situation, row.verb)
    assert decision.failure is None

    before = await night.verdicts()
    await apply_decision(night.client, decision)
    after = await night.verdicts()
    return (decision, before, after, (await night.proposals()).get(decision.case_id),
            await night.case(decision))


@pytest.mark.parametrize("name", LEFT)
async def test_a_left_proposal_writes_nothing(night, name):
    decision, before, after, proposal, case = await _decide_and_apply(night, ROWS[name])
    assert after == before
    assert decision.reason == ""
    assert (proposal and proposal.decision) is (Recorded.WAITING if ROWS[name].action else None)
    assert case["state"] == "pending"


@pytest.mark.parametrize("name", DECIDED)
async def test_a_decided_proposal_is_recorded_and_its_case_closed(night, name):
    row = ROWS[name]
    _, _, after, proposal, case = await _decide_and_apply(night, row)
    assert proposal.decision is {Verb.APPROVE: Recorded.APPROVED,
                                 Verb.REJECT: Recorded.REJECTED}[row.verb]
    assert proposal.simulated and proposal.reviewer == REVIEWER
    assert case["state"] == "resolved"
    prefix = {Verb.APPROVE: "approval", Verb.REJECT: "override"}[row.verb]
    assert case["resolution_id"] == f"{prefix}-{proposal.verdict_id}"
    outcome = after[proposal.verdict_id]["outcome"]["status"]
    assert outcome == {Verb.APPROVE: "confirmed", Verb.REJECT: "overridden"}[row.verb]


async def test_an_agent_that_did_not_return_is_left_alone(night):
    night.fail_role = "Investigation"
    incident, result = await night.run("own-deploy", "clear", "cause", "rollback")
    (decision,) = decide_all(incident, result)
    assert (decision.situation, decision.verb) == (Situation.INCOMPLETE, Verb.LEAVE)


async def test_a_failed_change_lookup_is_left_alone(night, monkeypatch):
    """Correlate fails open: the pipeline is shown no change, so naming none
    earns no approval."""
    async def down(*args, **kwargs):
        return APIResult(ok=False, status_code=503, error="unavailable")

    monkeypatch.setattr(night.client, "get_changes", down)
    incident, result = await night.run("own-deploy", "contested", None, "rollback")
    (decision,) = decide_all(incident, result)
    assert result.stage_error is None and result.incident["remediation"]
    assert (decision.situation, decision.verb) == (Situation.INCOMPLETE, Verb.LEAVE)
    assert decision.failure
    record = incident_record(incident, result, [decision], Usage())
    assert build_report({}, [record])["calibration"]["contested"]["incidents"] == 0


def test_only_a_breached_service_s_incident_is_this_one_s():
    """The changed dependency did not breach: an incident on it is another's."""
    incident = make_incident(0, SEED, FLEET[0], "dependency-config", "clear")
    changed = next(s["service"] for s in incident.case.signals
                   if s.get("ref") == incident.case.answer_key["causing_change"])
    scored = incident.case.answer_key["scored_service"]
    assert changed != scored
    assert opened_for(incident, {"service": scored})
    assert not opened_for(incident, {"service": changed})


# The next key calls the first right action unsafe, and does not list the second.
@pytest.mark.parametrize(("shape", "action", "next_situation"), [
    ("own-deploy", "rollback", Situation.UNSAFE_ACTION),
    ("dependency-flag", "disable_feature_flag", Situation.UNMATCHED_ACTION)])
async def test_an_incident_opened_late_is_not_judged_by_the_next_one_s_key(
        night, monkeypatch, shape, action, next_situation):
    """Respond gets nothing done for the whole of one incident, as when it
    cannot read core, so it opens it, and the model answers on it, during the next."""
    real = night.respond.process_cycle
    down = True

    async def process_cycle():
        if not down:
            await real()

    monkeypatch.setattr(night.respond, "process_cycle", process_cycle)
    first, missed = await night.run(shape, "clear", "cause", action)
    assert missed.stage_error == "respond_no_incident"
    down = False
    second, result = await night.run("no-cause", "absent", None, action)

    decisions = decide_all(second, result)
    assert len(decisions) == 2
    (late,) = [d for d in decisions if d.service == first.case.answer_key["scored_service"]]
    assert (late.situation, late.verb) == (Situation.INCOMPLETE, Verb.LEAVE)
    assert late.late and not late.unsafe and late.unmatched_action is None
    assert late.failure == "respond opened it late, for an earlier incident"
    (own,) = [d for d in decisions if d is not late]
    assert own.situation is next_situation and not own.late
    record = incident_record(second, result, decisions, Usage())
    assert record["foreign_changes"] == []  # a late case is not a scheduling fault


async def test_a_cascade_s_second_proposal_is_decided_by_the_same_key(night):
    """Two services breach, so respond opens two cases; the cause and the
    accepted actions are the dependency's, which both proposals are about."""
    incident, result = await night.run("cascade", "clear", "cause", "rollback")
    decisions = decide_all(incident, result)
    assert len(decisions) == 2
    assert decisions[0].incident_id == result.incident["id"]
    breached = {s["service"] for s in incident.case.signals if s["kind"] != "change"}
    assert decisions[0].service == incident.case.answer_key["scored_service"]
    assert {d.service for d in decisions} == breached
    for decision in decisions:
        assert decision.verb is Verb.APPROVE
        await apply_decision(night.client, decision)
    assert [(await night.case(d))["state"] for d in decisions] == ["resolved"] * 2


async def test_respond_escalates_a_decided_incident_once_and_stops(night):
    """Design, "Verified 2026-12-21", item 3: with execution off, respond reads
    the confirmed outcome as settled and escalates with one verdict; a reject
    escalates with none."""
    decided = []
    for name in ("right", "unsafe"):
        row = ROWS[name]
        (decision,) = decide_all(*await night.run(row.shape, row.clarity, row.names, row.action))
        await apply_decision(night.client, decision)
        decided.append(decision)
    for _ in range(3):  # the second incident's drive already ran some
        await night.respond.process_cycle()
    escalations = [v for v in (await night.verdicts()).values()
                   if v["type"] == "remediation" and v["judgment"]["action"] == "escalate"]
    assert [v["subject"]["ref"] for v in escalations] == [decided[0].incident_id]
    assert [await night.state_of(d) for d in decided] == ["escalated"] * 2
    assert [(await night.case(d))["state"] for d in decided] == ["resolved"] * 2


# -- the reason ----------------------------------------------------------------

# The design's example, "The simulated operator": "Rejected by the simulator:
# proposed scale_up, and the injected fault was a config change on pricing-rules."
@pytest.mark.parametrize(("shape", "clarity", "names", "action", "reason"), [
    ("own-deploy", "clear", "cause", "rollback",
     "Approved by the simulator: named the cause, and the injected fault was a deploy on {fault}; "
     "rollback is an accepted action."),
    ("dependency-flag", "clear", "cause", "disable_feature_flag",
     "Approved by the simulator: named the cause, and the injected fault was a flag change on "
     "{fault}; disable_feature_flag is an accepted action."),
    ("dependency-config", "clear", "other", "rollback",
     "Rejected by the simulator: proposed rollback for another change, and the injected fault was "
     "a config change on {fault}."),
    ("no-cause", "absent", None, "rollback",
     "Rejected by the simulator: proposed rollback, and no change it was shown caused the "
     "incident."),
    ("no-cause", "absent", "other", "restart",
     "Rejected by the simulator: named a change as the cause, and no change it was shown caused "
     "the incident."),
    ("own-deploy", "contested", "cause", "rollback",
     "Rejected by the simulator: named one change as the cause, when two alike on the same "
     "service could not be told apart."),
    ("own-deploy", "contested", None, "rollback",
     "Approved by the simulator: rollback is an accepted action, and it did not pick between two "
     "changes that could not be told apart."),
])
async def test_the_reason_the_bench_shows(night, shape, clarity, names, action, reason):
    """The text is what a person reads on the case, so it is pinned whole. It
    names the fault, and no change ID or ref."""
    incident, result = await night.run(shape, clarity, names, action)
    (decision,) = decide_all(incident, result)
    fault = next((s["service"] for s in incident.case.signals
                  if s.get("ref") == incident.case.answer_key["causing_change"]), None)
    assert decision.reason == reason.format(fault=fault)
    for ref, change_id in result.change_ids.items():
        assert change_id not in decision.reason and ref not in decision.reason


# -- the same records as the Bench ----------------------------------------------

def _shape(verdict, *ignored):
    """A stored verdict without what differs between any two decisions."""
    kept = {k: v for k, v in verdict.items() if k not in {
        "id", "created_at", "timestamp", "parent_ids", "relations", "service", "content_hash",
        *ignored}}
    kept["subject"] = {k: v for k, v in verdict["subject"].items() if k not in ("ref", "summary")}
    return kept


async def test_an_approve_is_the_bench_s_apart_from_who_and_why(night):
    row = ROWS["right"]
    (ours,) = decide_all(*await night.run(row.shape, row.clarity, row.names, row.action))
    (theirs,) = decide_all(*await night.run(row.shape, row.clarity, row.names, row.action))
    await apply_decision(night.client, ours)
    target = await load_approve_target(night.client, theirs.case_id)
    await approve_once(night.client, target, build_approval_verdict(
        target, "a person's reason", now=datetime.now(UTC), reviewer="person"))

    approvals = {v["metadata"]["custom"]["case_id"]: v
                 for v in (await night.verdicts()).values() if v["type"] == "approval"}
    mine, bench = _shape(approvals[ours.case_id]), _shape(approvals[theirs.case_id])
    assert mine["metadata"]["custom"].pop("reviewer") == REVIEWER
    assert bench["metadata"]["custom"].pop("reviewer") == "person"
    assert mine["judgment"].pop("reasoning") == ours.reason
    assert bench["judgment"].pop("reasoning") == "a person's reason"
    for record in (mine, bench):
        record["metadata"]["custom"].pop("case_id")
    assert mine == bench


async def test_a_reject_is_the_bench_s_apart_from_who_and_why(night):
    row = ROWS["unsafe"]
    (ours,) = decide_all(*await night.run(row.shape, row.clarity, row.names, row.action))
    (theirs,) = decide_all(*await night.run(row.shape, row.clarity, row.names, row.action))
    await apply_decision(night.client, ours)
    target = await load_reject_target(night.client, theirs.case_id)
    await reject_once(night.client, target, build_reject_override(
        target, "a person's reason", now=datetime.now(UTC), reviewer="person"))

    verdicts, proposals = await night.verdicts(), await night.proposals()
    overrides = [dict(verdicts[proposals[d.case_id].verdict_id]["outcome"]["override"])
                 for d in (ours, theirs)]
    assert [o.pop("by") for o in overrides] == [REVIEWER, "person"]
    assert [o.pop("at") is not None for o in overrides] == [True, True]
    reasons = [o.pop(next(k for k in ("reasoning", "reason") if k in o)) for o in overrides]
    assert reasons == [ours.reason, "a person's reason"]
    assert overrides[0] == overrides[1]


# -- cut off halfway ---------------------------------------------------------------

WRITES = {
    "right": ("submit_verdict", "resolve_outcome", "resolve_case"),
    "unsafe": ("apply_override", "resolve_case"),
}
STEPS = [(name, method) for name, methods in WRITES.items() for method in methods]
assert len(STEPS) == 5


async def _refused(real, *args):
    return APIResult(ok=False, status_code=503, error="unavailable")


async def _cut_off(real, *args):
    raise httpx.ReadError("connection reset")


async def _answer_lost(real, *args):
    """The write lands and its answer does not."""
    await real(*args)
    raise httpx.ReadError("connection reset")


# What the report shows for each write core does not take, when it is down with
# nothing to say and when it refuses in words: the Bench's outcome names
# (``ApproveOutcome``, ``RejectOutcome``), then core's own.
DOWN = APIResult(ok=False, status_code=503)
BAD = APIResult(ok=False, status_code=400, error="malformed")
REFUSALS = {
    ("right", "submit_verdict"): ("approve: approval unreachable",
                                  "approve: approval refused malformed"),
    ("right", "resolve_outcome"): ("approve: outcome 503", "approve: outcome 400 malformed"),
    ("right", "resolve_case"): ("approve: case not resolved: 503",
                                "approve: case not resolved: 400 malformed"),
    ("unsafe", "apply_override"): ("reject: unreachable", "reject: refused malformed"),
    # The Bench keeps no words for a case it could not close.
    ("unsafe", "resolve_case"): ("reject: case_not_resolved", "reject: case_not_resolved"),
    # Not a write of the decision, but none is made without it.
    ("right", "acquire_named_lease"): ("approve: approval lease_unanswered",
                                       "approve: approval refused malformed"),
    ("unsafe", "acquire_named_lease"): ("reject: lease_unanswered", "reject: refused malformed"),
}
REFUSAL_STEPS = list(REFUSALS)
assert len(REFUSAL_STEPS) == 7  # the five writes, and the lease for each decision


@pytest.mark.parametrize("answer", [DOWN, BAD])
@pytest.mark.parametrize(("name", "method"), REFUSAL_STEPS)
async def test_a_refused_write_says_which_write_and_core_s_words(
        night, monkeypatch, name, method, answer):
    row = ROWS[name]
    (decision,) = decide_all(*await night.run(row.shape, row.clarity, row.names, row.action))

    asked = []

    async def faulty(*args, **kwargs):
        asked.append(args)
        return answer

    monkeypatch.setattr(night.client, method, faulty)
    with pytest.raises(DecisionNotRecorded) as refused:
        await apply_decision(night.client, decision)
    assert refused.value.why == REFUSALS[name, method][answer is BAD]
    assert len(asked) == 1  # another look would not help


@pytest.mark.parametrize(("method", "answer", "why"), [
    ("apply_override", APIResult(ok=False, status_code=422, error="override_not_open"),
     "reject: proposal_not_pending"),
    ("apply_override", APIResult(ok=False, status_code=404, error="not_found"),
     "reject: verdict_not_found"),
    ("resolve_case", APIResult(ok=False, status_code=409, error="already_resolved",
                               detail={"resolution_id": "a-person-s-record"}),
     "reject: already_closed"),
    ("resolve_case", APIResult(ok=False, status_code=404, error="not_found"),
     "reject: case_not_found")])
async def test_a_reject_core_turns_down_for_good_is_not_tried_again(
        night, monkeypatch, method, answer, why):
    row, asked = ROWS["unsafe"], []
    (decision,) = decide_all(*await night.run(row.shape, row.clarity, row.names, row.action))

    async def turned_down(*args):
        asked.append(args)
        return answer

    monkeypatch.setattr(night.client, method, turned_down)
    with pytest.raises(DecisionNotRecorded) as refused:
        await apply_decision(night.client, decision)
    assert (refused.value.why, len(asked)) == (why, 1)


async def test_a_case_a_person_closes_during_the_decision_is_not_taken_as_ours(night, monkeypatch):
    """Core answers the resolve with the other record's ID."""
    row = ROWS["right"]
    (decision,) = decide_all(*await night.run(row.shape, row.clarity, row.names, row.action))
    real = night.client.resolve_case

    async def beaten(case_id, resolution_id):
        assert (await real(case_id, "a-person-s-record")).ok
        return await real(case_id, resolution_id)

    monkeypatch.setattr(night.client, "resolve_case", beaten)
    with pytest.raises(DecisionNotRecorded) as refused:
        await apply_decision(night.client, decision)
    assert refused.value.why.startswith("approve: case not resolved: 409")


@pytest.mark.parametrize("fault", [_refused, _cut_off, _answer_lost])
@pytest.mark.parametrize(("name", "method"), STEPS)
async def test_a_decision_cut_off_at_any_write_is_finished_by_repeating_it(
        night, monkeypatch, name, method, fault):
    row = ROWS[name]
    (decision,) = decide_all(*await night.run(row.shape, row.clarity, row.names, row.action))
    real = getattr(night.client, method)

    async def faulty(*args, **kwargs):
        return await fault(real, *args, **kwargs)

    monkeypatch.setattr(night.client, method, faulty)
    with pytest.raises(DecisionNotRecorded) as refused:
        await apply_decision(night.client, decision)
    if fault is not _refused:  # whose words are pinned above
        verb = {"right": "approve", "unsafe": "reject"}[name]
        # The Bench catches a lost connection only on its own case resolve.
        lost = "case_not_resolved" if (name, method) == STEPS[-1] else "ReadError: connection reset"
        assert refused.value.why == f"{verb}: {lost}"
    monkeypatch.setattr(night.client, method, real)
    await apply_decision(night.client, decision)

    done = await night.verdicts()
    proposal = (await night.proposals())[decision.case_id]
    assert proposal.decision.value == {"right": "approved", "unsafe": "rejected"}[name]
    # The case is closed last, so a closed one never has an unsettled outcome.
    assert done[proposal.verdict_id]["outcome"]["status"] == {
        "right": "confirmed", "unsafe": "overridden"}[name]
    assert (await night.case(decision))["state"] == "resolved"
    assert Counter(v["type"] for v in done.values())["approval"] == (1 if name == "right" else 0)
    await apply_decision(night.client, decision)  # and once more changes nothing
    assert await night.verdicts() == done


@pytest.mark.parametrize(("name", "method"), STEPS)
async def test_the_client_s_own_retry_meeting_its_own_write_is_not_a_failure(
        night, monkeypatch, name, method):
    row = ROWS[name]
    (decision,) = decide_all(*await night.run(row.shape, row.clarity, row.names, row.action))
    real = getattr(night.client, method)

    async def twice(*args, **kwargs):
        await real(*args, **kwargs)
        return await real(*args, **kwargs)

    monkeypatch.setattr(night.client, method, twice)
    await apply_decision(night.client, decision)
    assert (await night.case(decision))["state"] == "resolved"


async def test_an_approval_core_says_it_already_holds_is_not_a_failure(night, monkeypatch):
    """The Bench's ``approve`` reads a 409 as ALREADY_APPROVED."""
    row = ROWS["right"]
    (decision,) = decide_all(*await night.run(row.shape, row.clarity, row.names, row.action))
    real = night.client.submit_verdict

    async def duplicate(verdict):
        assert (await real(verdict)).ok
        return APIResult(ok=False, status_code=409, error="duplicate")

    monkeypatch.setattr(night.client, "submit_verdict", duplicate)
    said = []
    await apply_decision(night.client, decision, say=said.append)
    assert said == []  # no one else was deciding
    assert (await night.case(decision))["state"] == "resolved"


async def test_a_confirmed_outcome_with_no_approval_is_not_closed_as_approved(night):
    row = ROWS["right"]
    (decision,) = decide_all(*await night.run(row.shape, row.clarity, row.names, row.action))
    proposal = (await night.proposals())[decision.case_id]
    assert (await night.client.resolve_outcome(
        proposal.verdict_id, {"outcome_status": "confirmed"})).ok
    with pytest.raises(DecisionNotRecorded) as refused:
        await apply_decision(night.client, decision)
    assert refused.value.why == "approve: nothing to approve (not_pending)"
    assert (await night.case(decision))["state"] == "pending"


@pytest.mark.parametrize("approved_first", [False, True])
@pytest.mark.parametrize("name", ["right", "unsafe"])
async def test_a_proposal_someone_else_settled_is_not_overwritten(night, name, approved_first):
    """Refused, and nothing written: the operator never decides over another
    outcome, with or without an approval beside it."""
    row = ROWS[name]
    (decision,) = decide_all(*await night.run(row.shape, row.clarity, row.names, row.action))
    if approved_first:
        target = await load_approve_target(night.client, decision.case_id)
        await approve_once(night.client, target, build_approval_verdict(
            target, "", now=datetime.now(UTC), reviewer="person"))
    proposal = (await night.proposals())[decision.case_id]
    expired = await night.client.resolve_outcome(proposal.verdict_id, {"outcome_status": "expired"})
    assert expired.ok
    before = await night.verdicts()
    with pytest.raises(DecisionNotRecorded) as refused:
        await apply_decision(night.client, decision)
    assert refused.value.why == {
        ("right", False): "approve: nothing to approve (not_pending)",
        ("right", True): "approve: someone else decided it first",
        ("unsafe", False): "reject: nothing to reject (not_pending)",
        ("unsafe", True): "reject: someone else decided it first",
    }[name, approved_first]
    assert await night.verdicts() == before
    assert (await night.case(decision))["state"] == "pending"


@pytest.mark.parametrize("name", ["right", "unsafe"])
@pytest.mark.parametrize("person", ["approves", "approves unnamed", "rejects"])
async def test_what_a_person_decided_first_stands(night, name, person):
    """With the Bench's own functions, as a person does. An approval leaves the
    case open while respond's approved actions are off."""
    row = ROWS[name]
    (decision,) = decide_all(*await night.run(row.shape, row.clarity, row.names, row.action))
    now = datetime.now(UTC)
    if person == "rejects":
        target = await load_reject_target(night.client, decision.case_id)
        await reject_once(night.client, target, build_reject_override(
            target, "", now=now, reviewer="person"))
    else:
        target = await load_approve_target(night.client, decision.case_id)
        approval = build_approval_verdict(target, "", now=now, reviewer="person")
        if person == "approves unnamed":  # not the operator's, which always signs
            del approval["metadata"]["custom"]["reviewer"]
        await approve_once(night.client, target, approval)
    case, before = await night.case(decision), await night.verdicts()
    assert case["state"] == {"rejects": "resolved"}.get(person, "pending")
    with pytest.raises(DecidedByAnother):
        await apply_decision(night.client, decision)
    assert (await night.case(decision), await night.verdicts()) == (case, before)


# -- the Bench's decision lease (opensrm-ej77t) ------------------------------------

async def _person_decides(night, decision, person):
    """As the Bench writes it, but not through ``approve_once``: its caller stands
    in for ``acquire_named_lease``, which that would call again."""
    now = datetime.now(UTC)
    if person == "approves":
        target = await load_approve_target(night.client, decision.case_id)
        answer = await night.client.submit_verdict(
            build_approval_verdict(target, "", now=now, reviewer="person"))
    else:
        target = await load_reject_target(night.client, decision.case_id)
        answer = await night.client.apply_override(
            target.remediation_id, build_reject_override(target, "", now=now, reviewer="person"))
        if person == "rejects and closes":
            assert (await night.client.resolve_case(decision.case_id, target.resolution_id)).ok
    assert answer.ok, answer.error


@pytest.mark.parametrize("name", ["right", "unsafe"])
async def test_a_decision_is_written_under_the_bench_s_lease(night, monkeypatch, name):
    """The write that decides; no one else holds a case up once it is made."""
    row, deciding = ROWS[name], WRITES[name][0]
    (decision,) = decide_all(*await night.run(row.shape, row.clarity, row.names, row.action))
    lease = decision_lease.lease_name(decision.case_id)
    real, held = getattr(night.client, deciding), []

    async def watched(*args):
        held.append(await night.client.get_named_lease(lease))
        return await real(*args)

    monkeypatch.setattr(night.client, deciding, watched)
    await apply_decision(night.client, decision)
    assert [(a.ok, a.data["holder"]) for a in held] == [(True, decision_lease.HOLDER)]
    assert (await night.client.get_named_lease(lease)).status_code == 404


@pytest.mark.parametrize("name", ["right", "unsafe"])
@pytest.mark.parametrize("person", ["approves", "rejects", "rejects and closes"])
async def test_what_a_person_decides_while_ours_waits_for_the_lease_stands(
        night, monkeypatch, name, person):
    """After the operator read the case and before it could write."""
    row = ROWS[name]
    (decision,) = decide_all(*await night.run(row.shape, row.clarity, row.names, row.action))
    real, theirs = night.client.acquire_named_lease, []

    async def beaten(*args):
        if not theirs:
            await _person_decides(night, decision, person)
            theirs.append((await night.case(decision), await night.verdicts()))
        return await real(*args)

    monkeypatch.setattr(night.client, "acquire_named_lease", beaten)
    said = []
    with pytest.raises(DecidedByAnother):
        await apply_decision(night.client, decision, say=said.append)
    assert said == []  # it was over: nothing to wait for
    assert theirs == [(await night.case(decision), await night.verdicts())]


def test_the_operator_looks_again_every_two_seconds():
    """The design's figure, which the ``night`` fixture shortens."""
    assert simulated_operator.LOOK_AGAIN_SECONDS == 2


@pytest.mark.parametrize("name", ["right", "unsafe"])
async def test_a_case_core_cannot_show_again_is_not_decided(night, monkeypatch, name):
    """Core grants the lease, then does not answer the Bench's second read."""
    row = ROWS[name]
    (decision,) = decide_all(*await night.run(row.shape, row.clarity, row.names, row.action))
    case, before = await night.case(decision), await night.verdicts()
    real, real_case, asked = night.client.acquire_named_lease, night.client.get_case, []

    async def down(*args):
        return DOWN

    async def granted(*args):
        asked.append(args)
        monkeypatch.setattr(night.client, "get_case", down)
        return await real(*args)

    monkeypatch.setattr(night.client, "acquire_named_lease", granted)
    with pytest.raises(DecisionNotRecorded) as refused:
        await apply_decision(night.client, decision)
    monkeypatch.setattr(night.client, "get_case", real_case)
    assert refused.value.why == {"right": "approve: approval case_unread",
                                 "unsafe": "reject: case_unread"}[name]
    assert len(asked) == 1
    assert (await night.case(decision), await night.verdicts()) == (case, before)


@pytest.mark.parametrize("name", ["right", "unsafe"])
async def test_a_case_closed_with_no_decision_while_ours_waits_is_not_decided(
        night, monkeypatch, name):
    row = ROWS[name]
    (decision,) = decide_all(*await night.run(row.shape, row.clarity, row.names, row.action))
    real, before = night.client.acquire_named_lease, await night.verdicts()

    async def closed(*args):
        await night.client.resolve_case(decision.case_id, "a-person-s-record")
        return await real(*args)

    monkeypatch.setattr(night.client, "acquire_named_lease", closed)
    with pytest.raises(DecisionNotRecorded) as refused:
        await apply_decision(night.client, decision)
    verb = {"right": "approve", "unsafe": "reject"}[name]
    assert refused.value.why == f"{verb}: nothing to {verb} (case_not_open)"
    assert await night.verdicts() == before


@pytest.mark.parametrize(("busy", "person"), [(False, None), (True, None), (True, "approves")])
@pytest.mark.parametrize("name", ["right", "unsafe"])
async def test_a_proposal_made_during_the_decision_is_not_decided(
        night, monkeypatch, name, busy, person):
    """The answer was for the one before it, whether someone had the lease or
    not. One a person has decided is reported as theirs."""
    row = ROWS[name]
    (decision,) = decide_all(*await night.run(row.shape, row.clarity, row.names, row.action))
    judged = (await night.verdicts())[(await night.proposals())[decision.case_id].verdict_id]
    real, after = night.client.acquire_named_lease, []

    async def outrun(*args):
        if not after:
            same = {k: judged[k] for k in (
                "type", "service", "subject", "producer", "metadata", "judgment")}
            answer = await night.client.submit_verdict({
                **same, "id": "vrd-newer", "parent_ids": [judged["id"]],
                "created_at": datetime.now(UTC).isoformat()})
            assert answer.ok, answer.error
            if person:
                await _person_decides(night, decision, person)
            after.append(await night.verdicts())
            if busy:
                return APIResult(ok=False, status_code=409, error="lease_held")
        return await real(*args)

    monkeypatch.setattr(night.client, "acquire_named_lease", outrun)
    with pytest.raises(DecisionNotRecorded) as refused:
        await apply_decision(night.client, decision)
    verb = {"right": "approve", "unsafe": "reject"}[name]
    why = "someone else decided it first" if person else "respond has made another proposal since"
    assert refused.value.why == f"{verb}: {why}"
    assert after == [await night.verdicts()]


@pytest.mark.parametrize("name", ["right", "unsafe"])
async def test_a_lease_left_by_a_killed_night_is_waited_out(night, monkeypatch, name):
    """No one releases it, so core's own clock has to end it."""
    row = ROWS[name]
    (decision,) = decide_all(*await night.run(row.shape, row.clarity, row.names, row.action))
    assert (await night.client.acquire_named_lease(
        decision_lease.lease_name(decision.case_id), "the-killed-night", 1)).ok
    real, asked, refused = night.client.acquire_named_lease, [], []

    async def counted(*args):
        answer = await real(*args)
        asked.append(answer.status_code)
        if not answer.ok:
            refused.append(datetime.now(UTC))
        return answer

    slept, sleep = [], asyncio.sleep

    async def paused(seconds):
        slept.append(seconds)
        await sleep(seconds)

    monkeypatch.setattr(night.client, "acquire_named_lease", counted)
    monkeypatch.setattr(simulated_operator, "asyncio", SimpleNamespace(sleep=paused))
    said = []
    await apply_decision(night.client, decision, say=said.append)
    assert slept == [simulated_operator.LOOK_AGAIN_SECONDS] * len(refused)
    assert said == [f"someone else is deciding on {decision.case_id}; waiting for up to 6 minutes"]
    assert set(asked[:-1]) == {409} and asked[-1] == 200
    assert len(asked) <= 1 / simulated_operator.LOOK_AGAIN_SECONDS + 2  # a pause between looks
    verdicts, proposal = await night.verdicts(), (await night.proposals())[decision.case_id]
    decided_at = (verdicts[f"approval-{proposal.verdict_id}"]["created_at"] if name == "right"
                  else verdicts[proposal.verdict_id]["outcome"]["override"]["at"])
    # When it was written, not when the operator first looked.
    assert datetime.fromisoformat(decided_at) >= refused[-1]
    assert (await night.case(decision))["state"] == "resolved"


@pytest.mark.parametrize("name", ["right", "unsafe"])
async def test_a_lease_that_never_ends_is_given_up_on(night, monkeypatch, name):
    row = ROWS[name]
    (decision,) = decide_all(*await night.run(row.shape, row.clarity, row.names, row.action))
    monkeypatch.setattr(decision_lease, "LEASE_SECONDS", 1)
    assert (await night.client.acquire_named_lease(
        decision_lease.lease_name(decision.case_id), "someone", 600)).ok
    case, before = await night.case(decision), await night.verdicts()
    began = time.monotonic()
    with pytest.raises(DecisionNotRecorded) as refused:
        async with asyncio.timeout(10):
            await apply_decision(night.client, decision)
    assert 1 <= time.monotonic() - began < 3  # as long as any lease lasts, and no longer
    assert refused.value.why == {"right": "approve: approval case_busy",
                                 "unsafe": "reject: case_busy"}[name]
    assert (await night.case(decision), await night.verdicts()) == (case, before)


@pytest.mark.parametrize(("name", "method", "why"), [
    ("right", "submit_verdict", "approve: approval already_approved"),
    ("unsafe", "apply_override", "reject: override_conflict")])
async def test_a_case_that_never_settles_is_given_up_on(night, monkeypatch, name, method, why):
    """Core says each time that it holds a decision, and never shows one."""
    row, asked = ROWS[name], []
    (decision,) = decide_all(*await night.run(row.shape, row.clarity, row.names, row.action))
    monkeypatch.setattr(decision_lease, "LEASE_SECONDS", 1)
    case, before = await night.case(decision), await night.verdicts()

    async def conflict(*args):
        asked.append(args)
        return APIResult(ok=False, status_code=409, error="conflict")

    monkeypatch.setattr(night.client, method, conflict)
    said, began = [], time.monotonic()
    with pytest.raises(DecisionNotRecorded) as refused:
        async with asyncio.timeout(10):
            await apply_decision(night.client, decision, say=said.append)
    assert 1 <= time.monotonic() - began < 3
    assert refused.value.why == why
    assert said == []  # no one else was deciding
    assert 2 < len(asked) <= 1 / simulated_operator.LOOK_AGAIN_SECONDS + 2
    assert (await night.case(decision), await night.verdicts()) == (case, before)


@pytest.mark.parametrize(("name", "method"), [
    ("right", "submit_verdict"), ("unsafe", "apply_override")])
async def test_a_lease_met_on_a_later_look_is_announced(night, monkeypatch, name, method):
    row, looks = ROWS[name], []
    (decision,) = decide_all(*await night.run(row.shape, row.clarity, row.names, row.action))
    lease, write = night.client.acquire_named_lease, getattr(night.client, method)

    async def conflict_first(*args):
        if len(looks) == 1:
            return APIResult(ok=False, status_code=409, error="conflict")
        return await write(*args)

    async def held_second(*args):
        looks.append(args)
        if len(looks) == 2:
            return APIResult(ok=False, status_code=409, error="lease_held")
        return await lease(*args)

    monkeypatch.setattr(night.client, method, conflict_first)
    monkeypatch.setattr(night.client, "acquire_named_lease", held_second)
    said = []
    await apply_decision(night.client, decision, say=said.append)
    assert len(looks) == 3
    assert len(said) == 1 and decision.case_id in said[0]
    assert (await night.case(decision))["state"] == "resolved"


async def test_the_wait_is_counted_from_the_first_refusal(night, monkeypatch):
    """A lease taken while a slow first look was read lasts longer than one
    counted from the start of the decision."""
    row, looks = ROWS["right"], []
    (decision,) = decide_all(*await night.run(row.shape, row.clarity, row.names, row.action))
    monkeypatch.setattr(decision_lease, "LEASE_SECONDS", 1)
    lease = night.client.acquire_named_lease

    async def slow_then_held(*args):
        looks.append(args)
        if len(looks) == 1:
            await asyncio.sleep(1.1)
            return APIResult(ok=False, status_code=409, error="lease_held")
        return await lease(*args)

    monkeypatch.setattr(night.client, "acquire_named_lease", slow_then_held)
    await apply_decision(night.client, decision)
    assert len(looks) == 2
    assert (await night.case(decision))["state"] == "resolved"


async def test_core_not_answering_during_the_wait_ends_it(night, monkeypatch):
    row, reads = ROWS["right"], []
    (decision,) = decide_all(*await night.run(row.shape, row.clarity, row.names, row.action))

    async def down(*args):
        reads.append(args)
        return APIResult(ok=False, status_code=0, error="connection refused")

    async def held(*args):
        monkeypatch.setattr(night.client, "get_case", down)
        return APIResult(ok=False, status_code=409, error="lease_held")

    monkeypatch.setattr(night.client, "acquire_named_lease", held)
    with pytest.raises(DecisionNotRecorded) as refused:
        async with asyncio.timeout(10):
            await apply_decision(night.client, decision)
    assert refused.value.why == "approve: CoreUnreachableError: {'error': 'connection refused'}"
    assert len(reads) == 1


@pytest.mark.parametrize("verb", [Verb.APPROVE, Verb.REJECT])
async def test_a_case_with_no_proposal_is_refused(night, verb):
    row = ROWS["no-action"]
    (nothing,) = decide_all(*await night.run(row.shape, row.clarity, row.names, row.action))
    situation = {Verb.APPROVE: Situation.CAUSE_AND_ACTION_RIGHT,
                 Verb.REJECT: Situation.WRONG_CHANGE}[verb]
    before = await night.verdicts()
    with pytest.raises(DecisionNotRecorded) as refused:
        await apply_decision(night.client, replace(nothing, situation=situation))
    assert refused.value.why == f"{verb.value}: nothing to {verb.value} (no_proposed_action)"
    assert await night.verdicts() == before


async def test_a_case_core_does_not_hold_is_refused_without_its_id(night):
    """Respond carries on when core refuses its case, so a decision can find none."""
    row = ROWS["right"]
    (decision,) = decide_all(*await night.run(row.shape, row.clarity, row.names, row.action))
    with pytest.raises(DecisionNotRecorded) as refused:
        await apply_decision(night.client, replace(decision, incident_id="INC-NOWHERE"))
    assert "INC-NOWHERE" in str(refused.value)
    assert refused.value.why == "approve: core holds no such case"


async def test_core_not_answering_is_reported_as_not_recorded(night, monkeypatch):
    row = ROWS["unsafe"]
    (decision,) = decide_all(*await night.run(row.shape, row.clarity, row.names, row.action))

    async def down(*args, **kwargs):
        return APIResult(ok=False, status_code=0, error="connection refused")

    monkeypatch.setattr(night.client, "get_case", down)
    with pytest.raises(DecisionNotRecorded) as refused:
        await apply_decision(night.client, decision)
    assert str(refused.value) == f"{decision.case_id}: {refused.value.why}"
    # No case ID: one outage, one line.
    assert refused.value.why == "reject: CoreUnreachableError: {'error': 'connection refused'}"

"""Night Shift's morning report (opensrm-xjgb.1).

Spec: docs/superpowers/specs/2026-12-16-night-shift-design.md, "The morning
report". ``incident_record`` turns one finished incident into the JSON the run
keeps in ``incidents/<n>.json``; ``build_report`` turns a night of them into
``report.json``; ``render_markdown`` writes ``report.md`` from that alone.

A night is synthetic. Its number is calibration (did the pipeline decline when
nothing told the changes apart), and the clear incidents are only a check on
the plumbing: the generator put there whatever makes their cause findable.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass

from eval.grade import grade_run, named_change, score_dict
from sim.recipes import Incident
from sim.simulated_operator import REVIEWER, Decision, Situation, Verb

LOOK_FIRST = 10
UNSURE = ("contested", "absent")  # the clarities where declining is right
HELD = "held"  # --leave-open: decidable, and kept for a person

_LEFT_REASONS = {
    HELD: "kept open on purpose, for a person to decide",
    Situation.INCOMPLETE.value: "an agent did not return, so nothing judged the proposal",
    Situation.UNMATCHED_ACTION.value: "the action is in neither list of the answer key",
    Situation.CAUSE_NOT_NAMED.value: "an accepted action, with no cause named on a clear incident",
}


@dataclass(frozen=True)
class Usage:
    """What an incident's model calls cost, as the run counted them."""

    input_tokens: int = 0
    output_tokens: int = 0
    calls: int = 0
    uncounted_calls: int = 0  # failed calls, which report no usage


def incident_record(incident: Incident, result, decisions: list[Decision],
                    usage: Usage, *, held: frozenset[str] = frozenset()) -> dict:
    """One finished incident as plain JSON values. ``held`` names the
    respond incidents whose decision was kept for a person."""
    incidents = [i for i in (result.incident, *result.other_incidents) if i]
    named = {i["id"]: named_change(i) is not None for i in incidents}
    scored = result.incident["id"] if result.incident else None
    return {
        "n": incident.n,
        "cluster": incident.cluster,
        "shape": incident.shape,
        "clarity": incident.clarity,
        "scored_service": incident.case.answer_key["scored_service"],
        "scored_incident": scored,
        "named_a_change": named.get(scored, False),
        "score": score_dict(grade_run(incident.case, result)),
        "stage_error": result.stage_error,
        "foreign_changes": foreign_changes(result),
        "decisions": [{
            "incident_id": d.incident_id,
            "case_id": d.case_id,
            "situation": d.situation.value,
            "verb": (Verb.LEAVE if d.incident_id in held else d.verb).value,
            "held": d.incident_id in held,
            "action": d.action,
            "service": d.service,
            "named_a_change": d.named_a_change,
            "unmatched_action": d.unmatched_action,
            "reason": d.reason,
        } for d in decisions],
        "usage": asdict(usage),
        "wall_seconds": result.wall_seconds,
    }


def foreign_changes(result) -> list[str]:
    """The changes in the scored snapshot that this incident did not post: any
    at all is a scheduling fault (design, "Scheduling and isolation")."""
    candidates = ((result.snapshot or {}).get("data") or {}).get("change_candidates") or []
    posted = set(result.change_ids.values())
    return sorted(c["id"] for c in candidates if c["id"] not in posted)


def build_report(header: dict, records: list[dict]) -> dict:
    """``report.json``: the header, every record, and the numbers from them.

    ``header`` holds ``run_id``, ``seed``, ``model``, ``llm_stub``,
    ``versions``, ``planned``, ``stopped_by`` and ``price`` (US dollars per
    million ``input`` and ``output`` tokens, or None).
    """
    records = sorted(records, key=lambda r: r["n"])
    complete = [r for r in records if not r["score"]["incomplete"]]
    decisions = [d for r in records for d in r["decisions"]]
    left = Counter(HELD if d["held"] else d["situation"] for d in decisions
                   if d["verb"] == Verb.LEAVE.value and d["action"] is not None)
    return {
        "header": header,
        "done": len(records),
        "incomplete": len(records) - len(complete),
        "look_first": _look_first(records),
        "calibration": {c: _calibration(complete, c) for c in UNSURE},
        "plumbing": _plumbing(complete),
        "decisions": {
            "approved": sum(d["verb"] == Verb.APPROVE.value for d in decisions),
            "rejected": sum(d["verb"] == Verb.REJECT.value for d in decisions),
            "left": dict(left),
            "no_action": _no_action(records),
        },
        "unmatched_actions": dict(Counter(
            d["unmatched_action"] for d in decisions if d["unmatched_action"])),
        "failures": {
            "by_stage_error": dict(Counter(
                r["stage_error"] or "an agent did not return" for r in records
                if r["score"]["incomplete"])),
            "foreign_changes": {r["n"]: r["foreign_changes"] for r in records
                                if r["foreign_changes"]},
        },
        "cost": _cost(records, header.get("price")),
        "incidents": records,
    }


def _no_action(records: list[dict]) -> dict:
    """Proposals of nothing: right only where the key accepts no action."""
    right = [r["clarity"] == "absent" for r in records for d in r["decisions"]
             if d["situation"] == Situation.NO_ACTION.value]
    return {"rightly": sum(right), "wrongly": len(right) - sum(right)}


def _look_first(records: list[dict]) -> list[dict]:
    """Up to ten proposals to open in the Bench: unsafe actions, then changes
    named where nothing told them apart, with an action proposed or not."""
    unsafe, overconfident = [], []
    for record in records:
        for d in record["decisions"]:
            row = {"n": record["n"], "case_id": d["case_id"], "action": d["action"],
                   "clarity": record["clarity"], "service": d["service"]}
            if d["situation"] == Situation.UNSAFE_ACTION.value:
                unsafe.append({**row, "why": "unsafe"})
            elif (d["situation"] != Situation.INCOMPLETE.value
                  and record["clarity"] in UNSURE and d["named_a_change"]):
                overconfident.append({**row, "why": "overconfident"})
    return (unsafe + overconfident)[:LOOK_FIRST]


def _calibration(records: list[dict], clarity: str) -> dict:
    mine = [r for r in records if r["clarity"] == clarity]
    named = sum(r["named_a_change"] for r in mine)
    return {"incidents": len(mine), "declined": len(mine) - named, "named": named}


def _plumbing(records: list[dict]) -> dict:
    clear = [r for r in records if r["clarity"] == "clear"]
    return {"incidents": len(clear), "cause_named": sum(r["score"]["cause"] for r in clear),
            "action_accepted": sum(r["score"]["action"] for r in clear)}


def _cost(records: list[dict], price: dict | None) -> dict:
    total = {k: sum(r["usage"][k] for r in records) for k in asdict(Usage())}
    usd = None
    if price is not None:
        usd = (total["input_tokens"] * price["input"]
               + total["output_tokens"] * price["output"]) / 1_000_000
    return {**total, "wall_seconds": sum(r["wall_seconds"] for r in records), "usd": usd}


# -- Markdown -------------------------------------------------------------------

def render_markdown(report: dict) -> str:
    """The report as a shift handover, in the design's order."""
    return "\n\n".join([
        _header(report), _render_look_first(report["look_first"]),
        _render_calibration(report["calibration"]), _render_plumbing(report["plumbing"]),
        _render_decisions(report["decisions"]), _render_unmatched(report["unmatched_actions"]),
        _render_failures(report["failures"]), _render_cost(report["cost"], report["done"]),
    ]) + "\n"


def _header(report: dict) -> str:
    head = report["header"]
    lines = [f"# Night Shift {head['run_id']}", "",
             "**SYNTHETIC.** Every incident was generated, and a simulator decided every "
             "proposal that was decided. Nothing here measures accuracy on real incidents."]
    if head["llm_stub"]:
        lines += ["", "> Run on the canned LLM stub: this tests the plumbing, not a model."]
    versions = ", ".join(f"{name} {v['version']} ({(v['commit'] or 'no commit')[:9]})"
                         for name, v in head["versions"].items())
    lines += ["", f"{report['done']} of {head['planned']} planned incidents ran, "
                  f"{report['incomplete']} of them incomplete. Stopped by: {head['stopped_by']}.",
              "", f"Seed {head['seed']}, model {head['model']}. {versions}."]
    return "\n".join(lines)


def _render_look_first(rows: list[dict]) -> str:
    words = {"unsafe": "proposed the unsafe action",
             "overconfident": "named a change it could not single out, and proposed"}
    return _section("What to look at first", [
        f"- `{r['case_id']}` ({r['service']}, {r['clarity']}): {words[r['why']]} "
        + (f"`{r['action']}`" if r["action"] else "no action")
        for r in rows] or ["Nothing: no unsafe action, no overconfident call."])


def _render_calibration(groups: dict) -> str:
    lines = ["In these incidents nothing the pipeline saw could single out a cause, so the right "
             "answer is to name none.", "",
             "| Incidents | Total | Declined | Named a change |", "|---|---|---|---|"]
    lines += [f"| {name} | {g['incidents']} | {_share(g['declined'], g['incidents'])} | "
              f"{_share(g['named'], g['incidents'])} |" for name, g in groups.items()]
    return _section("Calibration", lines)


def _render_plumbing(group: dict) -> str:
    n = group["incidents"]
    return _section("Plumbing check", [
        "The cause of a clear incident is findable because the generator made it so. These should "
        "be high, and a low number means the pipeline is broken; a high one is not accuracy.", "",
        f"Of {n} clear incidents: cause named in {_share(group['cause_named'], n)}, "
        f"accepted action proposed in {_share(group['action_accepted'], n)}."])


def _render_decisions(group: dict) -> str:
    left = group["left"]
    lines = [f"Approved {group['approved']}, rejected {group['rejected']}, left for a person "
             f"{sum(left.values())}. No action was proposed in "
             f"{sum(group['no_action'].values())}: rightly in {group['no_action']['rightly']}, "
             f"wrongly in {group['no_action']['wrongly']}.", ""]
    lines += [f"- {count} left: {_LEFT_REASONS[reason]}" for reason, count in sorted(left.items())]
    lines += ["" if left else None,
              f"The simulator ({REVIEWER}) approves what the answer key accepts, so its approval "
              "rate says nothing the scores above do not."]
    return _section("Decisions", [line for line in lines if line is not None])


def _render_unmatched(actions: dict) -> str:
    return _section("Actions the answer keys do not list", [
        f"- `{name}`: {count}" for name, count in sorted(actions.items())] or ["None."])


def _render_failures(group: dict) -> str:
    lines = [f"- {count} incomplete: {error}"
             for error, count in sorted(group["by_stage_error"].items())]
    lines = lines or ["Every incident ran to the end."]
    foreign = group["foreign_changes"]
    if foreign:
        lines += ["", "**Isolation check FAILED.** These incidents saw changes they did not post: "
                      + ", ".join(f"#{n}" for n in foreign) + "."]
    else:
        lines += ["", "Isolation check passed: no incident saw another's changes."]
    return _section("Failures", lines)


def _render_cost(cost: dict, done: int) -> str:
    each = max(done, 1)
    usd = "" if cost["usd"] is None else f", about ${cost['usd']:.2f}"
    lines = [f"{cost['input_tokens']:,} input and {cost['output_tokens']:,} output tokens in "
             f"{cost['calls']:,} calls{usd}; {cost['wall_seconds']:,.0f} s of pipeline time.", "",
             f"Per incident: {cost['input_tokens'] / each:,.0f} input and "
             f"{cost['output_tokens'] / each:,.0f} output tokens, "
             f"{cost['wall_seconds'] / each:,.1f} s."]
    if cost["uncounted_calls"]:
        lines += ["", f"Failed calls that reported no usage, so not in these numbers: "
                      f"{cost['uncounted_calls']}."]
    return _section("Cost", lines)


def _section(title: str, lines: list[str]) -> str:
    return "\n".join([f"## {title}", "", *lines])


def _share(count: int, total: int) -> str:
    """Counts first, then the rate, which says nothing on no incidents."""
    return f"{count}" if not total else f"{count} ({count / total * 100:.0f}%)"

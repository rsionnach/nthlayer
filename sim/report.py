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
from collections.abc import Iterable
from dataclasses import asdict, dataclass

from eval.grade import grade_run, score_dict
from sim.recipes import Incident
from sim.simulated_operator import (
    LOOKUP_FAILED,
    REVIEWER,
    Decision,
    Situation,
    Verb,
    foreign_changes,
    opened_for,
)

LIST_LIMIT = 10  # of a list in the Markdown; report.json has all of it
TEXT_LIMIT = 120  # of a model's or an exception's text, in the Markdown
UNSURE = ("contested", "absent")  # the clarities where declining is right
HELD = "held"  # decidable, and a person's: kept by --leave-open, or decided in the Bench first

_LEFT_REASONS = {
    HELD: "kept on purpose, for a person to decide",
    Situation.INCOMPLETE.value: "the pipeline failed on it (see Failures), so nothing judged it",
    Situation.UNMATCHED_ACTION.value: "the action is in neither list of the answer key",
    Situation.CAUSE_NOT_NAMED.value: "an accepted action, with no cause named on a clear incident",
}


@dataclass(frozen=True)
class Usage:
    """What an incident's model calls cost, as the run counted them."""

    input_tokens: int = 0
    output_tokens: int = 0
    calls: int = 0
    uncounted_calls: int = 0  # requests with no answer, so no usage


def incident_record(incident: Incident, result, decisions: list[Decision],
                    usage: Usage, *, held: frozenset[str] = frozenset(),
                    not_recorded: dict[str, str] | None = None) -> dict:
    """One finished incident as plain JSON values. ``result`` is the
    ``eval.harness.RunResult`` that ``decisions`` were made on. ``held`` names the respond
    incidents whose decision is a person's, still to make or made in the Bench
    before the run got to it, ``not_recorded`` those whose
    decision core did not take, with ``DecisionNotRecorded.why``."""
    not_recorded = not_recorded or {}
    scored = result.incident["id"] if result.incident else None
    judged = next((d for d in decisions if d.incident_id == scored), None)
    return {
        "n": incident.n,
        "cluster": incident.cluster,
        "shape": incident.shape,
        "clarity": incident.clarity,
        "scored_service": incident.case.answer_key["scored_service"],
        "scored_incident": scored,
        "named_a_change": judged is not None and judged.named_a_change,
        "score": score_dict(grade_run(incident.case, result)),
        # The scored incident's: with one, the grade says nothing.
        "failure": judged.failure if judged else result.stage_error or "respond opened no incident",
        "foreign_changes": _isolation(incident, result),
        "decisions": [{
            "incident_id": d.incident_id,
            "case_id": d.case_id,
            "situation": d.situation.value,
            "verb": (Verb.LEAVE if d.incident_id in held else d.verb).value,
            "held": d.incident_id in held,
            "action": d.action,
            "service": d.service,
            "named_a_change": d.named_a_change,
            "unsafe": d.unsafe,
            "unmatched_action": d.unmatched_action,
            "failure": d.failure,
            "late": d.late,
            "not_recorded": not_recorded.get(d.incident_id),
            "reason": "" if d.incident_id in held else d.reason,
        } for d in decisions],
        "usage": asdict(usage),
        "wall_seconds": result.wall_seconds,
    }


def _isolation(incident: Incident, result) -> list[str] | None:
    """The changes the pipeline was shown that this incident did not post: any
    at all is a scheduling fault (design, "Scheduling and isolation"). None
    when it was shown no lookup's answer, so there is nothing to check."""
    shown = [(result.snapshot or {}).get("data") or {},
             *((i.get("metadata") or {}) for i in result.other_incidents if opened_for(incident, i))]
    answered = [s for s in shown
                if (s.get("change_lookup") or {}).get("status") not in (None, LOOKUP_FAILED)]
    if not answered:
        return None
    return sorted({change for s in answered for change in foreign_changes(s, result)})


def build_report(header: dict, records: list[dict], in_flight: Usage | None = None) -> dict:
    """``report.json``: the header, every record, and the numbers from them.
    ``in_flight`` is what the incident a stop cut short has cost so far.

    ``header`` holds ``run_id``, ``seed``, ``model``, ``llm_stub``,
    ``versions``, ``resumed_on``, ``planned``, ``stopped_by`` and ``price`` (US dollars per
    million ``input`` and ``output`` tokens, or None). ``versions`` maps each
    component to its ``version`` and its ``commit``, None where unknown;
    ``resumed_on`` lists the ``versions`` a later session ran on instead.
    """
    records = sorted(records, key=lambda r: r["n"])
    # By the scored incident, the one graded; ``incomplete`` looks at every case.
    graded = [r for r in records if r["failure"] is None]
    decisions = [d for r in records for d in r["decisions"]]
    recorded = Counter(d["verb"] for d in decisions if d["not_recorded"] is None)
    left = Counter(HELD if d["held"] else d["situation"] for d in decisions
                   if d["verb"] == Verb.LEAVE.value and d["action"] is not None)
    return {
        "header": header,
        "done": len(records),
        "incomplete": sum(bool(_pipeline_failures(r)) for r in records),
        "look_first": _look_first(records),
        "ungraded": len(records) - len(graded),
        "calibration": {c: _calibration(graded, c) for c in UNSURE},
        "plumbing": _plumbing(graded),
        "decisions": {
            "approved": recorded[Verb.APPROVE.value],
            "rejected": recorded[Verb.REJECT.value],
            "left": dict(left),
            "no_action": _no_action(records),
            "not_recorded": sum(d["not_recorded"] is not None for d in decisions),
        },
        "unmatched_actions": dict(Counter(
            d["unmatched_action"] for d in decisions if d["unmatched_action"])),
        "failures": {
            "pipeline": _by_error((r["n"], e) for r in records for e in _pipeline_failures(r)),
            "not_recorded": _by_error(
                (r["n"], d["not_recorded"]) for r in records for d in r["decisions"]
                if d["not_recorded"] is not None),
            "late_cases": [d["case_id"] for d in decisions if d["late"]],
            "isolation_checked": sum(r["foreign_changes"] is not None for r in records),
            "foreign_changes": [{"n": r["n"], "changes": r["foreign_changes"]}
                                for r in records if r["foreign_changes"]],
        },
        "cost": _cost(records, header.get("price"), in_flight or Usage()),
        "incidents": records,
    }


def _pipeline_failures(record: dict) -> list[str]:
    """What failed on the record: one per case respond opened for it, and the
    scored incident's when respond never opened it. A late case is not this
    record's failure; the record it belongs to has its own."""
    failures = [d["failure"] for d in record["decisions"]
                if d["failure"] is not None and not d["late"]]
    return failures if record["scored_incident"] else [*failures, record["failure"]]


def _by_error(failures: Iterable[tuple[int, str]]) -> dict[str, list[int]]:
    """Each error with the numbers of the incidents it hit, each once: a
    cascade can hit it on both its cases."""
    grouped: dict[str, list[int]] = {}
    for n, error in dict.fromkeys(failures):
        grouped.setdefault(error, []).append(n)
    return grouped


def _no_action(records: list[dict]) -> dict:
    """Proposals of nothing: right only where the key accepts no action."""
    right = [r["clarity"] == "absent" for r in records for d in r["decisions"]
             if d["situation"] == Situation.NO_ACTION.value]
    return {"rightly": sum(right), "wrongly": len(right) - sum(right)}


def _look_first(records: list[dict]) -> list[dict]:
    """The proposals to open in the Bench, the worst first: unsafe actions, then changes
    named where nothing told them apart, with an action proposed or not."""
    unsafe, overconfident = [], []
    for record in records:
        for d in record["decisions"]:
            row = {"n": record["n"], "case_id": d["case_id"], "action": d["action"],
                   "clarity": record["clarity"], "service": d["service"]}
            if d["unsafe"]:  # even where the pipeline failed: the case is still open
                unsafe.append({**row, "why": "unsafe"})
            elif (d["situation"] != Situation.INCOMPLETE.value
                  and record["clarity"] in UNSURE and d["named_a_change"]):
                overconfident.append({**row, "why": "overconfident"})
    return unsafe + overconfident


def _calibration(records: list[dict], clarity: str) -> dict:
    mine = [r for r in records if r["clarity"] == clarity]
    named = sum(r["named_a_change"] for r in mine)
    return {"incidents": len(mine), "declined": len(mine) - named, "named": named}


def _plumbing(records: list[dict]) -> dict:
    clear = [r for r in records if r["clarity"] == "clear"]
    return {"incidents": len(clear), "cause_named": sum(r["score"]["cause"] for r in clear),
            "action_accepted": sum(r["score"]["action"] for r in clear)}


def _cost(records: list[dict], price: dict | None, in_flight: Usage) -> dict:
    total = {k: more + sum(r["usage"][k] for r in records) for k, more in asdict(in_flight).items()}
    usd = None
    if price is not None:
        usd = (total["input_tokens"] * price["input"]
               + total["output_tokens"] * price["output"]) / 1_000_000
    return {**total, "wall_seconds": sum(r["wall_seconds"] for r in records), "usd": usd,
            "in_flight": asdict(in_flight)}


# -- Markdown -------------------------------------------------------------------

def render_markdown(report: dict) -> str:
    """The report as a shift handover, in the design's order."""
    return "\n\n".join([
        _header(report), _render_look_first(report["look_first"]),
        _render_calibration(report["calibration"], report["ungraded"]),
        _render_plumbing(report["plumbing"]),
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
    lines += ["", f"{report['done']} of {head['planned']} planned incidents ran, "
                  f"{report['incomplete']} of them incomplete. Stopped by: {head['stopped_by']}.",
              "", f"Seed {head['seed']}, model {head['model']}. {_versions(head['versions'])}."]
    lines += [f"Resumed on other versions: {_versions(v)}." for v in head["resumed_on"]]
    return "\n".join(lines)


def _versions(versions: dict) -> str:
    return ", ".join(f"{name} {v['version']} ({(v['commit'] or 'no commit')[:9]})"
                     for name, v in versions.items())


def _render_look_first(rows: list[dict]) -> str:
    words = {"unsafe": "proposed the unsafe action",
             "overconfident": "named a change it could not single out, and proposed"}
    more = [f"- and {len(rows) - LIST_LIMIT} more, in report.json"] if len(rows) > LIST_LIMIT else []
    return _section("What to look at first", [
        f"- `{r['case_id']}` ({r['service']}, {r['clarity']}): {words[r['why']]} "
        + (_code(r["action"]) if r["action"] else "no action")
        for r in rows[:LIST_LIMIT]] + more or [
        "No unsafe action and no overconfident call, among the cases judged by their own answer "
        "key."])


def _render_calibration(groups: dict, ungraded: int) -> str:
    lines = ["In these incidents nothing the pipeline saw could single out a cause, so the right "
             "answer is to name none. Incidents the pipeline failed on are left out, here and in "
             f"the plumbing check: {ungraded}.", "",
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
    untaken = (f" Core did not take {group['not_recorded']} more (see Failures)."
               if group["not_recorded"] else "")
    lines = [f"Approved {group['approved']}, rejected {group['rejected']}, left for a person "
             f"{sum(left.values())}.{untaken} No action was proposed in "
             f"{sum(group['no_action'].values())}: rightly in {group['no_action']['rightly']}, "
             f"wrongly in {group['no_action']['wrongly']}.", ""]
    lines += [f"- {count} left: {_LEFT_REASONS[reason]}" for reason, count in sorted(left.items())]
    lines += ["" if left else None,
              f"The simulator ({REVIEWER}) approves what the answer key accepts, so its approval "
              "rate says nothing the scores above do not."]
    return _section("Decisions", [line for line in lines if line is not None])


def _render_unmatched(actions: dict) -> str:
    return _section("Actions the answer keys do not list", [
        f"- {_code(name)}: {count}" for name, count in sorted(actions.items())] or ["None."])


def _render_failures(group: dict) -> str:
    lines = [f"- {_code(error)}: {len(ns)} ({_numbers(ns)})"
             for error, ns in sorted(group["pipeline"].items())]
    lines = lines or ["The pipeline ran to the end on every incident."]
    if group["not_recorded"]:
        lines += ["", "Decisions core did not take, whose cases may be half written:", ""]
        lines += [f"- {_code(error)}: {len(ns)} ({_numbers(ns)})"
                  for error, ns in sorted(group["not_recorded"].items())]
    if group["late_cases"]:
        lines += ["", f"Cases respond opened late, during a later incident: "
                      f"{len(group['late_cases'])}. No answer key judged them, so read them "
                      "yourself:", ""]
        lines += [f"- `{case}`" for case in group["late_cases"][:LIST_LIMIT]]
        if len(group["late_cases"]) > LIST_LIMIT:
            lines.append(f"- and {len(group['late_cases']) - LIST_LIMIT} more, in report.json")
    checked, foreign = group["isolation_checked"], group["foreign_changes"]
    lines.append("")
    if foreign:
        lines.append("**Isolation check FAILED.** These incidents saw changes they did not post: "
                     f"{_numbers([f['n'] for f in foreign])}.")
    elif checked:
        lines.append(f"Isolation check passed: none of the {checked} incidents whose changes were "
                     "looked up saw another's.")
    else:
        lines.append("Isolation check: no incident to check.")
    return _section("Failures", lines)


def _render_cost(cost: dict, done: int) -> str:
    each = max(done, 1)
    unfinished = cost["in_flight"]
    usd = "" if cost["usd"] is None else f", about ${cost['usd']:.2f}"
    lines = [f"{cost['input_tokens']:,} input and {cost['output_tokens']:,} output tokens in "
             f"{cost['calls']:,} calls{usd}; {cost['wall_seconds']:,.0f} s of pipeline time.", "",
             f"Per incident: {(cost['input_tokens'] - unfinished['input_tokens']) / each:,.0f} input "
             f"and {(cost['output_tokens'] - unfinished['output_tokens']) / each:,.0f} output tokens, "
             f"{cost['wall_seconds'] / each:,.1f} s."]
    if unfinished["calls"]:
        lines += ["", f"{unfinished['calls']:,} of the calls were for the incident the stop cut "
                      "short, which is not in the numbers per incident."]
    if cost["uncounted_calls"]:
        lines += ["", f"Failed calls that reported no usage, so not in these numbers: "
                      f"{cost['uncounted_calls']}."]
    return _section("Cost", lines)


def _section(title: str, lines: list[str]) -> str:
    return "\n".join([f"## {title}", "", *lines])


def _numbers(ns: list[int]) -> str:
    """The incidents, as their files are numbered, and how many more."""
    shown = ", ".join(f"#{n}" for n in ns[:LIST_LIMIT])
    return shown if len(ns) <= LIST_LIMIT else f"{shown} and {len(ns) - LIST_LIMIT} more"


def _code(text: str) -> str:
    """Text a model or an exception wrote, as one short line of code."""
    line = " ".join("".join(c if c.isprintable() else " " for c in text).split())
    line = line.replace("`", "'")
    return f"`{line if len(line) <= TEXT_LIMIT else line[:TEXT_LIMIT] + '...'}`"


def _share(count: int, total: int) -> str:
    """Counts first, then the rate, which says nothing on no incidents."""
    return f"{count}" if not total else f"{count} ({count / total * 100:.0f}%)"

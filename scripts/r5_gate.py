#!/usr/bin/env python3
"""The R5 gate's bookkeeping, one subcommand per transition [opensrm-d7ky.5].

A gate used to hand-write its state with jq about fifteen times, and retype
each reviewer report into a file. Every lesson in the gate-operations memory
about a clobbered state, a wrong target or a missing field came from that.
This tool owns each transition instead. It reads the state, appends the event
and writes it back through ``r5_state.write``, so the lock and append-only
checks still hold. Every count it records comes from the finding parser or
from the trail, never from the caller.

    r5_gate.py --root <eco> <cmd> --repo <member> --target <bead> [...]

    report-path --pass P          the file the next reviewer writes its report to
    pass-start  --pass P          current_pass = P, pass_started; refuses while the
                                  status is not in_progress, or when no
                                  tests_passed follows the last commit_made
    dispatched  --pass P --brief FILE
                                  reviewer_dispatched (iteration, brief_chars); log it
                                  right after the launch returns, never before. Refuses
                                  while the status is not in_progress, and while an input moved and round 0 is not green again
    findings    --pass P [--tokens N] [--mutations RUN SURVIVED]
                                  parse the newest report (prior = the open set the
                                  trail last recorded for P): findings_received; exit 2
                                  when the reviewer is UNAVAILABLE (reviewer_unavailable),
                                  as one is when a pinned input moved while it ran
    unavailable --pass P --reason TEXT
                                  reviewer_unavailable (a stall: logged before a re-send)
    fixes       --pass P --status FP=STATUS ... [--actor FP=human|service ...]
                [--files PATH ...]
                                  fixes_applied
    tests       [--suite S --hits N]
                                  tests_passed
    commit      --checkout DIR    commit_made for DIR's HEAD; refuses while a reviewer is
                                  in flight
    repinned                      after `eco-gate.sh repin`: one input_repinned for each
                                  member the folder's inputs.json moved
    round0-rerun --checkout DIR --results FILE
                                  round0_rerun for DIR's HEAD on the folder's inputs. FILE
                                  is JSON: {started, steps, checks, findings}, as round 0's,
                                  started after the repin and after HEAD's commit.
                                  DIR's HEAD must be the gate's: log its commits first.
                                  Exit 2 when it is red: it is logged, and no reviewer or
                                  verdict may follow until a re-run is green
    pass-done   --pass P [--provenance KEY=N ...]
                                  refuses while P's open set holds a CRITICAL or IMPORTANT,
                                  or when no tests_passed follows the pass's last commit;
                                  pass_completed and the pass summary, current_pass = null
    advisory    --pass P --verdict WORD [--tokens N]
                                  parse the report: advisory_pass_completed, advisory_results
    verdict     --checkout DIR    refuses until every blocking pass is complete and a
                                  tests_passed follows the last commit_made; then
                                  verdict_recorded CLEAN for DIR's HEAD and tree, written
                                  only after the record it completes builds, validates and
                                  checks against that tree
    close       --reason TEXT     bead_closed, status completed, written only after the
                                  record it completes builds and validates

Once a verdict is recorded only ``close`` and ``report-path`` run: r5_record
refuses any round after the verdict, so a fold-in after it is a re-gate.

Reports live in ``<eco>/.claude/r5-reports/<target>/<pass>-<n>.md`` (``-retry``
after an UNAVAILABLE review; a second UNAVAILABLE for one review means the
pass is not clean, and no third report is taken). The reviewer writes its own report there: the
brief names the path ``report-path`` prints. Each parse is saved beside the
report as ``.json`` and ``.open.json``.

Exit codes: 0 done, 2 refused (the reason on stderr: a lock, a state, a
blocking open set, an UNAVAILABLE reviewer, a record that will not build),
1 could not run. Standard library and git only, Python 3.9 compatible.
"""

from __future__ import annotations

import argparse
import datetime
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import r5_findings  # noqa: E402  (sibling scripts)
import r5_record  # noqa: E402
import r5_state  # noqa: E402

UTC = datetime.timezone.utc  # noqa: UP017  (3.9: no datetime.UTC)
REPORTS_DIR = "r5-reports"
FIX_STATUSES = ("fixed", "could_not_fix", "disputed", "fixed_in_passing")
ACTORS = ("human", "service")
PROVENANCE_KEYS = ("mutations_run", "mutations_survived", "silent_skips_found",
                   "zero_collect_modules", "untraceable_fixtures")


class Refused(Exception):
    """A transition the trail or the tools do not allow."""


def now() -> str:
    return datetime.datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)
    if proc.returncode != 0:
        raise Refused(f"git {' '.join(args)} in {cwd}: {proc.stderr.strip()}")
    return proc.stdout.strip()


class Gate:
    def __init__(self, root: Path, repo: str, target: str):
        self.root, self.repo, self.target = root, repo, target
        self.path = r5_state.state_path(root, repo, target)
        try:
            self.state = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise Refused(f"{self.path} does not exist (not started, or archived)") from None
        except ValueError as exc:
            raise Refused(f"{self.path} is not JSON: {exc}") from None
        if self.state.get("target_bead") != target:
            raise Refused(f"{self.path} is the gate of {self.state.get('target_bead')!r}, "
                          f"not {target!r}")

    @property
    def trail(self) -> list:
        return self.state["audit_trail"]

    def events(self, name: str, pass_name: str | None = None) -> list:
        return [e for e in self.trail if e.get("event") == name
                and (pass_name is None or e.get("pass") == pass_name)]

    def save(self, *events: dict, **fields) -> None:
        new = dict(self.state, **fields)
        new["audit_trail"] = self.trail + [dict({"ts": now()}, **e) for e in events]
        r5_state.write(self.root, self.repo, self.target, json.dumps(new))
        self.state = new

    # ------------------------------------------------------------ reports

    def reports(self) -> Path:
        return self.root / ".claude" / REPORTS_DIR / self.target

    def iteration(self, pass_name: str) -> int:
        """The review now in flight or next: one more than the reviews answered."""
        return len(self.events("findings_received", pass_name)) + 1

    def report_path(self, pass_name: str) -> Path:
        n = self.iteration(pass_name)
        retry = "-retry" if self.unavailable(pass_name, n) else ""
        return self.reports() / f"{pass_name}-{n}{retry}.md"

    def unavailable(self, pass_name: str, n: int) -> int:
        """How many reviews of iteration ``n`` of this pass were UNAVAILABLE."""
        return sum(1 for e in self.events("reviewer_unavailable", pass_name)
                   if e.get("iteration", 1) == n)

    def in_flight(self, pass_name: str) -> dict | None:
        """The dispatch of this pass's last review, while nothing answers it."""
        last = [e for e in self.trail if e.get("pass") == pass_name and e.get("event") in
                (r5_record.DISPATCH, r5_record.UNAVAILABLE, *r5_record.RECEIPTS)][-1:]
        return last[0] if last and last[0]["event"] == r5_record.DISPATCH else None

    def _inputs_json(self, read):
        """``read`` applied to the gate folder's inputs.json."""
        folder = self.state.get("gate_folder")
        if not folder:
            raise Refused("this gate has no gate_folder, so it has no pinned inputs")
        try:
            return read(json.loads((Path(folder) / "inputs.json").read_text(encoding="utf-8")))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise Refused(f"cannot read the gate folder's pinned inputs: {exc!r}") from None

    def folder_inputs(self) -> dict:
        """The ``inputs`` of the gate folder's inputs.json."""
        folder, inputs = self.state.get("gate_folder"), self._inputs_json(lambda d: d["inputs"])
        problems = r5_record.pinned_problems(inputs)
        if problems:
            raise Refused(f"{folder}/inputs.json: {'; '.join(problems)}")
        return inputs

    def inputs_moved(self) -> bool:
        """Whether the folder pins other commits than the trail last named."""
        inputs = self.inputs_in_force()
        return bool(self.state.get("gate_folder")) and inputs is not None \
            and self.folder_inputs() != inputs

    def moved_since(self, ts: str) -> bool:
        """Whether eco-gate repinned the folder at or after ``ts``, also when a
        later repin moved it back."""
        since = r5_record._instant(ts)
        return self._inputs_json(lambda d: any(r5_record._instant(h["at"]) >= since
                                               for h in d.get("history", [])))

    def inputs_in_force(self, *events: dict) -> dict | None:
        """The pinned inputs once ``events`` are appended; refuses a trail that
        r5_record would refuse for its repins (opensrm-d7ky.12)."""
        try:
            return r5_record.inputs_in_force({"audit_trail": self.trail + list(events)})[0]
        except r5_record.BuildRefused as exc:
            raise Refused(str(exc)) from None

    def prior_open(self, pass_name: str) -> list:
        seen = self.events("findings_received", pass_name)
        return seen[-1]["open_set"] if seen else []

    def answered_this_round(self) -> set:
        """The findings given a status since the last review. Only the current
        pass logs either event, so the newest review is always its own."""
        out: set = set()
        for e in reversed(self.trail):
            if e.get("event") == "findings_received":
                break
            if e.get("event") == "fixes_applied":
                out.update(e.get("statuses") or {})  # a hand-logged one may have none
        return out


def _pairs(items: list, allowed: tuple, what: str) -> dict:
    out = {}
    for item in items or []:
        key, sep, value = item.partition("=")
        if not sep or not key or value not in allowed:
            raise Refused(f"{what} {item!r}: want FINGERPRINT=" + "|".join(allowed))
        if key in out:
            raise Refused(f"{what}: {key} is given twice")
        out[key] = value
    return out


def _require_pass(g: Gate, pass_name: str, advisory: bool = False) -> None:
    wanted = g.state.get("advisory_passes" if advisory else "passes") or []
    if pass_name not in wanted:
        raise Refused(f"{pass_name!r} is not in this gate's "
                      f"{'advisory_passes' if advisory else 'passes'} {wanted}")


def _parse(g: Gate, pass_name: str, path: Path, prior: list) -> dict:
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise r5_findings.ReportError(f"the report is not UTF-8: {exc}") from None
    except OSError as exc:
        raise Refused(f"no report at {path}: {exc}") from None
    floor = g.state.get("verification_floor") or r5_findings.DEFAULT_FLOOR
    result = r5_findings.parse_report(text, r5_findings.schema_lens(pass_name), floor, prior)
    base = path.with_suffix("")
    Path(f"{base}.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    Path(f"{base}.open.json").write_text(json.dumps(result["open_set"], indent=2) + "\n",
                                         encoding="utf-8")
    return result


def _not_twice_unavailable(g: Gate, pass_name: str, n: int) -> None:
    """Two UNAVAILABLE reviews of one iteration make the pass not clean: a
    third report is not taken in its place (the skill's Step 4.3)."""
    if pass_name in (g.state.get("passes") or []) and g.unavailable(pass_name, n) > 1:
        raise Refused(f"{pass_name} review {n} was UNAVAILABLE twice: the pass is NOT "
                      "clean; surface it, never re-dispatch it")


# ------------------------------------------------------------------ commands


def _refuse_an_untested_commit(g: Gate) -> None:
    untested = _untested_commit(g)
    if untested:
        raise Refused(f"no tests_passed after the last commit {untested[:12]}: run the suite "
                      "on it and log it with tests")


def _untested_commit(g: Gate) -> str | None:
    """The last logged commit, when neither a tests_passed nor the green round 0
    re-run of a repin follows it, or a red run came after that. pass-done asks
    the like of a pass's own commits; an advisory fold-in is in no pass."""
    last = untested = None
    for e in g.trail:
        if e.get("event") == "commit_made":
            last = untested = str(e.get("sha"))
        elif e.get("event") == "tests_failed":
            untested = last
        elif (e.get("event") == "tests_passed" and not e.get("hits")) or (
                e.get("event") == r5_record.RERUN and e.get("verdict") == "ok"):
            untested = None
    return untested


def _refuse_while_paused(g: Gate) -> None:
    """r5-parallel-block.sh keeps one reviewer in flight only while the status
    is in_progress, so no review may start under any other."""
    if g.state.get("status") != "in_progress":
        raise Refused(f"the gate's status is {g.state.get('status')!r}: settle what it waits "
                      "for, then set it back to in_progress")


def cmd_pass_start(g: Gate, a) -> str:
    _require_pass(g, a.pass_name)
    _refuse_while_paused(g)
    _refuse_an_untested_commit(g)
    if g.state.get("current_pass"):
        raise Refused(f"pass {g.state['current_pass']!r} is still in flight")
    if any(s.get("name") == a.pass_name for s in g.state.get("completed_passes", [])):
        raise Refused(f"pass {a.pass_name!r} is already complete")
    g.save({"event": "pass_started", "pass": a.pass_name}, current_pass=a.pass_name)
    return f"pass {a.pass_name} started"


def cmd_dispatched(g: Gate, a) -> str:
    _refuse_while_paused(g)
    advisory = a.pass_name in (g.state.get("advisory_passes") or [])
    if not advisory and g.state.get("current_pass") != a.pass_name:
        raise Refused(f"pass {a.pass_name!r} is not the current pass "
                      f"({g.state.get('current_pass')!r}): pass-start it first")
    try:
        chars = len(Path(a.brief).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        raise Refused(f"cannot read the brief {a.brief}: {exc}") from None
    n = g.iteration(a.pass_name)
    _not_twice_unavailable(g, a.pass_name, n)
    event = {"event": "reviewer_dispatched", "pass": a.pass_name, "brief_chars": chars}
    if n > 1:
        event["iteration"] = n
    # Refuses a review on a repin that round 0 has not passed, logged or not.
    g.inputs_in_force(event)
    if g.inputs_moved():
        raise Refused("the gate folder's inputs moved since the trail last named them: "
                      "log it with repinned, then round0-rerun")
    g.save(event)
    return f"{a.pass_name} review {n} dispatched; report to {g.report_path(a.pass_name)}"


def cmd_report_path(g: Gate, a) -> str:
    path = g.report_path(a.pass_name)
    path.parent.mkdir(parents=True, exist_ok=True)
    return str(path)


def _refuse_a_review_on_unverified_inputs(g: Gate, pass_name: str, tokens: int | None) -> None:
    """The rules a repin adds to taking a report (opensrm-d7ky.12). A review
    ``dispatched`` refused was launched on a repin no green round 0 had
    verified: it is not taken. A reviewer reads the folder, so one an input
    moved under may have read both commits: this logs it UNAVAILABLE, then
    refuses."""
    if not g.state.get("gate_folder"):
        return
    differ, dispatch = g.inputs_moved(), g.in_flight(pass_name)
    moved = differ or (dispatch is not None and g.moved_since(dispatch["ts"]))
    if not moved and not g.events(r5_record.REPIN):
        return
    if dispatch is None:
        raise Refused(f"no {pass_name} review was dispatched for this report: in a gate with a "
                      "repin, dispatch it again once round0-rerun is green")
    if not moved:
        return
    n = g.iteration(pass_name)
    g.save({"event": "reviewer_unavailable", "pass": pass_name, "iteration": n,
            "reason": "a pinned input moved while the reviewer ran", "tokens_total": tokens})
    _not_twice_unavailable(g, pass_name, n)
    # Moved and moved back leaves nothing to log: round 0's inputs are in force.
    first = "log it with repinned, then round0-rerun, then " if differ else ""
    raise Refused(f"{pass_name} is UNAVAILABLE: a pinned input moved while the reviewer ran; "
                  f"{first}re-dispatch, its report to {g.report_path(pass_name)}")


def cmd_findings(g: Gate, a) -> str:
    if g.state.get("current_pass") != a.pass_name:
        raise Refused(f"pass {a.pass_name!r} is not the current pass")
    n, path = g.iteration(a.pass_name), g.report_path(a.pass_name)
    _not_twice_unavailable(g, a.pass_name, n)
    _refuse_a_review_on_unverified_inputs(g, a.pass_name, a.tokens)
    try:
        result = _parse(g, a.pass_name, path, g.prior_open(a.pass_name))
    except r5_findings.ReportError as exc:
        g.save({"event": "reviewer_unavailable", "pass": a.pass_name, "iteration": n,
                "reason": str(exc), "tokens_total": a.tokens})
        if g.unavailable(a.pass_name, n) > 1:
            raise Refused(f"{a.pass_name} review {n} is UNAVAILABLE again: {exc}; the pass "
                          "is NOT clean: stop and surface it") from None
        raise Refused(f"{a.pass_name} review {n} is UNAVAILABLE: {exc}; re-dispatch it "
                      f"once, its report to {g.report_path(a.pass_name)}") from None
    keys = ("counts", "findings", "open_set", "unproven", "closures", "closure_rejected",
            "unaccounted", "downgrades_refused", "prose_unfiled")
    event = dict({"event": "findings_received", "pass": a.pass_name, "iteration": n,
                  "tokens_total": a.tokens}, **{k: result[k] for k in keys})
    if a.mutations:
        event.update(mutations_run=a.mutations[0], mutations_survived=a.mutations[1])
    g.save(event)
    c = result["counts"]
    blocking = c["critical"] + c["important"]
    return (f"{a.pass_name} review {n}: {c['critical']} critical, {c['important']} important, "
            f"{c['minor']} minor" + ("; clean" if not blocking else "; fix and re-review")
            + (f"; UNPROVEN {result['unproven']}" if result["unproven"] else ""))


def cmd_unavailable(g: Gate, a) -> str:
    n = g.iteration(a.pass_name)
    g.save({"event": "reviewer_unavailable", "pass": a.pass_name, "iteration": n,
            "reason": a.reason})
    return f"{a.pass_name} review {n} logged UNAVAILABLE ({a.reason})"


def cmd_fixes(g: Gate, a) -> str:
    if g.state.get("current_pass") != a.pass_name:
        raise Refused(f"pass {a.pass_name!r} is not the current pass")
    statuses = _pairs(a.status, FIX_STATUSES, "--status")
    actors = _pairs(a.actor, ACTORS, "--actor")
    known = {f["fingerprint"] for f in g.prior_open(a.pass_name)}
    unknown = sorted(set(statuses) - known)
    if unknown:
        raise Refused(f"not in {a.pass_name}'s open set: {', '.join(unknown)}")
    missing = sorted(fp for fp, s in statuses.items() if s == "disputed" and fp not in actors)
    if missing:
        raise Refused(f"a disputed finding needs --actor: {', '.join(missing)}")
    # A later ruling in the same round names its finding alone, so what this
    # round already recorded counts.
    answered = g.answered_this_round() | set(statuses)
    left = [f["fingerprint"] for f in g.prior_open(a.pass_name)
            if f["severity"] in r5_findings.BLOCKING and f["fingerprint"] not in answered]
    if left:
        raise Refused(f"an open blocking finding has no --status: {', '.join(left)}; add each "
                      "as FINGERPRINT=" + "|".join(FIX_STATUSES))
    event = {"event": "fixes_applied", "pass": a.pass_name, "files_changed": a.files or [],
             "statuses": statuses}
    if actors:
        event["dispute_actors"] = actors
    g.save(event)
    return f"{len(statuses)} statuses recorded for {a.pass_name}"


def cmd_tests(g: Gate, a) -> str:
    event = {"event": "tests_passed"}
    if a.suite:
        event.update(suite=a.suite, hits=a.hits if a.hits is not None else 0)
    g.save(event)
    return "tests_passed" + (f" ({a.suite})" if a.suite else "")


def cmd_commit(g: Gate, a) -> str:
    # Logged now, it would be no part of any round and move no head.
    out = [p for p in (g.state.get("passes") or []) + (g.state.get("advisory_passes") or [])
           if g.in_flight(p)]
    if out:
        raise Refused(f"a reviewer is in flight ({', '.join(out)}): log the commit once its "
                      "review is answered")
    checkout = Path(a.checkout)
    if git(checkout, "status", "--porcelain"):
        raise Refused(f"{checkout} has uncommitted changes")
    sha = git(checkout, "rev-parse", "HEAD")
    if any(e.get("sha") == sha for e in g.events("commit_made")):
        raise Refused(f"{sha[:12]} is already logged: commit the fix first")
    g.save({"event": "commit_made", "sha": sha, "repo": g.repo})
    return f"commit_made {sha[:12]}"


def cmd_repinned(g: Gate, a) -> str:
    folder, inputs = g.folder_inputs(), g.inputs_in_force()
    if inputs is None:
        raise Refused("round 0 names no pinned_inputs: nothing to compare the folder with")
    if set(folder) != set(inputs):
        raise Refused("the folder pins other members than round 0 did: "
                      f"{', '.join(sorted(set(folder) ^ set(inputs)))}")
    events = [{"event": "input_repinned", "member": m, "from": inputs[m], "to": folder[m]}
              for m in sorted(inputs) if folder[m] != inputs[m]]
    if not events:
        raise Refused("inputs.json names the inputs already in force: nothing was repinned")
    g.inputs_in_force(*events)
    g.save(*events)
    return "\n".join(f"{e['member']} repinned {e['from'][:12]} -> {e['to'][:12]}"
                     for e in events) + "\nrun round 0 again, then round0-rerun"


def cmd_round0_rerun(g: Gate, a) -> str:
    checkout = Path(a.checkout)
    try:
        results = json.loads(Path(a.results).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Refused(f"cannot read the results {a.results}: {exc}") from None
    want = {"started", "steps", "checks", "findings"}
    if not isinstance(results, dict) or set(results) != want:
        raise Refused(f"{a.results}: want exactly {', '.join(sorted(want))}")
    if git(checkout, "status", "--porcelain"):
        raise Refused(f"{checkout} has uncommitted changes: round 0 is run on a commit")
    event = dict({"event": "round0_rerun", "head": git(checkout, "rev-parse", "HEAD"),
                  "pinned_inputs": g.folder_inputs()}, **results)
    event["verdict"] = r5_record.round0_verdict(event)
    g.inputs_in_force(event)
    # The commit's own time, not its commit_made's: it may be logged after the run.
    made = git(checkout, "show", "-s", "--format=%cI", "HEAD")
    if r5_record._instant(event["started"]) < r5_record._instant(made):
        raise Refused(f"these results started at {event['started']}, before HEAD was committed "
                      f"({made}): run round 0 on it")
    try:  # the trail with it must derive: its head is the gate's, every commit logged
        r5_record.derive_rounds(dict(g.state, audit_trail=g.trail + [event]))
    except r5_record.BuildRefused as exc:
        raise Refused(str(exc)) from None
    g.save(event)
    if event["verdict"] != "ok":
        raise Refused("round 0 is red on the repinned inputs (logged): fix it and run it "
                      "again, or stop the gate")
    return f"round 0 green at {event['head'][:12]} on the repinned inputs"


def cmd_pass_done(g: Gate, a) -> str:
    if g.state.get("current_pass") != a.pass_name:
        raise Refused(f"pass {a.pass_name!r} is not the current pass")
    reviews = g.events("findings_received", a.pass_name)
    if not reviews:
        raise Refused(f"pass {a.pass_name!r} has no answered review")
    blocking = [f["fingerprint"] for f in reviews[-1]["open_set"]
                if f["severity"] in r5_findings.BLOCKING]
    if blocking:
        raise Refused(f"{a.pass_name}'s open set still blocks: {', '.join(blocking)}")
    started = max((i for i, e in enumerate(g.trail)
                   if e.get("event") == "pass_started" and e.get("pass") == a.pass_name),
                  default=None)
    if started is None:
        raise Refused(f"no pass_started for {a.pass_name!r} in the trail")
    since = g.trail[started:]
    shas = [e["sha"] for e in since if e.get("event") == "commit_made"]
    if shas:
        last = max(i for i, e in enumerate(since) if e.get("event") == "commit_made")
        if not any(e.get("event") == "tests_passed" for e in since[last:]):
            raise Refused(f"no tests_passed after {a.pass_name}'s last commit {shas[-1][:12]}")
    first = reviews[0]["counts"]
    summary = {"name": a.pass_name,
               "findings_count_initial": first["critical"] + first["important"] + first["minor"],
               "findings_count_final": 0, "fix_iterations": len(reviews) - 1,
               "tests": {"pytest": "pass", "ruff": "pass", "mypy": "skipped"},
               "commit_shas": shas, "completed_at": now()}
    if a.provenance:
        counters = {}
        for item in a.provenance:
            key, sep, value = item.partition("=")
            if not sep or key not in PROVENANCE_KEYS or not value.isdigit():
                raise Refused(f"--provenance {item!r}: want one of {PROVENANCE_KEYS}=N")
            if key in counters:
                raise Refused(f"--provenance: {key} is given twice")
            counters[key] = int(value)
        summary["provenance"] = dict(counters, checks_runnable=True)
    elif a.pass_name == "provenance":
        raise Refused("the provenance pass needs its --provenance counters")
    g.save({"event": "pass_completed", "pass": a.pass_name,
            "fix_iterations": summary["fix_iterations"]},
           completed_passes=g.state.get("completed_passes", []) + [summary], current_pass=None)
    return f"pass {a.pass_name} complete after {summary['fix_iterations']} re-review(s)"


def cmd_advisory(g: Gate, a) -> str:
    _require_pass(g, a.pass_name, advisory=True)
    if any(r.get("pass") == a.pass_name for r in g.state.get("advisory_results", [])):
        raise Refused(f"advisory pass {a.pass_name!r} is already recorded")
    _refuse_a_review_on_unverified_inputs(g, a.pass_name, a.tokens)
    path = g.report_path(a.pass_name)
    try:
        result = _parse(g, a.pass_name, path, [])
    except r5_findings.ReportError as exc:
        g.save({"event": "reviewer_unavailable", "pass": a.pass_name, "reason": str(exc),
                "tokens_total": a.tokens})
        raise Refused(f"advisory {a.pass_name} is UNAVAILABLE: {exc}") from None
    g.save({"event": "advisory_pass_completed", "pass": a.pass_name,
            "counts": result["counts"], "findings": result["findings"],
            "verdict": a.verdict, "tokens_total": a.tokens},
           advisory_results=g.state.get("advisory_results", [])
           + [{"pass": a.pass_name, "verdict": a.verdict, "counts": result["counts"]}])
    c = result["counts"]
    escalate = a.verdict in ("NEEDS WORK", "FAIL") or c["critical"]
    return (f"advisory {a.pass_name}: {a.verdict}, {c['critical']} critical, "
            f"{c['important']} important, {c['minor']} minor"
            + ("; ESCALATE: settle it before pass 1, never close with it open" if escalate else ""))


def cmd_verdict(g: Gate, a) -> str:
    checkout = Path(a.checkout)
    if g.state.get("current_pass"):
        raise Refused(f"pass {g.state['current_pass']!r} is still in flight")
    done = {s.get("name") for s in g.state.get("completed_passes", [])}
    missing = [p for p in g.state.get("passes") or [] if p not in done]
    if missing:
        raise Refused(f"blocking pass(es) not complete: {', '.join(missing)}")
    _refuse_an_untested_commit(g)
    if git(checkout, "status", "--porcelain"):
        raise Refused(f"{checkout} has uncommitted changes: the verdict is HEAD's tree")
    head = git(checkout, "rev-parse", "HEAD")
    tree = git(checkout, "rev-parse", "HEAD^{tree}")
    event = {"event": "verdict_recorded", "state": "CLEAN", "tree_sha": tree, "head_sha": head}
    if g.state.get("gate_folder"):
        event["pinned_inputs"] = g.folder_inputs()
    trial = dict(g.state, audit_trail=g.trail + [dict({"ts": now()}, **event)])
    try:
        record = r5_record.build(trial)
    except r5_record.BuildRefused as exc:
        raise Refused(f"the record would not build: {exc}") from None
    report = r5_record.validate(record)
    if not report["valid"]:
        raise Refused("the record would not validate: " + "; ".join(report["errors"]))
    verdict = r5_record.check(record, tree)
    if not verdict["ok"]:
        raise Refused(f"the verdict check would refuse: {verdict['reason']} {verdict['detail']}")
    g.save(event)
    return f"verdict CLEAN at {head[:12]} (tree {tree[:12]})"


def cmd_close(g: Gate, a) -> str:
    if not g.events("verdict_recorded"):
        raise Refused("no verdict recorded")
    if g.events("bead_closed"):
        raise Refused("the bead is already closed")
    event = {"event": "bead_closed", "reason": a.reason}
    trial = dict(g.state, status="completed", audit_trail=g.trail + [dict({"ts": now()}, **event)])
    try:
        report = r5_record.validate(r5_record.build(trial))
    except r5_record.BuildRefused as exc:
        raise Refused(f"the record would not build: {exc}") from None
    if not report["valid"]:
        raise Refused("the record would not validate: " + "; ".join(report["errors"]))
    g.save({"event": "bead_closed", "reason": a.reason}, status="completed")
    return "bead_closed; status completed (archive next)"


COMMANDS = {
    "report-path": cmd_report_path, "pass-start": cmd_pass_start, "dispatched": cmd_dispatched,
    "findings": cmd_findings, "unavailable": cmd_unavailable, "fixes": cmd_fixes,
    "tests": cmd_tests, "commit": cmd_commit, "repinned": cmd_repinned,
    "round0-rerun": cmd_round0_rerun, "pass-done": cmd_pass_done,
    "advisory": cmd_advisory, "verdict": cmd_verdict, "close": cmd_close,
}


# The only commands a recorded verdict lets run: r5_record refuses any round after it.
AFTER_VERDICT_OK = ("report-path", "close")


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="r5_gate.py", description=__doc__.split("\n")[0])
    p.add_argument("--root", type=Path, required=True)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in COMMANDS:
        s = sub.add_parser(name)
        s.add_argument("--repo", required=True)
        s.add_argument("--target", required=True)
        if name not in ("tests", "commit", "repinned", "round0-rerun", "verdict", "close"):
            s.add_argument("--pass", dest="pass_name", required=True)
        if name in ("findings", "advisory"):
            s.add_argument("--tokens", type=int)
        if name == "findings":
            s.add_argument("--mutations", type=int, nargs=2, metavar=("RUN", "SURVIVED"))
        if name == "dispatched":
            s.add_argument("--brief", required=True)
        if name == "unavailable":
            s.add_argument("--reason", required=True)
        if name == "fixes":
            # extend: a repeated flag adds its values, where argparse's default
            # keeps the last repeat only (opensrm-1du41).
            s.add_argument("--status", nargs="+", action="extend", required=True)
            s.add_argument("--actor", nargs="+", action="extend")
            s.add_argument("--files", nargs="+", action="extend")
        if name == "tests":
            s.add_argument("--suite")
            s.add_argument("--hits", type=int)
        if name in ("commit", "round0-rerun", "verdict"):
            s.add_argument("--checkout", required=True)
        if name == "round0-rerun":
            s.add_argument("--results", required=True)
        if name == "pass-done":
            s.add_argument("--provenance", nargs="+", action="extend")
        if name == "advisory":
            s.add_argument("--verdict", required=True)
        if name == "close":
            s.add_argument("--reason", required=True)
    return p


def main(argv: list) -> int:
    a = parser().parse_args(argv)
    try:
        g = Gate(a.root, a.repo, a.target)
        if a.cmd not in AFTER_VERDICT_OK and g.events("verdict_recorded"):
            raise Refused(f"{a.cmd}: the verdict is recorded, and nothing but close may "
                          "follow it; a change after it needs the bead gated again")
        print(COMMANDS[a.cmd](g, a))
        return 0
    except (Refused, r5_state.Refused) as exc:
        print(f"r5_gate: refused: {exc}", file=sys.stderr)
        return 2
    except (r5_state.Unusable, OSError) as exc:
        print(f"r5_gate: could not run: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

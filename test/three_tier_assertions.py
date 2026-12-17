"""Three-tier integration test assertion helpers.

Used by ``test/integration-three-tier.sh``, ``test/e2e-test.sh`` and
``test/integration-thresholds.sh`` (the ``*-threshold-*`` and
``assert-no-verdict`` subcommands, opensrm-x0r9). Each subcommand performs one
poll, fetch, or assertion against a running nthlayer-core HTTP API. Output
is shell-parseable (``KEY=value`` lines on stdout) so the bash harness can
``eval`` it; errors exit non-zero with a message on stderr.

The bench-via-API path uses ``nthlayer_bench.sre.case_bench.fetch_case_bench``
directly. This proves bench's logic layer reads cases through the API; it
does NOT exercise the Textual widget rendering (covered by bench unit
tests).
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import inspect
import json
import math
import sys
from typing import Any, NoReturn

from nthlayer_common.api_client import APIResult, CoreAPIClient

# --- helpers ----------------------------------------------------------------

def _now_utc() -> dt.datetime:
    return dt.datetime.now(tz=dt.UTC)


def _parse_iso(ts: str) -> dt.datetime:
    """Parse an ISO 8601 timestamp; tolerate trailing 'Z'."""
    return dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))


async def _poll(
    client: CoreAPIClient,
    *,
    description: str,
    fetch,
    predicate,
    timeout_seconds: float,
    interval_seconds: float,
):
    """Poll ``fetch`` until ``predicate(result)`` is truthy or timeout.

    Returns the predicate's truthy result, or raises TimeoutError. ``fetch``
    is an async callable taking the client; ``predicate`` takes the
    APIResult-derived value and returns either falsy or the value to return.
    """
    deadline = _now_utc() + dt.timedelta(seconds=timeout_seconds)
    last_status: Any = None
    attempts = 0
    while _now_utc() < deadline:
        attempts += 1
        result = await fetch(client)
        last_status = getattr(result, "status_code", None)
        if getattr(result, "ok", False):
            hit = predicate(result)
            if hit:
                return hit
        await asyncio.sleep(interval_seconds)
    raise TimeoutError(
        f"{description}: timed out after {timeout_seconds:.0f}s "
        f"({attempts} attempts; last status={last_status})"
    )


def _print_kv(**pairs: Any) -> None:
    """Print KEY=value lines suitable for ``eval`` or ``source`` in bash."""
    for key, value in pairs.items():
        print(f"{key}={value}")


def _fail(message: str) -> NoReturn:
    print(message, file=sys.stderr)
    sys.exit(1)


# --- content matching (opensrm-yze8) -----------------------------------------
#
# A ``wait-*`` command that only checks a row exists catches a wiring break,
# not a wrong value on a wire that works (opensrm-pa2w: every judgment breach
# was ``critical`` and the three-tier test passed). These options make a
# command wait for a row with the right content, and on timeout say what the
# rows it did see carried instead.

_MISSING = object()


# --- measure verdicts in either shape (opensrm-ff9w) --------------------------
#
# opensrm-bdpr moves measure's quality_breach and autonomy_change verdicts to
# verdicts.Verdict.to_dict (decision: docs/superpowers/decisions/
# verdict-wire-shape.md). The structured values leave the top-level ``data``
# for ``metadata.custom``, the human-readable line moves to
# ``subject.summary``, and the evaluated assessment becomes an ``evidence``
# relation instead of a ``parent_ids`` entry. The harness runs workers at
# main, so it reads both shapes until workers 5.0.0 is its floor; then the
# legacy branch goes.
#
# The shape decides where to read, never the key: a to_dict verdict is read
# only in its new places, a legacy one only in ``data``, so a half-migrated
# verdict cannot pass by mixing the two.

PAYLOAD = "payload"


def _is_to_dict_shape(verdict: Any) -> bool:
    metadata = verdict.get("metadata") if isinstance(verdict, dict) else None
    return isinstance(metadata, dict) and isinstance(metadata.get("custom"), dict)


def verdict_payload(verdict: Any) -> dict | None:
    """A measure verdict's structured values: ``metadata.custom`` in the
    to_dict shape, else the legacy top-level ``data``; None when that place
    holds no object."""
    if _is_to_dict_shape(verdict):
        return verdict["metadata"]["custom"]
    data = verdict.get("data") if isinstance(verdict, dict) else None
    return data if isinstance(data, dict) else None


def verdict_summary(verdict: Any) -> Any:
    """A measure verdict's human-readable line: ``subject.summary`` in the
    to_dict shape, else the legacy ``data.summary``; None when absent."""
    if _is_to_dict_shape(verdict):
        subject = verdict.get("subject")
        return subject.get("summary") if isinstance(subject, dict) else None
    return (verdict_payload(verdict) or {}).get("summary")


def verdict_evidence(verdict: Any) -> list:
    """The assessment ids a measure verdict was judged on: its ``evidence``
    relations to an assessment in the to_dict shape, else the legacy
    ``parent_ids``."""
    if _is_to_dict_shape(verdict):
        relations = verdict.get("relations")
        if not isinstance(relations, list):
            return []
        return [r.get("id") for r in relations if isinstance(r, dict)
                and r.get("kind") == "evidence" and r.get("target_kind") == "assessment"]
    parents = verdict.get("parent_ids") if isinstance(verdict, dict) else None
    return list(parents) if isinstance(parents, list) else []


def _lookup(row: Any, path: str) -> Any:
    """The value at a dotted *path* into nested dicts, or _MISSING. A path
    starting ``payload.`` reads a measure verdict's structured values in
    whichever shape it has (verdict_payload); no row has a top-level
    ``payload`` key of its own."""
    value: Any = row
    keys = path.split(".")
    if keys[0] == PAYLOAD:
        value, keys = verdict_payload(row), keys[1:]
        if value is None:
            return _MISSING
    for key in keys:
        if not isinstance(value, dict) or key not in value:
            return _MISSING
        value = value[key]
    return value


def _split(spec: str) -> tuple[str, Any]:
    """``path=value`` -> (path, value). The value is a number when it reads
    as a finite one (``98.5``, ``1``), and otherwise the string it is: ``true``,
    ``null`` and ``NaN`` stay strings, so an id or a label is never turned
    into something else. A string field made only of digits cannot be matched;
    no caller needs one."""
    path, sep, raw = spec.partition("=")
    if not sep or not path:
        _fail(f"expected PATH=VALUE, got {spec!r}")
    try:
        value = json.loads(raw)
    except ValueError:
        return path, raw
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return path, value
    return path, raw


def _same(actual: Any, expected: Any) -> bool:
    if isinstance(expected, (int, float)) and not isinstance(expected, bool):
        return _close(actual, expected)
    return type(actual) is type(expected) and actual == expected


def _show(value: Any) -> str:
    return "<absent>" if value is _MISSING else repr(value)


def _content_mismatch(row: dict, args: argparse.Namespace) -> str | None:
    """Why *row* does not satisfy the command's content options, or None
    when it does (or none were given)."""
    after = getattr(args, "created_after", None)
    if after is not None:
        why = _created_before(row, after)
        if why is not None:
            return why
    for spec in getattr(args, "where", None) or []:
        path, expected = _split(spec)
        actual = _lookup(row, path)
        if actual is _MISSING or not _same(actual, expected):
            return f"{path} is {_show(actual)}, expected {expected!r}"
    for spec in getattr(args, "contains", None) or []:
        path, expected = _split(spec)
        actual = _lookup(row, path)
        if not isinstance(actual, list) or not any(_same(item, expected) for item in actual):
            return f"{path} is {_show(actual)}, expected a list holding {expected!r}"
    for spec in getattr(args, "at_least", None) or []:
        path, expected = _split(spec)
        actual = _lookup(row, path)
        if (not isinstance(expected, (int, float)) or isinstance(expected, bool)
                or not isinstance(actual, (int, float)) or isinstance(actual, bool)
                or actual < expected):
            return f"{path} is {_show(actual)}, expected a number >= {expected!r}"
    if getattr(args, "severity_by_budget", False):
        return _budget_severity_mismatch(verdict_payload(row))
    return None


# Lowest SLI, in percent, a judgment breach of this harness can plausibly
# report. A value under it is a ratio (0.92) in a field that is a percentage.
_PERCENT_FLOOR = 50.0


def budget_severity(target: float, current_value: float) -> str:
    """The severity a budget-consumption judgment breach must carry, from
    nthlayer-workers' documented thresholds (docs/architecture.md, "measure":
    under 200% of the error budget consumed is low, 200% to under 500% high,
    500% and over critical; exactly 500% is critical by Rob's ruling of
    2026-11-27, opensrm-yze8). Both inputs are percentages (target 98.5, not
    0.985)."""
    budget = 100.0 - target
    if budget <= 0:
        return "critical"
    consumed = (target - current_value) / budget * 100.0
    if consumed < 200.0:
        return "low"
    if consumed < 500.0:
        return "high"
    return "critical"


def _budget_severity_mismatch(data: Any) -> str | None:
    """Why a quality_breach's payload (verdict_payload) is not a
    self-consistent budget breach.

    A consistency check, not a fixed expectation: the first breach may fire
    anywhere between "just under target" and the scenario's settled SLI, so
    the severity is checked against the target and value the SAME verdict
    reports."""
    if not isinstance(data, dict):
        return f"payload is {data!r}, expected an object"
    target, current = data.get("target"), data.get("current_value")
    for name, value in (("target", target), ("current_value", current)):
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            return f"payload.{name} is {value!r}, expected a number"
    if not _PERCENT_FLOOR < target <= 100.0:
        return f"payload.target is {target!r}, expected a percentage (e.g. 98.5, not 0.985)"
    if not _PERCENT_FLOOR < current < target:
        return (f"payload.current_value is {current!r}, expected a percentage below the "
                f"target {target!r} and above {_PERCENT_FLOOR}")
    expected = budget_severity(target, current)
    if data.get("severity") != expected:
        return (f"payload.severity is {data.get('severity')!r}, expected {expected!r} for "
                f"target {target!r} and current_value {current!r}")
    return None


def _aware_timestamp(value: str) -> dt.datetime:
    """argparse type for --created-after: an ISO 8601 time with a zone."""
    try:
        parsed = _parse_iso(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not an ISO 8601 time: {value!r}") from None
    if parsed.tzinfo is None:
        raise argparse.ArgumentTypeError(f"no time zone in {value!r}; give one, e.g. +00:00")
    return parsed


def _created_before(row: dict, after: dt.datetime) -> str | None:
    """Why *row* was not created at or after *after*, or None when it was.
    A row whose created_at is missing, unreadable or zoneless is refused:
    it cannot be shown to belong to this run."""
    raw = row.get("created_at")
    try:
        created = _parse_iso(raw) if isinstance(raw, str) else None
    except ValueError:
        created = None
    if created is None or created.tzinfo is None:
        return f"created_at is {raw!r}, expected a time with a zone"
    if created < after:
        return f"created_at {raw} is before {after.isoformat()}"
    return None


def _add_content_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--created-after", type=_aware_timestamp, default=None,
                        metavar="ISO8601",
                        help="the row must have been created at or after this time "
                             "(with a zone): binds a wait to one run [opensrm-gtdg]")
    parser.add_argument("--where", action="append", metavar="PATH=VALUE",
                        help="the row must carry VALUE at dotted PATH (repeatable). "
                             "VALUE is a number when it reads as one, else a string")
    parser.add_argument("--contains", action="append", metavar="PATH=VALUE",
                        help="the list at PATH must hold VALUE (repeatable)")
    parser.add_argument("--at-least", action="append", metavar="PATH=NUMBER",
                        help="the number at PATH must be >= NUMBER (repeatable)")


async def _poll_rows(client: CoreAPIClient, *, description: str, fetch,
                     args: argparse.Namespace) -> dict:
    """Poll until a fetched row satisfies the command's content options, and
    return it. Rows are tried in the order core returns them, so with no
    options this is the first row, as before. A timeout names what the rows
    seen last carried instead."""
    seen: list[str] = []

    def predicate(result: APIResult):
        seen.clear()
        for row in result.data or []:
            why = _content_mismatch(row, args)
            if why is None:
                return row
            seen.append(f"{row.get('id', '?')}: {why}")
        return None

    try:
        return await _poll(
            client, description=description, fetch=fetch, predicate=predicate,
            timeout_seconds=args.timeout, interval_seconds=args.interval,
        )
    except TimeoutError as exc:
        if seen:
            raise TimeoutError(f"{exc}; rows seen did not match: " + "; ".join(seen[:5])) from None
        raise


# --- commands ---------------------------------------------------------------

async def cmd_wait_heartbeat(args: argparse.Namespace) -> None:
    """Poll /heartbeats until an entry exists for the named component (with
    the health --expect-health names, when given)."""
    async with CoreAPIClient(base_url=args.core_url) as client:
        unhealthy: list[str] = []

        async def fetch(c):
            return await c.get_heartbeats()

        def predicate(result: APIResult):
            rows = result.data or []
            for row in rows:
                if args.component is not None and row.get("component") != args.component:
                    continue
                if args.expect_health is not None and row.get("health") != args.expect_health:
                    unhealthy.append(f"{row.get('component')}: health {row.get('health')!r}")
                    continue
                return row
            return None

        try:
            row = await _poll(
                client,
                description=f"heartbeat for component={args.component or '*'}",
                fetch=fetch,
                predicate=predicate,
                timeout_seconds=args.timeout,
                interval_seconds=args.interval,
            )
        except TimeoutError as exc:
            if unhealthy:
                raise TimeoutError(
                    f"{exc}; expected health {args.expect_health!r}, last saw {unhealthy[-1]}"
                ) from None
            raise
    _print_kv(
        HEARTBEAT_COMPONENT=row.get("component", ""),
        HEARTBEAT_HEALTH=row.get("health", ""),
    )


async def cmd_wait_verdict_type(args: argparse.Namespace) -> None:
    """Poll /verdicts?type=X until at least one verdict matches."""
    async with CoreAPIClient(base_url=args.core_url) as client:
        async def fetch(c):
            return await c.get_verdicts(verdict_type=args.verdict_type, service=args.service, limit=50)

        verdict = await _poll_rows(
            client,
            description=f"verdict type={args.verdict_type} service={args.service or '*'}",
            fetch=fetch,
            args=args,
        )
    _print_kv(
        VERDICT_ID=verdict.get("id", ""),
        VERDICT_CREATED_AT=verdict.get("created_at", ""),
        VERDICT_SERVICE=verdict.get("service", "") or "",
        VERDICT_SEVERITY=(verdict_payload(verdict) or {}).get("severity", "") or "",
    )


async def cmd_wait_assessment_kind(args: argparse.Namespace) -> None:
    async with CoreAPIClient(base_url=args.core_url) as client:
        async def fetch(c):
            return await c.get_assessments(kind=args.kind, service=args.service, limit=50)

        assessment = await _poll_rows(
            client,
            description=f"assessment kind={args.kind} service={args.service or '*'}",
            fetch=fetch,
            args=args,
        )
    _print_kv(
        ASSESSMENT_ID=assessment.get("id", ""),
        ASSESSMENT_CREATED_AT=assessment.get("created_at", ""),
        ASSESSMENT_SERVICE=assessment.get("service", "") or "",
    )


async def cmd_wait_case(args: argparse.Namespace) -> None:
    async with CoreAPIClient(base_url=args.core_url) as client:
        async def fetch(c):
            # Core serves cases oldest first within a priority, so a page of
            # 50 could end before this run's case once earlier runs' cases
            # pile up; ask for core's cap (server.py LIMIT_CAP) [opensrm-gtdg].
            return await c.get_cases(service=args.service, limit=1000)

        case = await _poll_rows(
            client,
            description=f"case service={args.service or '*'}",
            fetch=fetch,
            args=args,
        )
    _print_kv(
        CASE_ID=case.get("id", ""),
        CASE_PRIORITY=case.get("priority", ""),
        CASE_CREATED_AT=case.get("created_at", ""),
        CASE_UNDERLYING_VERDICT=case.get("underlying_verdict", ""),
    )


def _close(a: Any, b: float) -> bool:
    """A JSON number equal to *b* (to 1e-9); bools are not numbers here."""
    return isinstance(a, (int, float)) and not isinstance(a, bool) and abs(a - b) <= 1e-9


def _threshold_row(assessment: dict, args: argparse.Namespace) -> dict | None:
    """The outcome row for args.bound in a judgment_threshold_evaluation of
    args.threshold_type, when its status (and measured value, if given)
    match; else None. Shape: workers' measure/thresholds/phase.py, data =
    {"threshold_key", "outcome": ThresholdOutcome.to_dict()}."""
    data = assessment.get("data") or {}
    outcome = data.get("outcome") if isinstance(data, dict) else None
    if not isinstance(outcome, dict) or outcome.get("type") != args.threshold_type:
        return None
    for row in outcome.get("bounds") or []:
        if not isinstance(row, dict) or row.get("bound") != args.bound:
            continue
        if row.get("status") != args.status:
            continue
        if args.measured is not None and not _close(row.get("measured"), args.measured):
            continue
        return row
    return None


async def cmd_wait_threshold_evaluation(args: argparse.Namespace) -> None:
    """Poll until a judgment_threshold_evaluation for --service reports
    --bound with --status (and --measured, if given)."""
    async with CoreAPIClient(base_url=args.core_url) as client:
        async def fetch(c):
            return await c.get_assessments(
                kind="judgment_threshold_evaluation", service=args.service, limit=100,
            )

        def predicate(result: APIResult):
            for a in result.data or []:
                row = _threshold_row(a, args)
                if row is not None:
                    return a, row
            return None

        assessment, row = await _poll(
            client,
            description=(f"judgment_threshold_evaluation service={args.service} "
                         f"bound={args.bound} status={args.status} measured={args.measured}"),
            fetch=fetch,
            predicate=predicate,
            timeout_seconds=args.timeout,
            interval_seconds=args.interval,
        )
    _print_kv(
        THRESHOLD_ASSESSMENT_ID=assessment.get("id", ""),
        THRESHOLD_KEY=(assessment.get("data") or {}).get("threshold_key", ""),
        THRESHOLD_OVERALL_STATUS=(assessment.get("data") or {}).get("outcome", {}).get("status", ""),
        THRESHOLD_MEASURED=row.get("measured"),
        THRESHOLD_LIMIT=row.get("limit"),
    )


async def cmd_wait_threshold_breach(args: argparse.Namespace) -> None:
    """Poll until a threshold quality_breach for --service names --bound with
    --measured, at --severity; then check its evidence (verdict_evidence) is
    a breaching judgment_threshold_evaluation of the same threshold_key.

    Only a threshold breach matches (payload.threshold_type is set): an SLO
    quality_breach of the same service carries slo_name instead."""
    async with CoreAPIClient(base_url=args.core_url) as client:
        async def fetch(c):
            return await c.get_verdicts(
                verdict_type="quality_breach", service=args.service, limit=100,
            )

        def predicate(result: APIResult):
            for v in result.data or []:
                data = verdict_payload(v) or {}
                if data.get("threshold_type") != args.threshold_type:
                    continue
                for row in data.get("breaching_bounds") or []:
                    if (isinstance(row, dict) and row.get("bound") == args.bound
                            and _close(row.get("measured"), args.measured)):
                        return v, row
            return None

        verdict, row = await _poll(
            client,
            description=(f"threshold quality_breach service={args.service} "
                         f"bound={args.bound} measured={args.measured}"),
            fetch=fetch,
            predicate=predicate,
            timeout_seconds=args.timeout,
            interval_seconds=args.interval,
        )
        data = verdict_payload(verdict)
        if data.get("severity") != args.severity:
            _fail(f"threshold quality_breach {verdict.get('id')!r}: severity "
                  f"{data.get('severity')!r}, expected {args.severity!r}")
        names = sorted(r.get("bound") for r in data.get("breaching_bounds") or []
                       if isinstance(r, dict))
        if names != sorted(args.expect_breaching):
            _fail(f"threshold quality_breach {verdict.get('id')!r}: breaching_bounds "
                  f"{names!r}, expected {sorted(args.expect_breaching)!r}")
        summary = verdict_summary(verdict)
        if not isinstance(summary, str) or args.bound not in summary:
            _fail(f"threshold quality_breach {verdict.get('id')!r}: summary "
                  f"{summary!r} does not name {args.bound!r}")
        parents = verdict_evidence(verdict)
        assessments = await client.get_assessments(
            kind="judgment_threshold_evaluation", service=args.service, limit=100,
        )
        if not assessments.ok:
            _fail(f"GET /assessments failed: status={assessments.status_code}")
        status_args = argparse.Namespace(**{**vars(args), "status": "breach"})
        parent = next((a for a in assessments.data or []
                       if a.get("id") in parents and _threshold_row(a, status_args)), None)
        if parent is None:
            _fail(f"threshold quality_breach {verdict.get('id')!r}: evidence {parents!r} "
                  f"name no breaching judgment_threshold_evaluation of {args.service!r}")
        if (parent.get("data") or {}).get("threshold_key") != data.get("threshold_key"):
            _fail(f"threshold quality_breach {verdict.get('id')!r}: threshold_key "
                  f"{data.get('threshold_key')!r} differs from its parent's")
    _print_kv(
        THRESHOLD_BREACH_ID=verdict.get("id", ""),
        THRESHOLD_BREACH_SEVERITY=data.get("severity"),
        THRESHOLD_BREACH_PARENT=parent.get("id", ""),
        THRESHOLD_BREACH_LIMIT=row.get("limit"),
    )


async def cmd_assert_no_verdict(args: argparse.Namespace) -> None:
    """Fail if core holds any verdict of --type for --service (one fetch)."""
    async with CoreAPIClient(base_url=args.core_url) as client:
        result = await client.get_verdicts(
            verdict_type=args.verdict_type, service=args.service, limit=100,
        )
    if not result.ok:
        _fail(f"GET /verdicts failed: status={result.status_code} error={result.error!r}")
    if result.data:
        _fail(f"expected no {args.verdict_type} verdict for {args.service!r}, got "
              f"{[v.get('id') for v in result.data]!r}")
    _print_kv(NO_VERDICT_OK="true")


# --- the retrospective seam (opensrm-mtxr) ----------------------------------
#
# learn (nthlayer-workers, ``fetch_incident_chain``) builds an incident's
# retrospective from the snapshot's trigger verdicts plus every descendant of
# the snapshot id, and writes it once the chain is quiet and no unresolved
# case anchors on it. These commands are the only test of that seam against a
# real core: workers tests it against an in-memory copy of core's lineage
# rule, and core pins its half in
# ``test_descendants_of_an_assessment_id_returns_the_chain_that_names_it``
# (opensrm-brms). When opensrm-7t3q's typed relations land, all three change
# together.

_OUTCOME_RESOLUTION = "outcome_resolution"
_OPEN_CASE_STATES = ("pending", "leased")


async def _snapshots(client: CoreAPIClient) -> list[dict]:
    result = await client.get_assessments(kind="correlation_snapshot", limit=100)
    if not result.ok:
        _fail(f"GET /assessments failed: status={result.status_code} error={result.error!r}")
    return result.data or []


async def _snapshot(client: CoreAPIClient, snapshot_id: str) -> dict:
    for snapshot in await _snapshots(client):
        if snapshot.get("id") == snapshot_id:
            return snapshot
    _fail(f"no correlation_snapshot {snapshot_id!r} on core")


async def _respond_chain(client: CoreAPIClient, snapshot_id: str) -> list[dict]:
    """The verdicts that descend from the snapshot, oldest first, without
    outcome resolutions: what respond did about it."""
    result = await client.get_descendants(snapshot_id)
    if not result.ok:
        _fail(
            f"GET /verdicts/{snapshot_id}/descendants failed: "
            f"status={result.status_code} error={result.error!r}"
        )
    chain = [v for v in (result.data or []) if v.get("type") != _OUTCOME_RESOLUTION]
    return sorted(chain, key=lambda v: v.get("created_at", ""))


async def _retrospectives_for(client: CoreAPIClient, snapshot_id: str) -> list[dict]:
    result = await client.get_assessments(kind="retrospective", limit=100)
    if not result.ok:
        _fail(f"GET /assessments failed: status={result.status_code} error={result.error!r}")
    return [
        a for a in (result.data or [])
        if (a.get("data") or {}).get("correlation_snapshot_id") == snapshot_id
    ]


async def cmd_snapshot_of_verdict(args: argparse.Namespace) -> None:
    """The correlation snapshot whose incident a respond verdict belongs to,
    and that incident's last verdict.

    Found the way learn finds it, from the other end: the snapshot among
    whose descendants the verdict is. Fails unless exactly one snapshot
    claims it.
    """
    async with CoreAPIClient(base_url=args.core_url) as client:
        owners = []
        for snapshot in await _snapshots(client):
            chain = await _respond_chain(client, snapshot["id"])
            if args.verdict_id in {v.get("id") for v in chain}:
                owners.append((snapshot, chain))
    if len(owners) != 1:
        _fail(
            f"expected exactly one correlation_snapshot with {args.verdict_id!r} among its "
            f"descendants, got {[s.get('id') for s, _ in owners]!r}"
        )
    snapshot, chain = owners[0]
    _print_kv(
        SNAPSHOT_ID=snapshot["id"],
        SNAPSHOT_SERVICE=snapshot.get("service", "") or "",
        RESPOND_VERDICT_COUNT=str(len(chain)),
        RESPOND_LAST_VERDICT_ID=chain[-1].get("id", ""),
        RESPOND_LAST_VERDICT_TYPE=chain[-1].get("type", ""),
    )


async def cmd_assert_no_retrospective(args: argparse.Namespace) -> None:
    """Fail if core holds a retrospective for --snapshot-id (one fetch)."""
    async with CoreAPIClient(base_url=args.core_url) as client:
        found = await _retrospectives_for(client, args.snapshot_id)
    if found:
        _fail(
            f"expected no retrospective for {args.snapshot_id!r}, got "
            f"{[(a.get('id'), (a.get('data') or {}).get('closed_by')) for a in found]!r}"
        )
    _print_kv(NO_RETROSPECTIVE_OK="true")


async def cmd_resolve_cases_for_snapshot(args: argparse.Namespace) -> None:
    """The operator's part: resolve, through PUT /cases/{id}/resolve, every
    open case anchored on one of the snapshot's trigger verdicts.

    Those are the cases that hold the snapshot's retrospective back. Respond
    opens one per incident, anchored on the first breach verdict, and leaves
    it open when the incident stops at AWAITING_APPROVAL. Fails if there is
    none to resolve.
    """
    async with CoreAPIClient(base_url=args.core_url) as client:
        snapshot = await _snapshot(client, args.snapshot_id)
        triggers = set((snapshot.get("data") or {}).get("parent_ids") or [])
        service = snapshot.get("service")
        resolved: list[str] = []
        for state in _OPEN_CASE_STATES:
            result = await client.get_cases(state=state, service=service, limit=100)
            if not result.ok:
                _fail(f"GET /cases failed: status={result.status_code} error={result.error!r}")
            for case in result.data or []:
                if case.get("underlying_verdict") not in triggers:
                    continue
                done = await client.resolve_case(case["id"], args.resolution_id)
                if not done.ok:
                    _fail(
                        f"PUT /cases/{case['id']}/resolve failed: "
                        f"status={done.status_code} error={done.error!r}"
                    )
                resolved.append(case["id"])
    if not resolved:
        _fail(
            f"no open case for service {service!r} is anchored on a trigger of "
            f"{args.snapshot_id!r} ({sorted(triggers)!r})"
        )
    _print_kv(CASES_RESOLVED=str(len(resolved)), RESOLVED_CASE_IDS=",".join(resolved))


async def cmd_wait_retrospective(args: argparse.Namespace) -> None:
    """Poll for the snapshot's retrospective, then assert how it closed and
    that its timeline holds everything respond did.

    ``--closed-by`` is the expected ``data.closed_by``. The timeline must
    name every verdict that descends from the snapshot (and so at least
    one), and each ``--must-include`` id.
    """
    async with CoreAPIClient(base_url=args.core_url) as client:
        deadline = _now_utc() + dt.timedelta(seconds=args.timeout)
        found: list[dict] = []
        while not found and _now_utc() < deadline:
            found = await _retrospectives_for(client, args.snapshot_id)
            if not found:
                await asyncio.sleep(args.interval)
        if not found:
            _fail(f"no retrospective for {args.snapshot_id!r} after {args.timeout:.0f}s")
        if len(found) > 1:
            _fail(
                f"expected one retrospective for {args.snapshot_id!r}, got "
                f"{[a.get('id') for a in found]!r}"
            )
        retro = found[0]
        chain = await _respond_chain(client, args.snapshot_id)

    data = retro.get("data") or {}
    if data.get("closed_by") != args.closed_by:
        _fail(
            f"retrospective {retro.get('id')!r} closed_by={data.get('closed_by')!r}, "
            f"expected {args.closed_by!r}"
        )
    timeline_ids = {entry.get("id") for entry in data.get("timeline") or []}
    respond_ids = {v.get("id") for v in chain}
    if not respond_ids:
        _fail(f"no verdict descends from {args.snapshot_id!r}: respond did nothing to include")
    missing = sorted((respond_ids | set(args.must_include)) - timeline_ids)
    if missing:
        _fail(
            f"retrospective {retro.get('id')!r} timeline lacks "
            f"{missing!r} (respond's verdicts and the required ids); it has {sorted(str(i) for i in timeline_ids)!r}"
        )
    _print_kv(
        RETRO_ID=retro.get("id", ""),
        RETRO_CLOSED_BY=data.get("closed_by", ""),
        RETRO_VERDICT_COUNT=str(data.get("verdict_count", "")),
        RETRO_RESPOND_VERDICTS=str(len(respond_ids)),
    )


async def cmd_assert_lineage(args: argparse.Namespace) -> None:
    """Assert that ``parent_id`` appears in ``child_id``'s ancestry chain.

    Strong form of the lineage check: walks GET /verdicts/{child}/ancestors
    and asserts ``parent_id`` is in the returned list. This catches the
    regression class where lineage has the right verdict types but wrong IDs.
    """
    async with CoreAPIClient(base_url=args.core_url) as client:
        result = await client.get_ancestors(args.child_id, max_hops=args.max_hops)
        if not result.ok:
            _fail(
                f"GET /verdicts/{args.child_id}/ancestors failed: "
                f"status={result.status_code} error={result.error!r}"
            )
        ancestors = result.data or []
        ancestor_ids = {a.get("id") for a in ancestors}
        if args.parent_id not in ancestor_ids:
            _fail(
                f"Lineage assertion failed: {args.parent_id!r} not found in "
                f"ancestors of {args.child_id!r}. Got {sorted(ancestor_ids)!r}"
            )
    _print_kv(LINEAGE_OK="true", ANCESTOR_COUNT=str(len(ancestors)))


async def cmd_fetch_case_via_bench(args: argparse.Namespace) -> None:
    """Call ``nthlayer_bench.sre.case_bench.fetch_case_bench`` and assert ≥1 case.

    This proves that bench's logic layer reads through the core API (not via
    direct DB access). The widget rendering layer is unit-tested separately
    in ``nthlayer-bench/tests/`` and is intentionally out of scope here.
    """
    from nthlayer_bench.sre.case_bench import fetch_case_bench

    async with CoreAPIClient(base_url=args.core_url) as client:
        view = await fetch_case_bench(client, state=args.state, limit=args.limit)
    if not view.flat:
        _fail(
            f"bench fetch_case_bench returned no cases (state={args.state!r}). "
            f"This proves bench's read path is connecting to core but the case "
            f"queue is empty — likely a respond/case-creation regression."
        )
    if args.expect_case_id is not None:
        returned = [c.case_id for c in view.flat]
        if args.expect_case_id not in returned:
            _fail(
                f"bench fetch_case_bench (state={args.state!r}) did not return case "
                f"{args.expect_case_id!r}; it returned {returned!r}"
            )
    first = view.flat[0]
    _print_kv(
        BENCH_CASE_COUNT=str(len(view.flat)),
        BENCH_CASE_ID=first.case_id,
        BENCH_CASE_PRIORITY=first.priority,
    )


async def cmd_render_portfolio(args: argparse.Namespace) -> None:
    """Render the canonical portfolio table for demo Step 1 / Step 8.

    Joins the most-recent portfolio_status assessment (per-service overall
    status + slo_count) with recent slo_status assessments (per-SLO
    percent_consumed). The per-service "budget remaining" cell is computed
    as ``100 - max(percent_consumed across that service's SLOs)`` — the
    worst-SLO view, which matches how operators read the table during an
    incident (one breached SLO defines the budget you have left).

    Pattern (b) per opensrm-42y.16 audit: poll worker-emitted assessments
    rather than invoking observe CLI on demand. The renderer is read-only
    against core's HTTP API.
    """
    try:
        async with CoreAPIClient(base_url=args.core_url) as client:
            port_result = await client.get_assessments(
                kind="portfolio_status", limit=1,
            )
            if not port_result.ok:
                print(
                    f"  (portfolio_status fetch failed: {port_result.error})",
                    file=sys.stderr,
                )
                return
            if not port_result.data:
                print("  (no portfolio_status assessment available yet)")
                return
            portfolio = port_result.data[0]
            data = portfolio.get("data", {}) or {}
            services = data.get("services", []) or []

            # Per-service slo_status fetches. Avoids the truncation risk of
            # a single bulk limit=N query when one noisy service's SLOs
            # could evict another service's latest reading past the page
            # boundary. For demo-scale portfolios (≤ tens of services), the
            # extra HTTP calls cost milliseconds.
            per_svc_worst: dict[str, float] = {}
            for s in services:
                svc = s.get("service") or ""
                if not svc:
                    continue
                slo_result = await client.get_assessments(
                    service=svc, kind="slo_status", limit=50,
                )
                if not slo_result.ok:
                    # Partial failure: surface to stderr so the empty row
                    # is distinguishable from "no slo_status yet." The
                    # render itself continues — one bad service does not
                    # collapse the whole table.
                    print(
                        f"  (slo_status fetch failed for {svc}: {slo_result.error})",
                        file=sys.stderr,
                    )
                    continue
                # Assessments are ordered created_at DESC, so the first
                # occurrence of each slo_name in the response is its latest.
                seen: set[str] = set()
                for a in (slo_result.data or []):
                    d = a.get("data", {}) or {}
                    slo_name = d.get("slo_name", "?")
                    if slo_name in seen:
                        continue
                    seen.add(slo_name)
                    pc = d.get("percent_consumed")
                    # Type-guard before max(): a malformed worker emit
                    # (string "n/a", bool, etc.) would otherwise TypeError
                    # mid-loop and collapse the whole render.
                    if not isinstance(pc, (int, float)) or isinstance(pc, bool):
                        continue
                    current = per_svc_worst.get(svc)
                    per_svc_worst[svc] = pc if current is None else max(current, pc)

            for s in sorted(services, key=lambda x: x.get("service", "")):
                svc = s.get("service", "?")
                status = s.get("overall_status", "?")
                slos = s.get("slo_count", 0)
                pc = per_svc_worst.get(svc)
                if pc is None:
                    budget_cell = "budget=  N/A"
                else:
                    remaining = max(0.0, 100.0 - pc)
                    budget_cell = f"budget={remaining:>5.1f}%"
                slo_label = "SLO" if slos == 1 else "SLOs"
                print(f"  {svc:<16} {status:<10}  {budget_cell}  ({slos} {slo_label})")

            print(
                f"  total: {data.get('total_services', 0)} services "
                f"({data.get('healthy_count', 0)} healthy / "
                f"{data.get('warning_count', 0)} warning / "
                f"{data.get('critical_count', 0)} critical / "
                f"{data.get('exhausted_count', 0)} exhausted)"
            )
    except Exception as exc:
        # Demo helper: a connection error or unexpected payload must
        # not bubble a Python traceback into the demo terminal. Single
        # diagnostic line on stderr; exit 0 so the scenario continues.
        print(
            f"  (portfolio render failed: {exc.__class__.__name__}: {exc})",
            file=sys.stderr,
        )


def cmd_assert_latency(args: argparse.Namespace) -> None:
    """Assert (end - start) ≤ ``max_seconds``.

    The integration test defines end-to-end pipeline latency as
    ``case.created_at - quality_breach.created_at``. That spans
    measure → correlate → respond → case creation, the path the bead's
    "<30s p99" budget targets.
    """
    start = _parse_iso(args.start)
    end = _parse_iso(args.end)
    delta = (end - start).total_seconds()
    if delta < 0:
        _fail(f"Latency assertion failed: end ({args.end}) precedes start ({args.start})")
    if delta > args.max_seconds:
        _fail(
            f"Latency assertion failed: {delta:.1f}s > {args.max_seconds:.1f}s "
            f"(start={args.start} end={args.end})"
        )
    _print_kv(LATENCY_SECONDS=f"{delta:.1f}", LATENCY_OK="true")


# --- argparse wiring --------------------------------------------------------

def _add_common(parser: argparse.ArgumentParser, *, with_poll: bool = True) -> None:
    parser.add_argument("--core-url", default="http://localhost:8000")
    if with_poll:
        parser.add_argument("--timeout", type=float, default=30.0,
                            help="poll timeout in seconds")
        parser.add_argument("--interval", type=float, default=1.0,
                            help="poll interval in seconds")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="three_tier_assertions")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("wait-heartbeat")
    _add_common(p)
    p.add_argument("--component", default=None,
                   help="filter by component name (e.g. observe.collect, measure)")
    p.add_argument("--expect-health", default=None,
                   help="wait for a heartbeat whose health core reports as this "
                        "(healthy, degraded)")

    p = sub.add_parser("wait-verdict-type")
    _add_common(p)
    p.add_argument("verdict_type")
    p.add_argument("--service", default=None)
    _add_content_options(p)
    p.add_argument("--severity-by-budget", action="store_true",
                   help="the verdict's payload must be a self-consistent judgment "
                        "breach: target and current_value are percentages, "
                        "current_value is below target, and severity is what "
                        "the documented budget thresholds give for the two")

    p = sub.add_parser("wait-assessment-kind")
    _add_common(p)
    p.add_argument("kind")
    p.add_argument("--service", default=None)
    _add_content_options(p)

    p = sub.add_parser("wait-case")
    _add_common(p)
    p.add_argument("--service", default=None)
    _add_content_options(p)

    p = sub.add_parser("wait-threshold-evaluation")
    _add_common(p)
    p.add_argument("--service", required=True)
    p.add_argument("--threshold-type", default="calibration")
    p.add_argument("--bound", required=True)
    p.add_argument("--status", required=True, choices=["within", "breach", "not_evaluable"])
    p.add_argument("--measured", type=float, default=None)

    p = sub.add_parser("wait-threshold-breach")
    _add_common(p)
    p.add_argument("--service", required=True)
    p.add_argument("--threshold-type", default="calibration")
    p.add_argument("--bound", required=True)
    p.add_argument("--measured", type=float, required=True)
    p.add_argument("--severity", default="high")
    p.add_argument("--expect-breaching", nargs="+", required=True,
                   help="every bound the breach's breaching_bounds must name, no more")

    p = sub.add_parser("assert-no-verdict")
    _add_common(p, with_poll=False)
    p.add_argument("verdict_type")
    p.add_argument("--service", required=True)

    p = sub.add_parser("snapshot-of-verdict")
    _add_common(p, with_poll=False)
    p.add_argument("verdict_id")

    p = sub.add_parser("assert-no-retrospective")
    _add_common(p, with_poll=False)
    p.add_argument("--snapshot-id", required=True)

    p = sub.add_parser("resolve-cases-for-snapshot")
    _add_common(p, with_poll=False)
    p.add_argument("--snapshot-id", required=True)
    p.add_argument("--resolution-id", required=True)

    p = sub.add_parser("wait-retrospective")
    _add_common(p)
    p.add_argument("--snapshot-id", required=True)
    p.add_argument("--closed-by", required=True, choices=["quiet", "max_age"])
    p.add_argument("--must-include", nargs="*", default=[],
                   help="verdict ids the timeline must name")

    p = sub.add_parser("assert-lineage")
    _add_common(p, with_poll=False)
    p.add_argument("child_id")
    p.add_argument("parent_id")
    p.add_argument("--max-hops", type=int, default=None)

    p = sub.add_parser("fetch-case-via-bench")
    _add_common(p, with_poll=False)
    # Default state matches fetch_case_bench's own default — newly-emitted
    # cases land in "pending" before any operator picks them up.
    p.add_argument("--state", default="pending")
    p.add_argument("--limit", type=int, default=50)
    p.add_argument("--expect-case-id", default=None,
                   help="fail unless the returned cases include this id")

    p = sub.add_parser("render-portfolio")
    _add_common(p, with_poll=False)

    p = sub.add_parser("assert-latency")
    p.add_argument("start", help="ISO 8601 timestamp")
    p.add_argument("end", help="ISO 8601 timestamp")
    p.add_argument("max_seconds", type=float)

    args = parser.parse_args(argv)

    handler = {
        "wait-heartbeat": cmd_wait_heartbeat,
        "wait-verdict-type": cmd_wait_verdict_type,
        "wait-assessment-kind": cmd_wait_assessment_kind,
        "wait-case": cmd_wait_case,
        "wait-threshold-evaluation": cmd_wait_threshold_evaluation,
        "wait-threshold-breach": cmd_wait_threshold_breach,
        "assert-no-verdict": cmd_assert_no_verdict,
        "snapshot-of-verdict": cmd_snapshot_of_verdict,
        "assert-no-retrospective": cmd_assert_no_retrospective,
        "resolve-cases-for-snapshot": cmd_resolve_cases_for_snapshot,
        "wait-retrospective": cmd_wait_retrospective,
        "assert-lineage": cmd_assert_lineage,
        "fetch-case-via-bench": cmd_fetch_case_via_bench,
        "render-portfolio": cmd_render_portfolio,
        "assert-latency": cmd_assert_latency,
    }[args.cmd]

    try:
        if inspect.iscoroutinefunction(handler):
            asyncio.run(handler(args))
        else:
            handler(args)
    except TimeoutError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

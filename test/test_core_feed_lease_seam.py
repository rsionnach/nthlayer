"""nthlayer-common's change-feed and named-lease client against the real
nthlayer-core app, in one process (opensrm-emlf.2).

opensrm-4m8e added ``CoreAPIClient.get_events`` / ``iter_events`` and
``acquire_named_lease`` / ``get_named_lease`` / ``release_named_lease``.
common's own suite tests them against a fake built from core's OpenAPI; core's
suite tests the routes with its own HTTP client. This is where the client
meets the routes: paging, resuming from a cursor, the ``kinds`` filter, an
unknown kind, a drained long poll, and a lease's whole life, with names that
need URL quoting.

Fixture shapes come from core's OpenAPI (``nthlayer_core/_openapi``):
``Assessment`` requires ``id``, ``kind``, ``service`` and ``created_at``;
``CaseCreate`` requires ``id``, ``kind``, ``created_at`` and
``underlying_verdict``; an ``Event`` row is ``{seq, kind, id, op, at}``, with
``op`` ``updated`` for a case's lease, release or resolve.

CI: ``.github/workflows/core-feed-lease-seam.yml``, siblings at ``main``. By
hand, from the ecosystem root (``--frozen`` keeps core's uv.lock as it is):

    uv run --frozen --directory nthlayer-core --extra dev python -m pytest \\
        -o asyncio_mode=auto ../nthlayer/test/test_core_feed_lease_seam.py
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from httpx import ASGITransport
from nthlayer_common.api_client import CoreAPIClient, CoreAPIError
from nthlayer_core import server
from nthlayer_core.store import Store

CORE_URL = "http://core-in-process"
T0 = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)


class _InProcessClient(CoreAPIClient):
    """CoreAPIClient, with its HTTP client pointed at core's ASGI app."""

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                transport=ASGITransport(app=server.app), base_url=self.base_url,
            )
        return self._client


@pytest.fixture
def core(tmp_path: Path):
    """A real core Store behind the real app, and a client pointed at it."""
    store = Store(str(tmp_path / "core.db"))
    server.set_store(store)
    yield _InProcessClient(base_url=CORE_URL)
    server.set_store(None)
    store.close()


async def _ok(result_coro):
    result = await result_coro
    assert result.ok, (result.status_code, result.error, result.detail)
    return result


def _at(minutes: int) -> str:
    return (T0 + timedelta(minutes=minutes)).isoformat()


async def _write_records(core: CoreAPIClient) -> list[tuple[str, str, str]]:
    """Three verdicts, two assessments and a case, then a lease on the case.

    Returns the (kind, id, op) of each write, in the order it was made: the
    order the feed must hand them back in.
    """
    writes: list[tuple[str, str, str]] = []
    for n in range(3):
        vid = f"vrd-seam-{n}"
        await _ok(core.submit_verdict({
            "id": vid, "type": "quality_breach", "service": "checkout",
            "created_at": _at(n), "parent_ids": [],
        }))
        writes.append(("verdict", vid, "created"))
    for n in range(2):
        aid = f"asm-seam-{n}"
        await _ok(core.submit_assessment({
            "id": aid, "kind": "slo_status", "service": "checkout",
            "created_at": _at(10 + n), "data": {"n": n},
        }))
        writes.append(("assessment", aid, "created"))
    await _ok(core.create_case({
        "id": "case-seam", "kind": "incident", "created_at": _at(20),
        "underlying_verdict": "vrd-seam-0", "service": "checkout",
    }))
    writes.append(("case", "case-seam", "created"))
    # Core refuses a lease that has already expired, so its expiry is real
    # time ahead, not the frozen T0 the records are stamped with.
    await _ok(core.acquire_lease(
        "case-seam", "seam-operator", (datetime.now(UTC) + timedelta(minutes=5)).isoformat()))
    writes.append(("case", "case-seam", "updated"))
    return writes


def _shape(rows: list[dict]) -> list[tuple[str, str, str]]:
    return [(row["kind"], row["id"], row["op"]) for row in rows]


async def test_iter_events_pages_through_every_write_in_order(core):
    writes = await _write_records(core)

    rows = [row async for row in core.iter_events(limit=2)]

    assert _shape(rows) == writes
    seqs = [row["seq"] for row in rows]
    assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs), seqs
    assert all(set(row) >= {"seq", "kind", "id", "op", "at"} for row in rows), rows
    # A row is a reference: verdicts and cases read back by id. common has no
    # by-id getter for an assessment (only get_assessments, a query), so its
    # rows are checked by the shape above alone.
    readers = {"verdict": core.get_verdict, "case": core.get_case}
    for kind, record_id, _op in writes:
        if kind in readers:
            await _ok(readers[kind](record_id))


async def test_get_events_pages_and_next_is_the_last_seq(core):
    writes = await _write_records(core)

    first = (await _ok(core.get_events(limit=4))).data
    assert len(first["events"]) == 4
    assert first["next"] == first["events"][-1]["seq"]
    rest = (await _ok(core.get_events(after=first["next"], limit=100))).data

    assert _shape(first["events"] + rest["events"]) == writes
    assert rest["next"] == rest["events"][-1]["seq"]


async def test_resuming_from_a_cursor_skips_nothing_and_repeats_nothing(core):
    writes = await _write_records(core)
    every = [row async for row in core.iter_events()]

    cursor = every[2]["seq"]
    resumed = [row async for row in core.iter_events(after=cursor, limit=2)]

    assert _shape(resumed) == writes[3:]
    assert all(row["seq"] > cursor for row in resumed)


async def test_kinds_filter_returns_only_those_kinds(core):
    writes = await _write_records(core)

    cases = [row async for row in core.iter_events(kinds=["case"])]
    assert _shape(cases) == [w for w in writes if w[0] == "case"]

    two = [row async for row in core.iter_events(kinds=["verdict", "assessment"], limit=2)]
    assert _shape(two) == [w for w in writes if w[0] in ("verdict", "assessment")]


async def test_an_unknown_kind_is_core_422_and_iter_events_raises(core):
    await _write_records(core)

    result = await core.get_events(kinds=["changes"])
    assert result.status_code == 422, (result.status_code, result.error, result.detail)
    assert not result.ok

    with pytest.raises(CoreAPIError):
        async for _row in core.iter_events(kinds=["changes"]):
            pass


async def test_a_drained_long_poll_answers_an_empty_page_at_the_cursor(core):
    await _write_records(core)
    last = [row async for row in core.iter_events()][-1]["seq"]

    page = (await _ok(core.get_events(after=last, wait=1))).data

    assert page["events"] == []
    assert page["next"] == last


@pytest.mark.parametrize("name", [
    "night-shift",
    "reconcile.feed",
    "has space",
    "q?mark",
    "hash#tag",
    "per%cent",
])
async def test_named_lease_life(core, name):
    granted = await _ok(core.acquire_named_lease(name, "holder-a", 60))
    assert granted.data["status"] == "granted", granted.data
    assert granted.data["name"] == name and granted.data["holder"] == "holder-a"

    renewed = await _ok(core.acquire_named_lease(name, "holder-a", 60))
    assert renewed.data["status"] == "renewed", renewed.data

    held = await core.acquire_named_lease(name, "holder-b", 60)
    assert held.status_code == 409 and held.error == "lease_held", (held.status_code, held.error)
    assert held.detail["holder"] == "holder-a", held.detail

    seen = await _ok(core.get_named_lease(name))
    assert seen.data["holder"] == "holder-a", seen.data

    wrong = await core.release_named_lease(name, "holder-b")
    assert wrong.status_code == 409 and wrong.error == "lease_held", (wrong.status_code, wrong.error)

    await _ok(core.release_named_lease(name, "holder-a"))

    gone = await core.get_named_lease(name)
    assert gone.status_code == 404 and gone.error == "not_found", (gone.status_code, gone.error)
    again = await core.release_named_lease(name, "holder-a")
    assert again.status_code == 404, again.status_code

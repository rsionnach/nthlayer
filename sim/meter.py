"""What a night's model calls cost, counted as they are made (opensrm-xjgb.2).

Spec: docs/superpowers/specs/2026-12-16-night-shift-design.md, "Safety rails".
Correlate's summary drops the usage of its call, and a retried call reports
only its last, so neither can be read from the pipeline's results. Every call
goes through one Instructor client (``nthlayer_common.llm_structured``) over
Anthropic's, and both send a request again when it fails. Only the HTTP client
under them sees each one, so requests are counted there.

A request is a line in ``calls.jsonl`` as it is sent, and its answer another,
so a night killed halfway still knows what it spent.
"""
from __future__ import annotations

import json
import threading
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from sim.report import Usage


class Meter:
    """Counts calls against the incident ``self.incident``. The hooks run on
    the threads the pipeline calls the model from, a call's all on one."""

    def __init__(self, path: Path, price: dict | None) -> None:
        self.incident = -1
        self._path = path
        self._price = price
        self._lock = threading.Lock()
        self._thread = threading.local()
        self._calls = [json.loads(line) for line in _whole_lines(path)]

    def install(self, client: Any) -> None:
        """Count every request ``client``, Instructor's over Anthropic's, makes."""
        http = client.client._client
        http.event_hooks = {**http.event_hooks,
                            "request": [*http.event_hooks["request"], self._sent]}
        client.on("completion:response", self._answered)

    def _sent(self, request: Any) -> None:
        # An answer can come after the pipeline gave up and the night went on.
        self._thread.incident = self.incident
        self._add({"n": self.incident, "sent": True})

    def _answered(self, response: Any) -> None:
        usage = response.usage
        self._add({"n": self._thread.incident,
                   "input": usage.input_tokens, "output": usage.output_tokens})

    def _add(self, call: dict) -> None:
        with self._lock:
            self._calls.append(call)
            with open(self._path, "a") as out:
                out.write(json.dumps(call) + "\n")

    def usage(self, incident: int) -> Usage:
        """What ``incident``'s calls reported."""
        answers, unanswered = _split(c for c in self._snapshot() if c["n"] == incident)
        return Usage(input_tokens=sum(c["input"] for c in answers),
                     output_tokens=sum(c["output"] for c in answers),
                     calls=len(answers), uncounted_calls=unanswered)

    def tokens(self) -> int:
        """Tokens spent so far, for the cap: a request with no answer reports
        none, and may have been charged, so it counts as the largest one seen."""
        return round(self._spent(lambda c: c["input"] + c["output"]))

    def usd(self) -> float | None:
        """Dollars spent so far, for the cap, counted as ``tokens`` does. None
        without a price."""
        price = self._price
        if price is None:
            return None
        return self._spent(lambda c: (c["input"] * price["input"] + c["output"] * price["output"])
                           / 1_000_000)

    def _spent(self, cost: Any) -> float:
        answers, unanswered = _split(self._snapshot())
        costs = [cost(c) for c in answers]
        return sum(costs) + unanswered * max(costs, default=0)

    def _snapshot(self) -> list[dict]:
        with self._lock:
            return list(self._calls)


def _split(lines: Iterable[dict]) -> tuple[list[dict], int]:
    """The answers, and how many requests had none. ``lines`` are those of
    ``calls.jsonl``: one per request sent, and one more per answer."""
    lines = list(lines)
    answers = [line for line in lines if "sent" not in line]
    sent = len(lines) - len(answers)
    return answers, sent - len(answers)


def _whole_lines(path: Path) -> list[str]:
    """The file's lines. A kill can cut the last one short: it is dropped from
    the file too, or the next call would be written onto its end."""
    if not path.exists():
        return []
    text = path.read_text()
    whole = text[:text.rfind("\n") + 1]
    if whole != text:
        path.write_text(whole)
    return whole.splitlines()

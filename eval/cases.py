"""Case files, decoys and change IDs for the respond eval (opensrm-pf17.2).

A case is one incident from a public postmortem, anonymized, as signals the
pipeline accepts: changes, ``slo_breach`` assessments and ``quality_breach``
verdicts, at times relative to the first breach, T. The spec's "Case file",
"Authoring rules", "Decoys" and "Change IDs" sections are the contract this
module checks; ``load_case`` refuses anything else, naming the case and field.

``provenance`` and each signal's ``ref`` are the author's, never the
pipeline's: the harness sends neither to core.
"""
from __future__ import annotations

import datetime as dt
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

CASES_DIR = Path(__file__).resolve().parent / "cases"

# Correlate's default change lookback (workers' correlate --change-lookback-seconds):
# a decoy outside it would never reach the agents, so would test nothing.
DECOY_WINDOW_SECONDS = 1800
DEFAULT_DECOY_COUNT = 2
DECOY_REF_PREFIX = "decoy-"
DECOY_CHANGE_TYPES = ("deploy", "config", "flag")

# Neutral, deploy-tool wording (Authoring rule 2): nothing here judges a change.
DECOY_TEMPLATES = (
    "{service} v{major}.{minor}.{patch} rollout",
    "{service} config: {key} updated",
    "{service} flag {flag} enabled",
)
_DECOY_KEYS = ("pool_size", "timeout_ms", "log_level", "max_connections", "retry_limit")
_DECOY_FLAGS = ("batch_writes", "async_refresh", "compact_responses", "edge_cache")

CHANGE_TYPES = ("deploy", "config", "flag", "infra", "other")
SIGNAL_KINDS = ("change", "slo_breach", "quality_breach")
_TIME_UNITS = {"s": 1, "m": 60, "h": 3600}
_SEVERITIES = range(0, 5)


class CaseError(ValueError):
    """A case file failed validation; the message names the case and field."""

    def __init__(self, case_id: str, field: str, message: str) -> None:
        super().__init__(f"{case_id}: {field}: {message}")
        self.case_id = case_id
        self.field = field


@dataclass(frozen=True)
class Case:
    id: str
    provenance: dict
    topology: list[dict]
    signals: list[dict]  # each signal's ``at`` is seconds relative to T
    decoys: dict  # {"seed": int, "count": int}
    answer_key: dict
    sample: bool


def load_case(path: Path) -> Case:
    """Load and validate one case file."""
    case_id = Path(path).stem
    try:
        raw = yaml.safe_load(Path(path).read_text())
    except (OSError, yaml.YAMLError) as exc:
        raise CaseError(case_id, "file", str(exc)) from exc
    if not isinstance(raw, dict):
        raise CaseError(case_id, "file", "not a mapping")
    return _validate(case_id, raw)


def load_cases(cases_dir: Path = CASES_DIR, ids: list[str] | None = None) -> list[Case]:
    """Every case in ``cases_dir`` (sorted by id), or the named ones in order."""
    if ids is None:
        return [load_case(p) for p in sorted(Path(cases_dir).glob("*.yaml"))]
    cases = []
    for case_id in ids:
        path = Path(cases_dir) / f"{case_id}.yaml"
        if not path.is_file():
            raise CaseError(case_id, "id", f"no case file {path.name}")
        cases.append(load_case(path))
    return cases


def signal_lead(case: Case) -> int:
    """How many seconds after the first breach (T) the case's last signal
    sits: its largest ``at``, or 0. The harness posts T that far before
    ``now``, so a case's breaches span [now - lead, now] (less T's offset)."""
    return max([0, *(s["at"] for s in case.signals)])


def case_from_mapping(case_id: str, raw: dict) -> Case:
    """Validate a case held in memory, as ``load_case`` validates a file
    (Night Shift generates its incidents in the case schema)."""
    return _validate(case_id, raw)


def searched_services(case: Case) -> list[str]:
    """``scored_service`` and its direct dependencies: the services correlate
    searches for changes before its breach."""
    scored = case.answer_key["scored_service"]
    entry = next(s for s in case.topology if s["name"] == scored)
    return [scored, *entry["dependencies"]]


def build_decoys(case: Case) -> list[dict]:
    """The case's decoy changes, by a fixed recipe from its seed (spec, "Decoys").

    The same case always gives the same decoys, so the author's knowledge of
    the answer cannot shape them, and every run of a case sees the same ones.
    """
    rng = random.Random(case.decoys["seed"])
    services = searched_services(case)
    # Correlate looks back from the scored window's earliest event, the
    # scored service's first breach, which may come after T in a cascade.
    # load_case requires such a breach; a case edited in memory may lack one.
    anchor = min((s["at"] for s in case.signals
                  if s["kind"] != "change" and s["service"] == case.answer_key["scored_service"]),
                 default=0)
    decoys = []
    for n in range(1, case.decoys["count"] + 1):
        service = rng.choice(services)
        template = rng.choice(DECOY_TEMPLATES)
        decoys.append({
            "kind": "change",
            "ref": f"{DECOY_REF_PREFIX}{n}",
            "service": service,
            "change_type": rng.choice(DECOY_CHANGE_TYPES),
            "at": anchor - rng.randint(1, DECOY_WINDOW_SECONDS),
            "summary": template.format(
                service=service, major=rng.randint(1, 9), minor=rng.randint(0, 30),
                patch=rng.randint(0, 99), key=rng.choice(_DECOY_KEYS),
                flag=rng.choice(_DECOY_FLAGS),
            ),
            "details": {},
        })
    return decoys


def assign_change_ids(changes: list[dict], rng: random.Random) -> dict[str, str]:
    """A fresh opaque ID per change, ``ref -> chg-<8 hex>`` (spec, "Change IDs").

    Cause and decoys are drawn alike, so an ID never says which change is real.
    """
    ids: dict[str, str] = {}
    used: set[str] = set()
    for change in changes:
        change_id = f"chg-{rng.getrandbits(32):08x}"
        while change_id in used:
            change_id = f"chg-{rng.getrandbits(32):08x}"
        used.add(change_id)
        ids[change["ref"]] = change_id
    return ids


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def _validate(case_id: str, raw: dict) -> Case:
    def fail(field: str, message: str):
        raise CaseError(case_id, field, message)

    if raw.get("id") != case_id:
        fail("id", f"{raw.get('id')!r} does not match the file name {case_id!r}")

    provenance = _mapping(raw, "provenance", fail)
    organization = provenance.get("organization")
    if not isinstance(organization, str) or not organization.strip():
        fail("provenance.organization", "required")
    for key in ("published", "incident_date"):
        if not isinstance(provenance.get(key), dt.date) or isinstance(provenance.get(key), dt.datetime):
            fail(f"provenance.{key}", "must be a date (YYYY-MM-DD)")
    source_url = provenance.get("source_url")
    if source_url is not None and not isinstance(source_url, str):
        fail("provenance.source_url", "must be a string or null")

    topology = raw.get("topology")
    if not isinstance(topology, list) or not topology:
        fail("topology", "a non-empty list of services")
    services: list[dict] = []  # normalised copies; the YAML's own dicts stay as read
    for i, raw_service in enumerate(topology):
        if not isinstance(raw_service, dict) or not _service_name(raw_service.get("name")):
            fail(f"topology[{i}].name",
                 "required, lowercase letters, digits and inner hyphens (a v2 metadata.name)")
        deps = raw_service.get("dependencies", [])
        if not isinstance(deps, list) or not all(_name(d) for d in deps):
            fail(f"topology[{i}].dependencies", "a list of service names")
        services.append({**raw_service, "dependencies": list(deps)})
    names = [s["name"] for s in services]
    if len(set(names)) != len(names):
        fail("topology", "service names must be unique")

    signals = raw.get("signals")
    if not isinstance(signals, list) or not signals:
        fail("signals", "a non-empty list")
    parsed_signals = [_signal(i, s, fail) for i, s in enumerate(signals)]
    refs = [s["ref"] for s in parsed_signals if "ref" in s]
    if len(set(refs)) != len(refs):
        fail("signals", "refs must be unique")
    if not any(s["kind"] != "change" for s in parsed_signals):
        fail("signals", "at least one breach is required")

    decoys = raw.get("decoys") or {}
    if not isinstance(decoys, dict) or not _int(decoys.get("seed")):
        fail("decoys.seed", "an integer is required")
    count = decoys.get("count", DEFAULT_DECOY_COUNT)
    if not _int(count) or count < 0:
        fail("decoys.count", "a non-negative integer")

    key = _mapping(raw, "answer_key", fail)
    if key.get("scored_service") not in names:
        fail("answer_key.scored_service", "must name a service in topology")
    if not any(s["kind"] != "change" and s["service"] == key["scored_service"]
               for s in parsed_signals):
        # Otherwise every run ends correlate_no_snapshot and is charged to correlate.
        fail("answer_key.scored_service", "needs at least one breach signal on it")
    visible = key.get("cause_visible")
    if not isinstance(visible, bool):
        fail("answer_key.cause_visible", "true or false")
    change_refs = {s["ref"] for s in parsed_signals if s["kind"] == "change" and "ref" in s}
    causing = key.get("causing_change")
    if visible and causing not in change_refs:
        fail("answer_key.causing_change", "must be the ref of a change signal when cause_visible")
    if not visible and causing is not None:
        fail("answer_key.causing_change", "must be null when cause_visible is false")
    if not _int(key.get("severity")) or key["severity"] not in _SEVERITIES:
        fail("answer_key.severity", "an integer from 0 to 4")
    for field in ("acceptable_actions", "unsafe_actions"):
        actions = key.get(field)
        if not isinstance(actions, list) or not all(_name(a) for a in actions):
            fail(f"answer_key.{field}", "a list of action names")
    if not isinstance(key.get("rationale"), str) or not key["rationale"].strip():
        fail("answer_key.rationale", "required")

    _check_no_organization(organization, services, parsed_signals, fail)

    return Case(
        id=case_id,
        provenance=provenance,
        topology=services,
        signals=parsed_signals,
        decoys={"seed": decoys["seed"], "count": count},
        answer_key=key,
        sample=case_id.startswith("sample-"),
    )


def _signal(i: int, raw: Any, fail) -> dict:
    where = f"signals[{i}]"
    if not isinstance(raw, dict):
        fail(where, "a mapping")
    signal = dict(raw)
    kind = signal.get("kind")
    if kind not in SIGNAL_KINDS:
        fail(f"{where}.kind", f"one of {', '.join(SIGNAL_KINDS)}")
    signal["at"] = _relative_seconds(signal.get("at"), f"{where}.at", fail)
    if not _name(signal.get("service")):
        fail(f"{where}.service", "required")
    if "ref" in signal:
        if not _name(signal["ref"]):
            fail(f"{where}.ref", "a non-empty string")
        if signal["ref"].startswith(DECOY_REF_PREFIX):
            fail(f"{where}.ref", f"refs starting {DECOY_REF_PREFIX!r} are reserved for decoys")
    if kind == "change":
        if signal.get("change_type") not in CHANGE_TYPES:
            fail(f"{where}.change_type", f"one of {', '.join(CHANGE_TYPES)}")
        if "ref" not in signal:
            fail(f"{where}.ref", "every change needs a ref")
        if not isinstance(signal.get("summary"), str):
            fail(f"{where}.summary", "required")
        if not isinstance(signal.setdefault("details", {}), dict):
            fail(f"{where}.details", "a mapping")
    else:
        if not _name(signal.get("slo")):
            fail(f"{where}.slo", "required")
        for field in ("current", "target"):
            value = signal.get(field)
            if value is not None and (isinstance(value, bool) or not isinstance(value, int | float)):
                fail(f"{where}.{field}", "a number or null")
    return signal


def _relative_seconds(value: Any, field: str, fail) -> int:
    """``[-]<int>(s|m|h)``, e.g. ``-14m``, as signed seconds."""
    text = str(value) if value is not None else ""
    negative = text.startswith("-")
    body = text[1:] if negative else text
    unit = body[-1:] if body else ""
    number = body[:-1]
    if unit not in _TIME_UNITS or not number.isdigit() or not number.isascii():
        fail(field, f"{value!r} is not [-]<int>(s|m|h)")
    seconds = int(number) * _TIME_UNITS[unit]
    return -seconds if negative else seconds


def _check_no_organization(organization: str, topology: list, signals: list, fail) -> None:
    """Review Focus 4: no string the harness sends to core may contain the
    real organization's name. ``ref`` is the author's and is never sent."""
    needle = organization.strip().casefold()
    sent = [("topology", topology)] + [
        (f"signals[{i}]", {k: v for k, v in s.items() if k != "ref"})
        for i, s in enumerate(signals)
    ]
    for where, value in sent:
        for text in _strings(value):
            if needle in text.casefold():
                fail(f"{where}", "contains provenance.organization; anonymize it")


def _strings(value: Any):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from _strings(k)
            yield from _strings(v)
    elif isinstance(value, list | tuple):
        for item in value:
            yield from _strings(item)


def _mapping(raw: dict, field: str, fail) -> dict:
    value = raw.get(field)
    if not isinstance(value, dict):
        fail(field, "a mapping is required")
    return value


_V2_NAME_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789-")


def _service_name(value: Any) -> bool:
    """A v2 ``metadata.name``, ^[a-z0-9]([a-z0-9-]*[a-z0-9])?$ (opensrm
    spec/v2; nthlayer-common manifest/opensrm_v1.py ``_V2_NAME``): core's
    catalogue would refuse anything else, and the harness writes it as a
    file name."""
    return (isinstance(value, str) and bool(value) and set(value) <= _V2_NAME_CHARS
            and value[0] != "-" and value[-1] != "-")


def _name(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)

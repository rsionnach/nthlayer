"""Night Shift CLI (opensrm-ukja: ``plan``; opensrm-xjgb.2: ``run``, ``bench``).

    python sim/night_shift.py plan --incidents 300 --hours 8 --seed 20261216
    python sim/night_shift.py run --incidents 300 --hours 8 --max-usd 40
    python sim/night_shift.py run --resume <run-id>
    python sim/night_shift.py bench <run-id>

``plan`` prints the fleet, the night's mix of shapes and clarities and the
first incidents' clusters, with no model call and no core. ``run`` runs a
night (``sim.run_loop``) and writes its report; ``bench`` serves a
run's store, finished or stopped, for the Bench. sim/README.md says how to use them.

Exit codes: 0 done, 1 the night broke off (a fault, or no model call answered)
or failed its isolation check, 2 refused before it began, 130 interrupted.

Spec: docs/superpowers/specs/2026-12-16-night-shift-design.md, "CLI" and
"Safety rails".
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import fcntl
import json
import logging
import os
import shlex
import signal
import sys
from collections import Counter
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NamedTuple
from urllib.request import getproxies_environment

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
# Run as a script from anywhere: the repo root holds eval/ and sim/.
sys.path.insert(0, str(REPO_ROOT))

from eval.cases import signal_lead  # noqa: E402
from sim.fleet import DEFAULT_CLUSTERS, Cluster, build_fleet  # noqa: E402
from sim.recipes import CLARITIES, SHAPES, make_incident, night_mix  # noqa: E402
from sim.schedule import COOLDOWN_SECONDS, Scheduler  # noqa: E402

DEFAULT_SEED = 20261216
# nthlayer-common's BUILT_IN_MODEL without its provider; a test keeps the two
# equal. Not imported: nthlayer_common must load after NTHLAYER_MODEL is set.
# eval/models.yaml says which later models refuse the pipeline's calls.
DEFAULT_MODEL = "claude-sonnet-5"
DEFAULT_OUT = REPO_ROOT / "sim-output"
MODELS_FILE = REPO_ROOT / "eval" / "models.yaml"
RUN_DEFAULTS: dict[str, Any] = {
    "incidents": 300, "hours": 8.0, "max_usd": 40.0, "max_tokens": None, "leave_open": 5,
    "seed": DEFAULT_SEED, "clusters": DEFAULT_CLUSTERS, "model": DEFAULT_MODEL}
# Never set for a night: its incidents are not real, so nobody is to be told of
# them, and its core is open, so it is sent no token.
NOT_FOR_A_NIGHT = ("SLACK_WEBHOOK_URL", "SLACK_CHANNEL_ID", "NTFY_SERVER_URL", "NTFY_AUTH_TOKEN",
                   "NTHLAYER_CORE_TOKEN")
PLAN_PREVIEW = 10


class PreviewRow(NamedTuple):
    """One of the first incidents, run back to back."""
    n: int
    cluster: str
    shape: str
    clarity: str
    scored: str


@dataclass(frozen=True)
class Plan:
    """What ``plan`` prints, as data: the fleet, the ceiling, the exact mix
    and the first incidents' clusters."""
    fleet: list[Cluster]
    ceiling: int
    counts: dict[tuple[str, str], int]
    preview: list[PreviewRow]


def build_plan(seed: int, incidents: int, hours: float, clusters: int) -> Plan:
    fleet = build_fleet(seed, clusters)
    by_name = {c.name: c for c in fleet}
    scheduler = Scheduler(list(by_name))
    mix = night_mix(incidents, seed)
    # The first incidents back to back (zero duration): which cluster each takes.
    preview = []
    now = 0.0
    for n, (shape, clarity) in enumerate(mix[:PLAN_PREVIEW]):
        name = scheduler.next_cluster()
        incident = make_incident(n, seed, by_name[name], shape, clarity)
        now = scheduler.start_time(name, now, lead=signal_lead(incident.case))
        scheduler.record(name, now)
        preview.append(PreviewRow(n, name, shape, clarity,
                                  incident.case.answer_key["scored_service"]))
    return Plan(fleet=fleet, ceiling=scheduler.ceiling(hours), counts=dict(Counter(mix)),
                preview=preview)


def table_rows(plan: Plan) -> list[tuple[str, list[int]]]:
    """The mix table ``plan`` prints: per shape, its count per clarity."""
    return [(shape, [plan.counts.get((shape, c), 0) for c in CLARITIES]) for shape in SHAPES]


def _plan(args: argparse.Namespace) -> int:
    plan = build_plan(args.seed, args.incidents, args.hours, args.clusters)
    print(f"Night Shift plan: seed {args.seed}, {args.incidents} incidents, {args.hours:g} h")
    print(f"Fleet: {len(plan.fleet)} clusters, {sum(len(c.services) for c in plan.fleet)} services; "
          f"cooldown {COOLDOWN_SECONDS} s per cluster")
    fits = "fits" if args.incidents <= plan.ceiling else "does NOT fit; the run stops at --hours"
    print(f"Ceiling: {plan.ceiling} incidents in {args.hours:g} h ({fits})")
    print()
    print(f"{'shape':<20}" + "".join(f"{c:>11}" for c in CLARITIES) + f"{'total':>8}")
    for shape, row in table_rows(plan):
        print(f"{shape:<20}" + "".join(f"{n:>11}" for n in row) + f"{sum(row):>8}")
    print()
    for n, name, shape, clarity, scored in plan.preview:
        print(f"#{n:<4} {name:<12} {shape:<18} {clarity:<10} scored {scored}")
    return 0


class Refused(Exception):
    """The command stops before it does anything."""


# -- run --------------------------------------------------------------------------

def run_settings(options: Mapping[str, Any], env: Mapping[str, str], models: Mapping[str, Any]) -> dict:
    """``Settings``' fields for a new night, or ``Refused``."""
    if options["incidents"] < 1:
        raise Refused("--incidents must be at least 1")
    if not options["hours"] > 0:
        raise Refused("--hours must be positive")
    if not options["max_usd"] > 0:
        raise Refused("--max-usd must be positive")
    if options["max_tokens"] is not None and options["max_tokens"] < 1:
        raise Refused("--max-tokens must be at least 1")
    if options["leave_open"] < 0:
        raise Refused("--leave-open must not be negative")
    try:
        build_fleet(options["seed"], options["clusters"])
    except ValueError as exc:
        raise Refused(str(exc)) from exc
    model = options["model"]
    entry = models.get(model)
    if not isinstance(entry, dict):
        raise Refused(f"model {model!r} is not in {MODELS_FILE.name}; add it (with its source) "
                      "before running")
    price = entry.get("price")
    if price is not None and not (isinstance(price, dict) and all(
            isinstance(price.get(k), (int, float)) and price[k] > 0 for k in ("input", "output"))):
        raise Refused(f"the price of {model} in {MODELS_FILE.name} needs an input and an output "
                      "above 0, in US dollars per million tokens")
    stub = is_stub(env)
    if not stub and price is None and options["max_tokens"] is None:
        raise Refused(f"{model} has no price in {MODELS_FILE.name}, so --max-usd cannot stop the "
                      "run: give --max-tokens")
    return {**options, "stub": stub, "price": price}


def check_environment(env: Mapping[str, str], stub: bool, model: str) -> None:
    """Refuse a night that could act, or one whose model calls cannot work or
    cannot be counted."""
    if env.get("RESPOND_APPROVED_ACTIONS", "").strip().lower() in ("1", "true", "yes", "on"):
        raise Refused("RESPOND_APPROVED_ACTIONS is on: respond would run the actions the simulator "
                      "approves. Unset it")
    if is_stub(env) != stub:
        raise Refused("this run began " + (
            "on the canned stub: set NTHLAYER_LLM_STUB=canned, or it would call a paid model"
            if stub else "with a paid model: unset NTHLAYER_LLM_STUB"))
    if not stub:
        if not model.startswith("claude"):
            raise Refused(f"{model} is not called through Anthropic's client, the one whose calls "
                          "are counted")
        if not env.get("ANTHROPIC_API_KEY"):
            raise Refused("ANTHROPIC_API_KEY is not set")


def is_stub(env: Mapping[str, str]) -> bool:
    """As ``nthlayer_common.llm_stub.is_stub_enabled``, which cannot be imported
    before ``NTHLAYER_MODEL`` is set."""
    return env.get("NTHLAYER_LLM_STUB", "").strip().lower() == "canned"


def find_run(out: Path, run_id: str) -> Path:
    run_dir = out / run_id
    if Path(run_id).name != run_id or not (run_dir / "state.json").is_file():
        raise Refused(f"no run {run_id!r} in {out}")
    return run_dir


@contextmanager
def only_one(run_dir: Path) -> Iterator[None]:
    """Hold the run. The system lets go of it however this process ends, and
    the core it starts does not inherit it."""
    with open(run_dir / "lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise Refused(f"{run_dir.name} is in use by another night_shift.py") from exc
        yield


@contextmanager
def core_for(run_dir: Path) -> Iterator[Any]:
    """This run's core, ready, with one a killed session left stopped first."""
    from sim.core_process import launch, stop_left_over
    from sim.run_loop import read_state, write_state

    state = read_state(run_dir)
    if state["core"] and stop_left_over(run_dir, **state["core"]):
        print(f"Stopped the core an earlier session left running (process {state['core']['pid']})")
    core = launch(run_dir)
    try:
        write_state(run_dir, {**state, "core": {"pid": core.pid, "port": core.port}})
        core.wait_ready()
        yield core
    finally:
        core.stop()
        write_state(run_dir, {**read_state(run_dir), "core": None})


def _run(args: argparse.Namespace) -> int:
    given = {k: v for k, v in vars(args).items() if k in RUN_DEFAULTS}
    out = args.out.resolve()
    if args.resume is not None:
        if given:
            raise Refused("--resume goes on with the run's own settings; it takes no other option")
        run_dir = find_run(out, args.resume)
        with only_one(run_dir):
            return _night(run_dir, None)
    settings = run_settings({**RUN_DEFAULTS, **given}, os.environ,
                            yaml.safe_load(MODELS_FILE.read_text()) or {})
    check_environment(os.environ, settings["stub"], settings["model"])
    run_dir = out / dt.datetime.now(dt.UTC).strftime("night-%Y%m%dT%H%M%SZ")
    try:
        run_dir.mkdir(parents=True)
    except FileExistsError as exc:
        raise Refused(f"{run_dir.name} was started this same second; try again") from exc
    with only_one(run_dir):
        return _night(run_dir, settings)


def _night(run_dir: Path, new: dict | None) -> int:
    """Run the night in ``run_dir``: a ``new`` one, or the one there."""
    # Not with read_state: sim.run_loop imports the ecosystem.
    model = new["model"] if new else json.loads((run_dir / "state.json").read_text())["settings"]["model"]
    # Before any ecosystem import: correlate's summary reads it at import.
    os.environ["NTHLAYER_MODEL"] = model
    for name in NOT_FOR_A_NIGHT:
        os.environ.pop(name, None)
    from nthlayer_common.llm import DEFAULT_MODEL as SUMMARY_MODEL

    from eval.run_eval import versions
    from sim.core_process import HOST, CoreError
    from sim.run_loop import Settings, create_run, read_settings, read_state, write_state

    # Common's client would send a proxy what is for this run's own core.
    direct = ",".join(filter(None, [getproxies_environment().get("no"), HOST]))
    os.environ.update(NO_PROXY=direct, no_proxy=direct)
    if model != SUMMARY_MODEL:
        raise RuntimeError(f"correlate would summarise with {SUMMARY_MODEL}, not {model}")
    running = versions()
    if new:
        create_run(run_dir, Settings(**new), running)
        print(f"Run {run_dir.name}, in {run_dir}")
    else:
        state = read_state(run_dir)
        settings = read_settings(state)
        check_environment(os.environ, settings.stub, settings.model)
        if state["versions"][-1] != running:
            print("The components changed since the run stopped; the report will say so")
            write_state(run_dir, {**state, "versions": [*state["versions"], running]})
    _log_to(run_dir / "workers.log")
    _stop_as_ctrl_c_does()
    try:
        with core_for(run_dir) as core:
            return _drive_night(run_dir, core)
    except CoreError as exc:
        print(f"night_shift: {exc}\nGo on with: {_resume_options(run_dir)}", file=sys.stderr)
        return 1


def _resume_options(run_dir: Path) -> str:
    """What ``run`` takes to go on with this one."""
    out = run_dir.parent
    where = "" if out == DEFAULT_OUT.resolve() else f" --out {shlex.quote(str(out))}"
    return f"--resume {run_dir.name}{where}"


def _stop_as_ctrl_c_does() -> None:
    """A stop from outside, or the terminal closing, ends the command in order,
    core included: core is in its own session, so neither reaches it."""
    stops = [signal.SIGTERM]
    if signal.getsignal(signal.SIGHUP) is not signal.SIG_IGN:  # nohup ignores it
        stops.append(signal.SIGHUP)

    def stop(signum: int, frame: Any) -> None:
        # One stop can come twice, as from uv, which passes on what we got too.
        for one in stops:
            signal.signal(one, signal.SIG_IGN)
        raise KeyboardInterrupt

    for one in stops:
        signal.signal(one, stop)


def _say(line: str) -> None:
    """Print ``line``, and carry on when nobody can read it: ``tee`` dies of the
    Ctrl-C that stops a night, and the report is still to be written."""
    try:
        print(line, flush=True)
    except OSError:
        # What is still in the buffer would fail again, at exit.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())


def _drive_night(run_dir: Path, core: Any) -> int:
    from nthlayer_common.api_client import CoreAPIClient

    from sim.core_process import CoreError
    from sim.run_loop import NO_MODEL, Night, RunChanged

    async def go() -> str:
        try:
            return await night.run()
        except asyncio.CancelledError:
            _say("Stopping, once the model call in flight has ended")
            raise
        finally:
            await client.close()

    client = CoreAPIClient(base_url=core.url)
    night = Night(run_dir, client, core.alive, say=_say)
    if not night.settings.stub:
        from nthlayer_common import llm_structured

        night.meter.install(llm_structured._get_anthropic_client())
    try:
        stopped_by = asyncio.run(go())
        code = 1 if stopped_by == NO_MODEL else 0
    except KeyboardInterrupt:
        stopped_by, code = "an interrupt", 130
    except (CoreError, RunChanged) as exc:
        stopped_by, code = f"a fault: {exc}", 1
    report = night.write_report(stopped_by)
    _say(f"Stopped by: {stopped_by}. {report['done']} of {night.settings.incidents} incidents done.")
    if stopped_by == NO_MODEL:
        _say(f"Why each call failed: {run_dir / 'workers.log'}")
    _say(f"Report: {run_dir / 'report.md'}")
    if code:
        _say(f"Go on with: {_resume_options(run_dir)}")
    if report["failures"]["foreign_changes"]:
        print("The isolation check FAILED: see the report's Failures", file=sys.stderr)
        code = code or 1
    return code


def _log_to(path: Path) -> None:
    """The workers' logs, and Python's warnings, to a file: the terminal shows
    a line per incident."""
    import structlog

    log = open(path, "a", buffering=1)  # noqa: SIM115 - for the life of the process
    # Structlog's own processors but for the last, which renders for a terminal:
    # in colors, and with every local variable in a traceback.
    plain = structlog.dev.ConsoleRenderer(
        colors=False, exception_formatter=structlog.dev.plain_traceback)
    structlog.configure(logger_factory=structlog.PrintLoggerFactory(file=log),
                        processors=[*structlog.get_config()["processors"][:-1], plain])
    logging.basicConfig(stream=log, level=logging.WARNING)
    logging.captureWarnings(True)


# -- bench ------------------------------------------------------------------------

def _bench(args: argparse.Namespace) -> int:
    from sim.core_process import CoreError

    run_dir = find_run(args.out.resolve(), args.run_id)
    _stop_as_ctrl_c_does()
    try:
        with only_one(run_dir), core_for(run_dir) as core:
            print(f"Core serves {run_dir.name} at {core.url}. In another terminal, from the "
                  "workspace root:\n\n"
                  "    uv run --frozen --directory nthlayer-bench nthlayer-bench \\\n"
                  f"        --core-url {core.url} --operator \"$(id -un)\"\n\n"
                  "Ctrl-C stops it.", flush=True)
            core.process.wait()
            raise CoreError(f"core stopped; see {run_dir / 'core.log'}")
    except KeyboardInterrupt:
        return 0
    except CoreError as exc:
        print(f"night_shift: {exc}", file=sys.stderr)
        return 1


# -- the command line -------------------------------------------------------------

def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="night_shift.py", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    plan = sub.add_parser("plan", help="print the schedule and mix; no calls, no core")
    plan.add_argument("--incidents", type=int, default=RUN_DEFAULTS["incidents"])
    plan.add_argument("--hours", type=float, default=RUN_DEFAULTS["hours"])
    plan.add_argument("--seed", type=int, default=DEFAULT_SEED)
    plan.add_argument("--clusters", type=int, default=DEFAULT_CLUSTERS)

    # Absent unless given, so --resume can refuse them.
    run = sub.add_parser("run", help="run a night, or --resume one",
                         argument_default=argparse.SUPPRESS)
    for name, type_, what in (
            ("incidents", int, "how many to run"),
            ("hours", float, "stop starting incidents after this much running time"),
            ("max-usd", float, "stop once this many US dollars are spent"),
            ("max-tokens", int, "stop once this many tokens are used; needed for a model with no price"),
            ("leave-open", int, "keep the latest of the proposals the simulator could decide for a person"),
            ("seed", int, "the same seed gives the same night"),
            ("clusters", int, "size of the fleet"),
            ("model", str, "a model in eval/models.yaml")):
        run.add_argument(f"--{name}", type=type_,
                         help=f"{what} (default {RUN_DEFAULTS[name.replace('-', '_')]})")
    run.add_argument("--resume", metavar="RUN_ID", default=None,
                     help="go on with a run that was stopped, with its own settings")
    bench = sub.add_parser("bench", help="serve a run's store, and print the Bench's command")
    bench.add_argument("run_id")
    for command in (run, bench):
        command.add_argument("--out", type=Path, default=DEFAULT_OUT,
                             help="where the runs are (default sim-output/)")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            return _run(args)
        if args.command == "bench":
            return _bench(args)
    except Refused as exc:
        parser.error(str(exc))
    except KeyboardInterrupt:  # before the night began, or after its report
        return 130
    if args.incidents < 1:
        parser.error("--incidents must be at least 1")
    if args.hours <= 0:
        parser.error("--hours must be positive")
    try:
        return _plan(args)
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())

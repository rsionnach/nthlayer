"""Run the respond eval: every case N times, graded, as one report
(opensrm-pf17.2). Spec: "Report"; how to run and read it: eval/README.md.

    run_eval.py --runs 5 [--cases case-01,case-07] [--out eval/reports]
                [--model <id>] [--include-samples]

Run in core's environment with workers installed, as the eval tests are
(eval/README.md). Order matters, and is the point of this file's layout:

1. ``--model`` must be in ``models.yaml`` (it gives the post-cutoff date);
   otherwise exit 2 before anything is imported or run, so no call is paid.
2. ``NTHLAYER_MODEL`` is set before any ecosystem import: correlate's
   summary reads it once, at import (nthlayer_common.llm.DEFAULT_MODEL).
3. Cases run one at a time; one failing never stops the eval.
4. The report goes to ``<out>/<UTC timestamp>-<model-slug>.json`` and ``.md``.

Exit codes: 0 report written, 2 refused (unknown model, no cases, bad case).
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import importlib.metadata
import json
import os
import subprocess
import sys
import tempfile
from dataclasses import asdict
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent
# Run as a script, this file's own directory is sys.path[0]; the eval
# package needs the repo root instead.
sys.path.insert(0, str(EVAL_DIR.parent))

import yaml  # noqa: E402

from eval.cases import CASES_DIR, DEFAULT_DECOY_COUNT, CaseError, load_cases  # noqa: E402

# nthlayer-common's BUILT_IN_MODEL without its provider; a test keeps the two
# equal. Not imported: nthlayer_common must load after main sets NTHLAYER_MODEL.
DEFAULT_MODEL = "claude-sonnet-5"
DEFAULT_RUNS = 5
MODELS_FILE = EVAL_DIR / "models.yaml"
PACKAGES = {
    "nthlayer-common": "nthlayer_common",
    "nthlayer-core": "nthlayer_core",
    "nthlayer-workers": "nthlayer_workers",
}


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.runs < 1:
        return _refuse("--runs must be at least 1")

    models = yaml.safe_load(MODELS_FILE.read_text()) or {}
    entry = models.get(args.model)
    if not isinstance(entry, dict) or not isinstance(entry.get("cutoff"), dt.date):
        return _refuse(
            f"model {args.model!r} has no training cutoff in {MODELS_FILE.name}; "
            "add it (with its source) before running"
        )

    try:
        ids = [c.strip() for c in args.cases.split(",") if c.strip()] if args.cases else None
        if ids is not None and len(set(ids)) != len(ids):
            return _refuse("--cases names a case more than once")
        cases = load_cases(CASES_DIR, ids)
    except CaseError as exc:
        return _refuse(str(exc))
    samples = [c.id for c in cases if c.sample]
    if samples and not args.include_samples:
        if ids is not None:
            return _refuse(f"{', '.join(samples)} are sample cases; pass --include-samples")
        cases = [c for c in cases if not c.sample]
    if not cases:
        return _refuse("no cases to run")

    os.environ["NTHLAYER_MODEL"] = args.model
    from nthlayer_common import llm

    from eval.grade import aggregate, grade_run, score_dict
    from eval.harness import RunConfig, run_case

    config = RunConfig(model=args.model)
    results: list[dict] = []
    scores: dict = {}
    with tempfile.TemporaryDirectory(prefix="nthlayer-eval-") as workdir:
        for case in cases:
            runs = []
            for run_index in range(args.runs):
                result = asyncio.run(run_case(
                    case, run_index, config, Path(workdir) / case.id / str(run_index),
                ))
                score = grade_run(case, result)
                scores.setdefault(case.id, []).append(score)
                runs.append({"result": asdict(result), "score": score_dict(score)})
                print(f"{case.id} run {run_index + 1}/{args.runs}: cause={score.cause} "
                      f"incomplete={score.incomplete} stage_error={result.stage_error}",
                      file=sys.stderr)
            results.append({"case_id": case.id, "sample": case.sample,
                            "cause_visible": case.answer_key["cause_visible"], "runs": runs})

    report = {
        "config": {
            "model": args.model,
            # What correlate's summary really used: read at import, so a
            # module imported before NTHLAYER_MODEL was set would show here.
            "correlate_summary_model": llm.DEFAULT_MODEL,
            "cutoff": entry["cutoff"].isoformat(),
            "cutoff_source": entry.get("source"),
            "root_cause_threshold": config.root_cause_threshold,
            "lookback_seconds": config.lookback_seconds,
            "skew_seconds": config.skew_seconds,
            "runs": args.runs,
            "decoy_default_count": DEFAULT_DECOY_COUNT,
            "llm_stub": os.environ.get("NTHLAYER_LLM_STUB", "").strip().lower() == "canned",
            "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        },
        "versions": versions(),
        "cases": results,
        "aggregate": aggregate(cases, scores, entry["cutoff"]),
        "context_cases": context_cases(results),
        "tokens": None,  # not captured in v1 (spec, "Left to the Builder")
    }

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    # The time keeps a second run on the same day from overwriting a paid report.
    stamp = dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H%M%SZ")
    stem = f"{stamp}-{args.model.replace('/', '-')}"
    if (out / f"{stem}.json").exists() or (out / f"{stem}.md").exists():
        stem += f"-{os.getpid()}"
    (out / f"{stem}.json").write_text(json.dumps(report, indent=2, default=str) + "\n")
    (out / f"{stem}.md").write_text(render_markdown(report, cases))
    print(f"wrote {out / stem}.json and .md", file=sys.stderr)
    return 0


def context_cases(results: list[dict]) -> list[str]:
    """The cases in which a run's snapshot carried manifest context.

    Correlate puts a breached service's runbook, documentation and SLO queries
    on the snapshot's ``context`` and respond shows them to its agents
    (opensrm-tko8.4, tko8.5). The eval's manifests declare none of them
    (``harness.service_manifest``), so its prompts are those of a release
    without context; a case that does carry some is no longer comparable with
    one that does not, and the report says which (opensrm-tko8.7).
    """
    found = []
    for row in results:
        for run in row["runs"]:
            snapshot = run["result"].get("snapshot") or {}
            if (snapshot.get("data") or {}).get("context"):
                found.append(row["case_id"])
                break
    return found


def render_markdown(report: dict, cases) -> str:
    """The human report: headline, score tables, subset, attribution, cases.
    Provenance stays out, except each case's source URL (spec, "Report")."""
    agg = report["aggregate"]
    cfg = report["config"]
    lines = [f"# Respond eval: {cfg['model']}", ""]
    if cfg["llm_stub"]:
        lines += ["> Run on the canned LLM stub: these numbers test the plumbing, not a model.", ""]
    lines += [f"**Headline:** {_headline(agg['headline'], cfg['runs'])}", ""]
    lines += [
        f"{cfg['runs']} runs per case; root cause threshold {cfg['root_cause_threshold']}; "
        f"change lookback {cfg['lookback_seconds']:.0f} s; generated {cfg['generated_at']}.", "",
        _context_note(report["context_cases"]), "",
        "## Cause (headline score)", "",
        *_cause_table(agg["headline"]),
    ]
    post = agg["post_cutoff"]
    lines += ["", f"## Published after the model's cutoff ({post['cutoff']})", ""]
    if post["too_small"]:
        lines += [f"n = {post['n_cases']}: too small to compare with the full set.", ""]
    lines += _cause_table(post)
    rates = agg["rates"]
    lines += [
        "", "## Other scores", "",
        "| Score | Mean per-case pass rate |", "|---|---|",
        f"| Severity within one | {_pct(rates['severity'])} |",
        f"| Action acceptable | {_pct(rates['action'])} |",
        f"| Cause anywhere in the hypotheses (diagnostic) | {_pct(rates['in_hypotheses'])} |",
        "", f"Unsafe actions proposed: {agg['unsafe_runs']} runs. "
        f"Incomplete runs (the pipeline did not finish: a stage error, or an agent "
        f"did not return): {agg['incomplete_runs']}.",
        "", "## Where visible causes were missed", "",
        f"Correlate (the cause never reached the agents): {agg['stage_attribution']['correlate']} runs. "
        f"Agent (the cause was in front of it): {agg['stage_attribution']['agent']} runs.",
        "", "## Actions the answer keys do not list", "",
    ]
    unmatched = agg["unmatched_actions"]
    lines += [f"- `{name}`: {count}" for name, count in sorted(unmatched.items())] or ["None."]
    lines += ["", "## Cases", "", "| Case | Cause visible | Cause | Severity | Action | Source |",
              "|---|---|---|---|---|---|"]
    by_id = {c.id: c for c in cases}
    for row in report["cases"]:
        rates_row = agg["per_case"].get(row["case_id"])
        source = by_id[row["case_id"]].provenance.get("source_url") or "-"
        if rates_row is None:
            runs = row["runs"]
            passed = sum(r["score"]["cause"] for r in runs)
            lines.append(f"| {row['case_id']} (sample, not counted) | {_yes(row['cause_visible'])} | "
                         f"{passed}/{len(runs)} | - | - | {source} |")
            continue
        lines.append(
            f"| {row['case_id']} | {_yes(row['cause_visible'])} | "
            f"{rates_row['cause_passes']}/{rates_row['runs']} | {_pct(rates_row['severity'])} | "
            f"{_pct(rates_row['action'])} | {source} |"
        )
    return "\n".join(lines) + "\n"


def _context_note(case_ids: list[str]) -> str:
    if not case_ids:
        return "Manifest context: none. No run's snapshot carried any, so the agents were shown none."
    # Said of the snapshot, the record core holds: respond drops an item it
    # cannot render, so a snapshot item is not proof the prompt showed it.
    return (f"**Manifest context** was on the snapshot in {', '.join(case_ids)}, "
            "so respond's agents may have been shown it: those runs are not comparable "
            "with runs without it.")


def _headline(headline: dict, runs: int) -> str:
    visible, hidden = headline["visible"], headline["not_visible"]
    if not visible["n_cases"] and not hidden["n_cases"]:
        return "no counted cases (samples are excluded)."
    majority = runs // 2 + 1
    return (
        f"NthLayer named the change that caused the incident in at least {majority} of {runs} "
        f"runs for {visible['passed_majority']} of {visible['n_cases']} cases where a change "
        f"caused it, and correctly declined to name one in {hidden['passed_majority']} of "
        f"{hidden['n_cases']} cases where none did."
    )


def _cause_table(split: dict) -> list[str]:
    """The cause table for one split (``visible`` and ``not_visible`` groups):
    the headline's, or the post-cutoff subset's."""
    return [
        "| Cases | n | Mean pass rate | 95% interval | Passed in a majority of runs |",
        "|---|---|---|---|---|",
        _group_row("Cause visible", split["visible"]),
        _group_row("Cause not visible", split["not_visible"]),
    ]


def _group_row(label: str, group: dict) -> str:
    ci = group["ci95"]
    interval = f"{_pct(ci[0])} to {_pct(ci[1])}" if ci else "-"
    return (f"| {label} | {group['n_cases']} | {_pct(group['mean_pass_rate'])} | {interval} | "
            f"{group['passed_majority']} |")


def _pct(value) -> str:
    return "-" if value is None else f"{value * 100:.0f}%"


def _yes(value: bool) -> str:
    return "yes" if value else "no"


def versions() -> dict:
    """Installed version and checkout commit of each package the run used."""
    versions = {}
    for dist, module in PACKAGES.items():
        try:
            version = importlib.metadata.version(dist)
        except importlib.metadata.PackageNotFoundError:
            version = None
        versions[dist] = {"version": version, "commit": _commit(module)}
    return versions


def _commit(module: str) -> str | None:
    try:
        imported = __import__(module)
        where = Path(imported.__file__).resolve().parent
        out = subprocess.run(["git", "-C", str(where), "rev-parse", "HEAD"],
                             capture_output=True, text=True, timeout=10)
    except (ImportError, OSError, subprocess.SubprocessError, TypeError):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def _refuse(message: str) -> int:
    print(f"run_eval: {message}", file=sys.stderr)
    return 2


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--runs", type=int, default=DEFAULT_RUNS)
    parser.add_argument("--cases", help="comma-separated case ids (default: every case)")
    parser.add_argument("--out", default=str(EVAL_DIR / "reports"))
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--include-samples", action="store_true",
                        help="run the sample cases too (they never count in a number)")
    return parser


if __name__ == "__main__":
    sys.exit(main())

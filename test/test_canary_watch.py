"""Tests for scripts/canary_watch.py (opensrm-nzs2.10).

Sources for every input and expected value, never the script:

- The decision, docs/superpowers/decisions/canary-alerting-and-floor-script.md
  (opensrm-nzs2.8, nzs2.9): read the latest run of ``common-main-canary.yml``
  in each consumer (core, workers, bench, override-adapter, generate); red when
  it failed or when no run finished in the last 48 hours; a consumer whose
  workflow is named otherwise counts as missing; one open issue in the front
  door with a fixed title, edited on each red run, closed on green; every
  consumer's ``scripts/common_floor_tag.py`` on main byte-identical to core's.
- GitHub's REST shapes, as read with ``gh api`` on 2026-12-23:
  ``GET /repos/{o}/{r}/actions/workflows/{file}/runs`` gives
  ``{"total_count", "workflow_runs": [{"status", "conclusion", "created_at",
  "updated_at", "event", "head_branch", "html_url", ...}]}``, newest first
  (core's then: completed / success / updated 2026-12-23T13:41:16Z);
  ``GET /repos/{o}/{r}/git/trees/main?recursive=1`` gives ``{"sha", "tree":
  [{"path", "type": "blob"|"tree", "sha"}], "truncated"}``, a blob's ``sha``
  being its git blob id, equal exactly when the bytes are equal (core's
  floor script then: 7785c87245d5...); ``GET /repos/{o}/{r}/issues`` lists
  pull requests too, each carrying a ``pull_request`` key, and ``--paginate
  --slurp`` wraps the pages in an outer list.
- A run's ``conclusion`` values, from the REST docs for workflow runs:
  success, failure, neutral, cancelled, skipped, timed_out, action_required,
  startup_failure, stale; only ``success`` is green here.

Run: uv run --no-project --with pytest --with pyyaml pytest -q test/test_canary_watch.py
"""

from __future__ import annotations

import importlib.util
import json
import os
import stat
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "scripts" / "canary_watch.py"
_spec = importlib.util.spec_from_file_location("canary_watch", SCRIPT)
assert _spec is not None and _spec.loader is not None, SCRIPT
cw = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cw)

NOW = datetime(2026, 12, 23, 20, 0, tzinfo=timezone.utc)  # noqa: UP017 (3.9)
CONSUMERS = ["nthlayer-core", "nthlayer-workers", "nthlayer-bench",
             "nthlayer-override-adapter", "nthlayer-generate"]
CANARY = ".github/workflows/common-main-canary.yml"
FLOOR = "scripts/common_floor_tag.py"
LOCK = ".github/workflows/lock-refresh.yml"
# The consumers with lock-refresh.yml on main: core since nthlayer-core#116,
# generate since nthlayer-generate#229, workers since nthlayer-workers#182.
HAVE_LOCK_REFRESH = ["nthlayer-core", "nthlayer-bench", "nthlayer-generate",
                     "nthlayer-workers"]
CORE_SHA = "7785c87245d56ee35537bb1b21515c7d74e00809"
TITLE = "Consumer canary red or stale (canary-watch)"


def _stamp(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _tree(files: dict, truncated=False) -> dict:
    entries = [{"path": "scripts", "type": "tree", "sha": "d" * 40}]
    entries += [{"path": p, "type": "blob", "sha": s} for p, s in files.items()]
    return {"sha": "e" * 40, "tree": entries, "truncated": truncated}


def _runs(*runs) -> dict:
    return {"total_count": len(runs), "workflow_runs": list(runs)}


def _run(conclusion="success", finished=NOW - timedelta(hours=1)) -> dict:
    return {"status": "completed", "conclusion": conclusion, "event": "schedule",
            "head_branch": "main", "created_at": _stamp(finished - timedelta(minutes=1)),
            "updated_at": _stamp(finished), "html_url": "https://github.com/x/y/actions/runs/1"}


def _trees(**changed) -> dict:
    """Every consumer set up: the canary and the floor script everywhere, the
    lock refresh in HAVE_LOCK_REFRESH only, as on 2027-01-01 (when
    override-adapter had none of the three yet, opensrm-nzs2.5). ``changed``
    replaces one's files."""
    base = {CANARY: "c" * 40, FLOOR: CORE_SHA}
    trees = {r: _tree(base) for r in CONSUMERS}
    for repo in HAVE_LOCK_REFRESH:
        trees[repo] = _tree({**base, LOCK: "b" * 40})
    trees.update({f"nthlayer-{k}": _tree(v) for k, v in changed.items()})
    return trees


class FakeGh:
    """Answers ``gh`` from per-repo trees and runs; records writes."""

    def __init__(self, trees=None, runs=None, issues=None, fail=(), locks=None):
        self.trees = trees or _trees()
        self.runs = runs or {r: _runs(_run()) for r in CONSUMERS}
        self.locks = {**{r: _runs(_run()) for r in CONSUMERS}, **(locks or {})}
        self.issues = issues if issues is not None else []
        self.fail = set(fail)
        self.writes = []
        self.paths = []

    def __call__(self, args, payload=None):
        path = args[-1]
        self.paths.append(path)
        for bad in self.fail:
            if bad in path:
                raise cw.ReadFailed(f"gh api {path}: HTTP 502")
        if "-X" in args:
            self.writes.append((args[args.index("-X") + 1], path, payload))
            return {"number": 77}
        if "/git/trees/main" in path:
            return self.trees[path.split("/")[2]]
        if "/actions/workflows/lock-refresh.yml/" in path:
            return self.locks[path.split("/")[2]]
        if "/actions/workflows/" in path:
            return self.runs[path.split("/")[2]]
        if "/issues" in path:
            return [self.issues]
        raise AssertionError(f"unexpected gh call {args}")


@pytest.fixture
def fake(monkeypatch):
    def install(**kw):
        g = FakeGh(**kw)
        monkeypatch.setattr(cw, "gh", g)
        return g
    return install


def _rows(rows):
    return {r.repo: r for r in rows}


def test_the_watched_consumers_are_the_five_the_decision_names():
    assert list(cw.CONSUMERS) == CONSUMERS
    assert cw.REFERENCE == "nthlayer-core"
    assert cw.CANARY == CANARY and cw.FLOOR_SCRIPT == FLOOR


def test_all_green(fake, capsys):
    g = fake()
    assert cw.main(["--now", _stamp(NOW)]) == 0
    out = capsys.readouterr().out
    assert "**All green.**" in out
    assert not any(r.red for r in cw.watch(NOW)), cw.watch(NOW)
    assert g.writes == []


def test_the_runs_query_asks_for_the_newest_completed_run_on_main(fake):
    g = fake()
    cw.watch(NOW)
    queries = [p for p in g.paths if "/actions/workflows/" in p]
    asked = [(r, "common-main-canary.yml") for r in CONSUMERS]
    asked += [(r, "lock-refresh.yml") for r in HAVE_LOCK_REFRESH]
    assert sorted(q.split("?")[0] for q in queries) == sorted(
        f"repos/rsionnach/{r}/actions/workflows/{w}/runs" for r, w in asked)
    for q in queries:
        assert {"branch=main", "status=completed", "per_page=1"} <= set(q.split("?")[1].split("&"))


@pytest.mark.parametrize("conclusion", ["failure", "cancelled", "timed_out",
                                        "startup_failure", "action_required", "skipped",
                                        "neutral", "stale"])
def test_a_canary_that_did_not_succeed_is_red(fake, conclusion):
    runs = {r: _runs(_run()) for r in CONSUMERS}
    runs["nthlayer-bench"] = _runs(_run(conclusion))
    fake(runs=runs)
    rows = _rows(cw.watch(NOW))
    green, detail = rows["nthlayer-bench"].canary_ok, rows["nthlayer-bench"].canary
    assert green is False and detail.startswith(conclusion), detail
    assert all(rows[r].canary_ok for r in CONSUMERS if r != "nthlayer-bench")


@pytest.mark.parametrize("hours,green", [(47, True), (48, True), (48.01, False), (240, False)])
def test_a_success_older_than_48_hours_is_stale(fake, hours, green):
    runs = {r: _runs(_run()) for r in CONSUMERS}
    runs["nthlayer-workers"] = _runs(_run(finished=NOW - timedelta(hours=hours)))
    fake(runs=runs)
    row = _rows(cw.watch(NOW))["nthlayer-workers"]
    got, detail = row.canary_ok, row.canary
    assert got is green, detail
    assert detail.startswith("stale") is (not green), detail


def test_no_completed_run_is_red(fake):
    runs = {r: _runs(_run()) for r in CONSUMERS}
    runs["nthlayer-generate"] = _runs()
    fake(runs=runs)
    row = _rows(cw.watch(NOW))["nthlayer-generate"]
    got, detail = row.canary_ok, row.canary
    assert got is False and "no completed run" in detail


def test_a_canary_named_otherwise_counts_as_missing(fake):
    trees = _trees()
    trees["nthlayer-override-adapter"] = _tree(
        {".github/workflows/common-canary.yml": "c" * 40, FLOOR: CORE_SHA})
    g = fake(trees=trees)
    row = _rows(cw.watch(NOW))["nthlayer-override-adapter"]
    got, detail = row.canary_ok, row.canary
    assert got is False and detail.startswith("missing"), detail
    assert not any("nthlayer-override-adapter/actions" in p for p in g.paths)


def test_a_floor_script_that_differs_from_cores_is_red(fake):
    trees = _trees()
    trees["nthlayer-bench"] = _tree({CANARY: "c" * 40, FLOOR: "f" * 40})
    fake(trees=trees)
    rows = _rows(cw.watch(NOW))
    assert rows["nthlayer-bench"].floor_ok is False and "differs" in rows["nthlayer-bench"].floor
    assert rows["nthlayer-bench"].canary_ok is True
    assert all(rows[r].floor_ok for r in CONSUMERS if r != "nthlayer-bench")


def test_a_missing_floor_script_is_red(fake):
    trees = _trees()
    trees["nthlayer-workers"] = _tree({CANARY: "c" * 40, "scripts/common_floor.py": CORE_SHA})
    fake(trees=trees)
    row = _rows(cw.watch(NOW))["nthlayer-workers"]
    got, detail = row.floor_ok, row.floor
    assert got is False and detail.startswith("missing"), detail


def test_without_cores_script_no_consumer_is_judged_identical(fake):
    trees = _trees()
    trees["nthlayer-core"] = _tree({CANARY: "c" * 40})
    fake(trees=trees)
    rows = _rows(cw.watch(NOW))
    assert all(rows[r].floor_ok is False and rows[r].floor.startswith("no reference") for r in CONSUMERS)


def test_a_truncated_tree_is_a_failed_read_not_a_missing_file(fake):
    trees = _trees()
    trees["nthlayer-generate"] = _tree({}, truncated=True)
    fake(trees=trees)
    row = _rows(cw.watch(NOW))["nthlayer-generate"]
    assert row.canary_ok is False and row.canary.startswith("could not read") and "truncated" in row.canary
    assert row.floor_ok is False


def test_a_failed_read_is_red_and_the_others_still_judged(fake, capsys):
    fake(fail={"nthlayer-workers/git/trees"})
    rows = _rows(cw.watch(NOW))
    assert rows["nthlayer-workers"].canary_ok is False and rows["nthlayer-workers"].canary.startswith("could not read")
    assert all(rows[r].canary_ok and rows[r].floor_ok for r in CONSUMERS if r != "nthlayer-workers")
    assert cw.main(["--now", _stamp(NOW)]) == 2
    assert "**Red:** nthlayer-workers." in capsys.readouterr().out


def test_a_failed_runs_read_is_red(fake):
    fake(fail={"nthlayer-bench/actions"})
    row = _rows(cw.watch(NOW))["nthlayer-bench"]
    assert row.canary_ok is False and row.canary.startswith("could not read")
    assert row.floor_ok is True


def _floor_only_red(fake, **kw):
    trees = _trees()
    trees["nthlayer-bench"] = _tree({CANARY: "c" * 40, FLOOR: "f" * 40})
    return fake(trees=trees, **kw)


def test_a_floor_only_red_is_named_in_the_report(fake):
    _floor_only_red(fake)
    assert "**Red:** nthlayer-bench." in cw.report(cw.watch(NOW), NOW)


def test_a_floor_only_red_fails_the_run_and_keeps_the_issue_open(fake):
    g = _floor_only_red(fake, issues=[_issue(9)])
    assert cw.main(["--issue", "--now", _stamp(NOW)]) == 2
    assert g.writes == [("PATCH", "repos/rsionnach/nthlayer/issues/9", g.writes[0][2])]
    assert "state" not in g.writes[0][2] and "nthlayer-bench" in g.writes[0][2]["body"]


def test_report_lists_every_consumer_and_the_red_ones(fake):
    runs = {r: _runs(_run()) for r in CONSUMERS}
    runs["nthlayer-core"] = _runs(_run("failure"))
    fake(runs=runs)
    text = cw.report(cw.watch(NOW), NOW)
    table = [line for line in text.splitlines() if line.startswith("| nthlayer-")]
    assert [line.split(" | ")[0][2:] for line in table] == CONSUMERS
    assert "**Red:** nthlayer-core." in text


def test_a_consumer_waiting_for_its_lock_refresh_is_not_red(fake):
    fake()
    rows = _rows(cw.watch(NOW))
    waiting = [r for r in CONSUMERS if r not in HAVE_LOCK_REFRESH]
    assert [(rows[r].lock_ok, rows[r].lock) for r in waiting] == [(True, "not set up yet")]
    for repo in HAVE_LOCK_REFRESH:
        assert rows[repo].lock_ok and rows[repo].lock.startswith("success")


@pytest.mark.parametrize("consumer", ["bench", "core", "generate", "workers"])
def test_a_removed_lock_refresh_is_red(fake, consumer):
    g = fake(trees=_trees(**{consumer: {CANARY: "c" * 40, FLOOR: CORE_SHA}}))
    row = _rows(cw.watch(NOW))[f"nthlayer-{consumer}"]
    assert row.red and not row.lock_ok and row.lock == f"missing: no {LOCK} on main"
    assert not any(f"nthlayer-{consumer}/" in p and "lock-refresh.yml" in p for p in g.paths)
    other = next(r for r in HAVE_LOCK_REFRESH if r != f"nthlayer-{consumer}")
    assert any(f"{other}/" in p and "lock-refresh.yml" in p for p in g.paths)


def test_a_consumer_that_adds_the_workflow_is_watched_at_once(fake):
    added = "nthlayer-override-adapter"
    assert added not in cw.LOCK_REFRESHERS
    fake(trees=_trees(**{"override-adapter": {CANARY: "c" * 40, FLOOR: CORE_SHA, LOCK: "b" * 40}}),
         locks={added: _runs(_run("failure"))})
    row = _rows(cw.watch(NOW))[added]
    assert row.lock_ok is False and row.lock.startswith("failure")
    assert row.canary_ok is True


@pytest.mark.parametrize("runs,detail", [
    (_runs(_run("failure")), "failure"), (_runs(_run("cancelled")), "cancelled"),
    (_runs(), "no completed run"),
])
def test_a_failed_or_missing_lock_refresh_run_is_red(fake, capsys, runs, detail):
    fake(locks={"nthlayer-bench": runs})
    row = _rows(cw.watch(NOW))["nthlayer-bench"]
    assert row.lock_ok is False and row.lock.startswith(detail), row.lock
    assert row.canary_ok and row.floor_ok
    assert cw.main(["--now", _stamp(NOW)]) == 2
    out = capsys.readouterr().out
    assert "**Red:** nthlayer-bench." in out
    line = next(ln for ln in out.splitlines() if ln.startswith("| nthlayer-bench"))
    assert line.split(" | ")[3].startswith(f"RED: {detail}"), line


@pytest.mark.parametrize("hours,green", [(49, True), (192, True), (192.01, False)])
def test_a_lock_refresh_goes_stale_after_8_days(fake, hours, green):
    fake(locks={"nthlayer-bench": _runs(_run(finished=NOW - timedelta(hours=hours)))})
    row = _rows(cw.watch(NOW))["nthlayer-bench"]
    assert row.lock_ok is green and row.lock.startswith("stale") is (not green), row.lock


def test_each_column_shows_its_own_verdict_and_detail(fake):
    fake(trees=_trees(bench={CANARY: "c" * 40, FLOOR: "f" * 40, LOCK: "b" * 40}),
         runs={**{r: _runs(_run()) for r in CONSUMERS}, "nthlayer-bench": _runs(_run("cancelled"))},
         locks={"nthlayer-bench": _runs(_run("failure"))})
    text = cw.report(cw.watch(NOW), NOW)
    rows = [ln.strip("| ").split(" | ") for ln in text.splitlines() if ln.startswith("|")]
    assert rows[0] == ["consumer", "canary", "floor script", "lock refresh"]
    assert rows[1] == ["---|---|---|---"]
    bench = next(r for r in rows if r[0] == "nthlayer-bench")
    assert [c.split()[:2] for c in bench[1:]] == [
        ["RED:", "cancelled"], ["RED:", "differs"], ["RED:", "failure"]], bench
    waiting = next(r for r in rows if r[0] == "nthlayer-override-adapter")
    assert [c.split()[:2] for c in waiting[1:]] == [
        ["ok:", "success"], ["ok:", "identical"], ["ok:", "not"]], waiting


def test_an_unreadable_reference_fails_every_floor_script_and_no_canary(fake):
    fake(fail={"nthlayer-core/git/trees"})
    rows = _rows(cw.watch(NOW))
    assert not any(rows[r].floor_ok for r in CONSUMERS)
    assert all(rows[r].canary_ok for r in CONSUMERS if r != "nthlayer-core")


def test_a_failed_lock_refresh_read_is_red(fake):
    fake(fail={"nthlayer-bench/actions/workflows/lock-refresh.yml"})
    row = _rows(cw.watch(NOW))["nthlayer-bench"]
    assert row.lock_ok is False and row.lock.startswith("could not read")
    assert row.canary_ok is True


def test_an_unreadable_tree_reds_the_lock_refresh_too(fake):
    fake(fail={"nthlayer-workers/git/trees"})
    row = _rows(cw.watch(NOW))["nthlayer-workers"]
    assert (row.canary_ok, row.floor_ok, row.lock_ok) == (False, False, False)


def _issue(number, title=TITLE, pr=False):
    issue = {"number": number, "title": title, "state": "open"}
    if pr:
        issue["pull_request"] = {"url": "https://api.github.com/x"}
    return issue


def test_red_with_no_issue_opens_one(fake):
    g = fake(issues=[_issue(5, "something else")])
    assert cw.sync_issue(True, "body") == "opened #77"
    assert g.writes == [("POST", "repos/rsionnach/nthlayer/issues", {"title": TITLE, "body": "body"})]


def test_red_with_an_open_issue_updates_it(fake):
    g = fake(issues=[_issue(9)])
    assert cw.sync_issue(True, "new body") == "updated #9"
    assert g.writes == [("PATCH", "repos/rsionnach/nthlayer/issues/9", {"body": "new body"})]


def test_green_closes_the_open_issue(fake):
    g = fake(issues=[_issue(9)])
    assert cw.sync_issue(False, "green") == "closed #9"
    assert g.writes == [("PATCH", "repos/rsionnach/nthlayer/issues/9",
                         {"body": "green", "state": "closed", "state_reason": "completed"})]


def test_green_with_no_issue_writes_nothing(fake):
    g = fake(issues=[])
    assert cw.sync_issue(False, "green") == "no issue open"
    assert g.writes == []


def test_a_pull_request_with_the_title_is_not_the_issue(fake):
    g = fake(issues=[_issue(3, pr=True)])
    assert cw.sync_issue(True, "b") == "opened #77"
    assert g.writes[0][0] == "POST"


def test_issues_are_read_across_pages(fake, monkeypatch):
    g = fake()
    pages = [[_issue(1, "a"), _issue(2, "b")], [_issue(12)]]
    real = g.__call__

    def paged(args, payload=None):
        if "/issues?" in args[-1]:
            assert args[:2] == ["--paginate", "--slurp"], args
            return pages
        return real(args, payload)
    monkeypatch.setattr(cw, "gh", paged)
    assert cw.open_issue()["number"] == 12


def test_main_with_issue_syncs_and_reports_red(fake, capsys):
    runs = {r: _runs(_run()) for r in CONSUMERS}
    runs["nthlayer-core"] = _runs(_run("failure"))
    g = fake(runs=runs, issues=[])
    assert cw.main(["--issue", "--now", _stamp(NOW)]) == 2
    assert "issue: opened #77" in capsys.readouterr().out
    method, path, payload = g.writes[0]
    assert method == "POST" and payload["title"] == TITLE and "nthlayer-core" in payload["body"]


def test_main_without_issue_writes_nothing_even_when_red(fake):
    runs = {r: _runs(_run()) for r in CONSUMERS}
    runs["nthlayer-core"] = _runs(_run("failure"))
    g = fake(runs=runs, issues=[_issue(9)])
    assert cw.main(["--now", _stamp(NOW)]) == 2
    assert g.writes == []


def test_a_failed_issue_write_fails_the_run(fake, capsys):
    fake(fail={"/issues"})
    assert cw.main(["--issue", "--now", _stamp(NOW)]) == 2
    assert "issue not synced" in capsys.readouterr().err


def test_main_appends_the_report_to_the_step_summary(fake, monkeypatch, tmp_path):
    fake()
    summary = tmp_path / "summary.md"
    summary.write_text("earlier\n")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert cw.main(["--now", _stamp(NOW)]) == 0
    text = summary.read_text()
    assert text.startswith("earlier\n") and "**All green.**" in text


@pytest.mark.parametrize("argv", [["--now"], ["--now", "yesterday"],
                                  ["--now", "2026-12-23T20:00:00"], ["--verbose"]])
def test_usage_errors_exit_1(fake, argv):
    g = fake()
    assert cw.main(argv) == 1
    assert g.paths == []


def _fake_gh_bin(tmp_path, exit_code, stdout):
    """A ``gh`` on PATH that records its argv and stdin, then answers."""
    log = tmp_path / "log.json"
    script = tmp_path / "gh"
    script.write_text(
        "#!/usr/bin/env python3\nimport json, sys\n"
        f"json.dump({{'argv': sys.argv[1:], 'stdin': sys.stdin.read()}}, open({str(log)!r}, 'w'))\n"
        f"sys.stdout.write({stdout!r})\nsys.exit({exit_code})\n")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return log


def test_gh_passes_a_payload_on_stdin(tmp_path, monkeypatch):
    log = _fake_gh_bin(tmp_path, 0, '{"number": 4}')
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    assert cw.gh(["-X", "POST", "repos/o/r/issues"], {"title": "t"}) == {"number": 4}
    seen = json.loads(log.read_text())
    assert seen["argv"] == ["api", "-X", "POST", "repos/o/r/issues", "--input", "-"]
    assert json.loads(seen["stdin"]) == {"title": "t"}


def test_gh_output_that_is_not_json_raises_read_failed(tmp_path, monkeypatch):
    _fake_gh_bin(tmp_path, 0, "<html>rate limited</html>")
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    with pytest.raises(cw.ReadFailed):
        cw.gh(["repos/o/r/git/trees/main?recursive=1"])


@pytest.mark.parametrize("answer", [{"message": "Not Found"}, [], {"tree": None}])
def test_an_unexpected_tree_answer_is_a_failed_read(fake, answer):
    trees = _trees()
    trees["nthlayer-bench"] = answer
    fake(trees=trees)
    row = _rows(cw.watch(NOW))["nthlayer-bench"]
    assert row.canary_ok is False and row.canary.startswith("could not read"), row
    assert all(_rows(cw.watch(NOW))[r].canary_ok for r in CONSUMERS if r != "nthlayer-bench")


@pytest.mark.parametrize("answer", [{"message": "Not Found"},
                                    {"workflow_runs": [{"conclusion": "success"}]},
                                    {"workflow_runs": [dict(_run(), updated_at="soon")]}])
def test_an_unexpected_runs_answer_is_a_failed_read(fake, answer):
    runs = {r: _runs(_run()) for r in CONSUMERS}
    runs["nthlayer-generate"] = answer
    fake(runs=runs)
    row = _rows(cw.watch(NOW))["nthlayer-generate"]
    assert row.canary_ok is False and row.canary.startswith("could not read"), row
    assert row.floor_ok is True


def test_the_report_stamps_now_in_utc():
    later = datetime.fromisoformat("2026-12-23T21:00:00+01:00")
    assert "(2026-12-23T20:00Z)" in cw.report([], later)


def _workflow() -> dict:
    """canary-watch.yml, parsed (PyYAML reads the ``on:`` key as True)."""
    import yaml

    return yaml.safe_load((HERE.parent / ".github/workflows/canary-watch.yml").read_text())


def test_the_watch_job_runs_nightly_with_issue_writes_and_one_at_a_time():
    wf = _workflow()
    triggers = wf[True]
    assert triggers["schedule"] and triggers["schedule"][0]["cron"], triggers
    assert "workflow_dispatch" in triggers
    watch = wf["jobs"]["watch"]
    assert watch["if"] == "github.event_name != 'pull_request'"
    assert watch["permissions"]["issues"] == "write"
    assert watch["concurrency"] == {"group": "canary-watch", "cancel-in-progress": False}
    runs = [step["run"] for step in watch["steps"] if "run" in step]
    assert runs == ["python3 scripts/canary_watch.py --issue"], runs


def test_the_watch_starts_after_the_consumers_canaries_finish():
    # The latest finish of a scheduled common-main canary, read with
    # `gh run list -R rsionnach/nthlayer-workers -w common-main-canary.yml
    # --event schedule` on 2026-12-28: 2026-12-25T14:16:32Z (opensrm-34qx).
    # GitHub starts a schedule late, never early, so the cron itself must be
    # past it, or the watch reads the day before's runs.
    latest_finish = 14 * 60 + 17
    (schedule,) = _workflow()[True]["schedule"]
    minute, hour, *days = schedule["cron"].split()
    assert days == ["*", "*", "*"]
    assert int(hour) * 60 + int(minute) > latest_finish


def test_a_pull_request_runs_only_the_tests_and_writes_no_issue():
    wf = _workflow()
    assert set(wf[True]["pull_request"]["paths"]) == {
        "scripts/canary_watch.py", "test/test_canary_watch.py", ".github/workflows/canary-watch.yml"}
    assert set(wf["jobs"]) == {"tests", "watch"}
    tests = wf["jobs"]["tests"]
    assert tests["if"] == "github.event_name == 'pull_request'"
    assert "permissions" not in tests and wf["permissions"] == {"contents": "read"}
    assert not any("canary_watch.py" in step.get("run", "") and "pytest" not in step["run"]
                   for step in tests["steps"])


def test_gh_missing_from_path_raises_read_failed(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(cw.ReadFailed):
        cw.gh(["repos/o/r/git/trees/main?recursive=1"])


@pytest.mark.parametrize("column", ["canary", "floor", "lock"])
def test_a_multi_line_error_stays_in_its_table_row(fake, column):
    fake(fail={"nthlayer-workers/git/trees"})
    rows = cw.watch(NOW)
    rows = [r if r.repo != "nthlayer-workers" else
            r._replace(**{column: "could not read: gh api x:\nHTTP 502\n| bad gateway"})
            for r in rows]
    table = [line for line in cw.report(rows, NOW).splitlines() if line.startswith("|")]
    assert len(table) == 2 + len(CONSUMERS), table
    workers = next(line for line in table if line.startswith("| nthlayer-workers"))
    assert workers.count(" | ") == 3 and "\\| bad gateway" in workers, workers


def test_gh_failure_raises_read_failed(tmp_path, monkeypatch):
    _fake_gh_bin(tmp_path, 1, "")
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    with pytest.raises(cw.ReadFailed):
        cw.gh(["repos/o/r/git/trees/main?recursive=1"])

"""action.yml's run step, executed as GitHub would run it [opensrm-crpf].

The step's script is read from action.yml and run with bash. Its env block is
resolved the way the runner resolves it (``${{ inputs.X }}`` from the inputs
given, defaults from action.yml), and ``nthlayer`` on PATH is a fake that
replays what published nthlayer-generate printed for the same invocation:
test/fixtures/action/<scenario>/, recorded by record.sh from the release the
action pins (fixtures/action/VERSION). The hostile cases are derived from
those recordings by one change each, named in the test.

Outcomes are read from the step's GITHUB_OUTPUT, never from its log text.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
ACTION = REPO / "action.yml"
FIXTURES = REPO / "test" / "fixtures" / "action"
# How the runner executes a step with `shell: bash`: `bash --noprofile --norc
# -eo pipefail {0}` (GitHub Actions docs, "Default shell" / "shell" keyword).
# errexit is on, so the script must turn it off itself.
RUNNER_BASH = ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c"]
EXPR = re.compile(r"\$\{\{\s*inputs\.([a-z0-9-]+)\s*\}\}")

FAKE_NTHLAYER = r'''#!/usr/bin/env python3
"""Replays a recorded nthlayer-generate invocation (test_action.py)."""
import os, shutil, sys
args = sys.argv[1:]
log = os.environ.get("FAKE_ARGV_LOG")
if log:
    with open(log, "a") as f:
        f.write("\0".join(args) + "\n")
cmd = args[0]
key = cmd
if cmd == "plan":
    fmt = args[args.index("--format") + 1]
    key = "plan-" + fmt
base = os.path.join(os.environ["FAKE_FIXTURES"], key)
if not os.path.exists(base + ".code"):
    sys.stderr.write("fake nthlayer: no fixture " + key + "\n")
    sys.exit(99)
code = int(open(base + ".code").read())
if key == "apply" and code == 0:
    # A stand-in for the files a successful apply writes (the pinned generate
    # writes none when the manifest does not load), named per call so a test
    # can tell runs apart.
    outdir = args[args.index("--output-dir") + 1]
    os.makedirs(outdir, exist_ok=True)
    open(os.path.join(outdir, "generated-" + str(os.getpid())), "w").close()
if key == "plan-sarif" and os.path.exists(base + ".file"):
    shutil.copyfile(base + ".file", args[args.index("--output") + 1])
sys.stdout.write(open(base + ".out").read())
sys.stderr.write(open(base + ".err").read())
sys.exit(code)
'''


def load_action() -> dict:
    return yaml.safe_load(ACTION.read_text())


def run_step(action: dict) -> dict:
    return next(s for s in action["runs"]["steps"] if s.get("id") == "run")


def recorded_version() -> str:
    return (FIXTURES / "VERSION").read_text().strip()


def scenario(tmp_path: Path, name: str) -> Path:
    """A writable copy of a recorded scenario."""
    dst = tmp_path / "fixtures" / name
    shutil.copytree(FIXTURES / name, dst)
    return dst


def parse_output(path: Path) -> dict:
    out, lines, i = {}, path.read_text().splitlines(), 0
    while i < len(lines):
        line = lines[i]
        if "<<" in line and "=" not in line.split("<<")[0]:
            name, delim = line.split("<<", 1)
            body = []
            i += 1
            while lines[i] != delim:
                body.append(lines[i])
                i += 1
            out[name] = "\n".join(body)
        elif "=" in line:
            name, value = line.split("=", 1)
            out[name] = value
        i += 1
    return out


def run_action(
    tmp_path: Path, fixtures: Path, create_service: bool = True, **inputs: str
) -> tuple[dict, Path, subprocess.CompletedProcess]:
    action = load_action()
    step = run_step(action)
    given = {name: str(spec.get("default", "")) for name, spec in action["inputs"].items()}
    given.update({k.replace("_", "-"): v for k, v in inputs.items()})

    def resolve(value: str) -> str:
        return EXPR.sub(lambda m: given[m.group(1)], value)

    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    fake = bindir / "nthlayer"
    fake.write_text(FAKE_NTHLAYER.replace("/usr/bin/env python3", sys.executable, 1))
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    if create_service and given["service"]:
        # The fake replays output, but the action checks the manifest exists.
        (work / given["service"]).write_text("")
    output = tmp_path / "github_output"
    output.write_text("")
    env = {
        "PATH": f"{bindir}{os.pathsep}{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "GITHUB_OUTPUT": str(output),
        "FAKE_FIXTURES": str(fixtures),
        "FAKE_ARGV_LOG": str(tmp_path / "argv.log"),
    }
    env.update({k: resolve(str(v)) for k, v in step["env"].items()})
    proc = subprocess.run(
        RUNNER_BASH + [step["run"]], cwd=work, env=env, capture_output=True, text=True, timeout=60
    )
    return parse_output(output), work, proc


def argv_log(tmp_path: Path) -> list[list[str]]:
    log = tmp_path / "argv.log"
    if not log.exists():
        return []
    return [line.split("\0") for line in log.read_text().splitlines()]


# ---- the pin and the fixtures agree ---------------------------------------


def test_install_step_pins_the_recorded_release():
    install = next(s for s in load_action()["runs"]["steps"] if "pip install" in s.get("run", ""))
    pins = re.findall(r"nthlayer-generate==([0-9][^' ]*)", install["run"])
    assert pins == [recorded_version()]


@pytest.mark.parametrize("name", ["pass", "fail"])
def test_the_recordings_come_from_the_recorded_release(name):
    # plan's SARIF names the generate that wrote it, so VERSION cannot be moved
    # by hand without re-recording.
    sarif = json.loads((FIXTURES / name / "plan-sarif.file").read_text())
    assert [run["tool"]["driver"]["version"] for run in sarif["runs"]] == [recorded_version()]


def test_recorded_scenarios_are_the_expected_outcomes():
    # Guards the fixtures themselves: a re-recording that turned the broken
    # manifest into a pass would make every failure test below vacuous.
    def code(name: str, key: str) -> int:
        return int((FIXTURES / name / f"{key}.code").read_text())

    assert code("pass", "plan-json") == 0
    assert json.loads((FIXTURES / "pass" / "plan-json.out").read_text())["summary"]["errors"] == 0
    assert code("fail", "plan-json") == 1
    assert json.loads((FIXTURES / "fail" / "plan-json.out").read_text())["summary"]["status"] == "fail"
    assert code("usage", "plan-json") == 2
    assert code("fail", "validate") == 1 and code("pass", "validate") == 0


# ---- no expression reaches a shell ----------------------------------------


def test_every_run_step_uses_bash():
    # RUNNER_BASH models `shell: bash`; a step on another shell is untested.
    for step in load_action()["runs"]["steps"]:
        if "run" in step:
            assert step.get("shell") == "bash", step["name"]


def test_no_run_script_contains_an_expression():
    for step in load_action()["runs"]["steps"]:
        assert "${{" not in step.get("run", ""), step["name"]


def test_an_input_is_never_executed(tmp_path):
    marker = tmp_path / "work" / "pwned"
    out, _, _ = run_action(
        tmp_path, scenario(tmp_path, "pass"), service="x.yaml; touch pwned", environment="$(touch pwned)"
    )
    assert not marker.exists()
    first = argv_log(tmp_path)[0]
    assert first[:2] == ["plan", "x.yaml; touch pwned"]
    assert first[first.index("--env") + 1] == "$(touch pwned)"


# ---- plan --------------------------------------------------------------------


def test_plan_pass(tmp_path):
    out, work, proc = run_action(tmp_path, scenario(tmp_path, "pass"), service="checkout-api.yaml")
    assert proc.returncode == 0
    assert (out["status"], out["errors"], out["warnings"], out["should_fail"]) == ("pass", "0", "0", "false")
    assert json.loads(out["json_result"])["summary"]["status"] == "pass"
    assert json.loads((work / out["sarif_file"]).read_text())["version"] == "2.1.0"
    assert (work / ".nthlayer-output" / "comment.md").read_text().startswith("<!-- nthlayer -->")


def test_plan_runs_only_flags_plan_accepts(tmp_path):
    run_action(
        tmp_path, scenario(tmp_path, "pass"), service="s.yaml", environment="staging",
        prometheus_url="http://prom:9090",
    )
    calls = argv_log(tmp_path)
    assert [c[0] for c in calls] == ["plan", "plan", "plan"]
    for call in calls:
        assert "--prometheus-url" not in call
        assert call[1:4] == ["s.yaml", "--env", "staging"]


def test_prod_environment_passes_no_env_flag(tmp_path):
    run_action(tmp_path, scenario(tmp_path, "pass"), service="s.yaml")
    assert all("--env" not in call for call in argv_log(tmp_path))


def test_plan_fail(tmp_path):
    out, _, _ = run_action(tmp_path, scenario(tmp_path, "fail"), service="broken.yaml")
    assert out["status"] == "fail" and int(out["errors"]) >= 1 and out["should_fail"] == "true"


def test_plan_fail_keeps_its_sarif_and_comment(tmp_path):
    # Recorded: plan exits 1 for the broken manifest yet writes both files.
    out, work, _ = run_action(tmp_path, scenario(tmp_path, "fail"), service="broken.yaml")
    assert json.loads((work / out["sarif_file"]).read_text())["version"] == "2.1.0"
    assert (work / ".nthlayer-output" / "comment.md").read_text().startswith("<!-- nthlayer -->")


def test_plan_fail_with_fail_on_none_does_not_fail(tmp_path):
    out, _, _ = run_action(tmp_path, scenario(tmp_path, "fail"), service="broken.yaml", fail_on="none")
    assert out["status"] == "fail" and out["should_fail"] == "false"


def test_usage_error_fails_even_with_fail_on_none(tmp_path):
    fx = scenario(tmp_path, "usage")
    for key in ("plan-sarif", "plan-markdown"):  # every plan call in that run is equally invalid
        for ext in ("out", "err", "code"):
            shutil.copyfile(fx / f"plan-json.{ext}", fx / f"{key}.{ext}")
    out, _, _ = run_action(tmp_path, fx, service="s.yaml", fail_on="none")
    assert out["status"] == "fail" and out["should_fail"] == "true" and int(out["errors"]) >= 1


def test_stderr_noise_does_not_corrupt_the_result(tmp_path):
    # Derived from "pass" by one change: generate also writes to stderr.
    fx = scenario(tmp_path, "pass")
    (fx / "plan-json.err").write_text("WARNING: something on stderr\n{not json\n")
    out, _, _ = run_action(tmp_path, fx, service="s.yaml")
    assert (out["status"], out["errors"], out["should_fail"]) == ("pass", "0", "false")


def test_unreadable_result_is_a_failure_not_a_pass(tmp_path):
    # Derived from "pass" by one change: stdout is not JSON, exit still 0.
    fx = scenario(tmp_path, "pass")
    (fx / "plan-json.out").write_text("Traceback (most recent call last):\n")
    out, _, _ = run_action(tmp_path, fx, service="s.yaml", fail_on="none")
    assert out["status"] == "fail" and out["errors"] == "1" and out["should_fail"] == "true"
    assert "json_result" not in out


def test_result_without_summary_is_a_failure(tmp_path):
    # Derived from "pass" by one change: the summary block is missing.
    fx = scenario(tmp_path, "pass")
    doc = json.loads((fx / "plan-json.out").read_text())
    del doc["summary"]
    (fx / "plan-json.out").write_text(json.dumps(doc))
    out, _, _ = run_action(tmp_path, fx, service="s.yaml")
    assert out["status"] == "fail" and out["should_fail"] == "true"


def test_nonzero_exit_with_zero_errors_is_a_failure(tmp_path):
    # Derived from "pass" by one change: exit 1 while the summary says 0 errors.
    fx = scenario(tmp_path, "pass")
    (fx / "plan-json.code").write_text("1\n")
    out, _, _ = run_action(tmp_path, fx, service="s.yaml")
    assert out["status"] == "fail" and out["errors"] == "1" and out["should_fail"] == "true"


def test_failed_status_with_zero_errors_is_an_error(tmp_path):
    # Derived from "pass" by one change: status fail, errors still 0, exit 0.
    fx = scenario(tmp_path, "pass")
    doc = json.loads((fx / "plan-json.out").read_text())
    doc["summary"]["status"] = "fail"
    (fx / "plan-json.out").write_text(json.dumps(doc))
    out, _, _ = run_action(tmp_path, fx, service="s.yaml")
    assert (out["status"], out["errors"], out["should_fail"]) == ("fail", "1", "true")


def test_warning_threshold(tmp_path):
    # Derived from "pass" by one change: the summary reports one warning.
    fx = scenario(tmp_path, "pass")
    doc = json.loads((fx / "plan-json.out").read_text())
    doc["summary"]["warnings"] = 1
    doc["summary"]["status"] = "warn"
    (fx / "plan-json.out").write_text(json.dumps(doc))
    assert run_action(tmp_path, fx, service="s.yaml")[0]["should_fail"] == "false"
    assert run_action(tmp_path, fx, service="s.yaml", fail_on="warning")[0]["should_fail"] == "true"


def test_missing_sarif_leaves_no_sarif_output(tmp_path):
    fx = scenario(tmp_path, "pass")
    # Derived from "pass" by one change: plan writes no SARIF file.
    (fx / "plan-sarif.file").unlink()
    out, work, _ = run_action(tmp_path, fx, service="s.yaml")
    assert "sarif_file" not in out and out["status"] == "pass"
    assert not (work / ".nthlayer-output" / "results.sarif").exists()


# ---- validate and apply -----------------------------------------------------


@pytest.mark.parametrize("command", ["validate", "apply"])
def test_exit_code_commands(tmp_path, command):
    ok, _, _ = run_action(tmp_path / "ok", scenario(tmp_path / "ok", "pass"), service="s.yaml", command=command)
    bad, _, _ = run_action(tmp_path / "bad", scenario(tmp_path / "bad", "fail"), service="s.yaml", command=command)
    assert (ok["status"], ok["should_fail"]) == ("pass", "false")
    assert (bad["status"], bad["errors"], bad["should_fail"]) == ("fail", "1", "true")
    assert "json_result" not in ok


def test_apply_writes_under_the_output_dir_and_never_pushes(tmp_path):
    run_action(tmp_path, scenario(tmp_path, "pass"), service="s.yaml", command="apply")
    (call,) = argv_log(tmp_path)
    assert call[call.index("--output-dir") + 1] == ".nthlayer-output/generated"
    assert not {"--push-grafana", "--push-ruler"} & set(call)


@pytest.mark.parametrize("command", ["lint", "generate-alerts", "check-deploy", ""])
def test_unsupported_command_fails(tmp_path, command):
    out, _, _ = run_action(tmp_path, scenario(tmp_path, "pass"), service="s.yaml", command=command, fail_on="none")
    assert out["status"] == "fail" and out["should_fail"] == "true"
    assert (out["undecided"], out["errors"]) == ("true", "1")
    assert out["no_verdict"] == f"command '{command}' is not supported; use plan, validate or apply"
    assert argv_log(tmp_path) == []


@pytest.mark.parametrize("command", ["plan", "validate", "apply"])
@pytest.mark.parametrize("service", ["missing.yaml", ""])
def test_missing_manifest_fails_even_with_fail_on_none(tmp_path, command, service):
    # the pinned generate would report a missing manifest as an ordinary failed
    # check (exit 1); the action refuses before calling it, so nothing is
    # replayed. The "fail" fixtures are there only for a regression that calls.
    out, _, _ = run_action(
        tmp_path, scenario(tmp_path, "fail"), create_service=False,
        service=service, command=command, fail_on="none",
    )
    assert out["status"] == "fail" and out["errors"] == "1" and out["should_fail"] == "true"
    assert out["undecided"] == "true"
    assert argv_log(tmp_path) == []


def test_a_second_run_does_not_report_the_first_runs_files(tmp_path):
    first, work, _ = run_action(tmp_path, scenario(tmp_path, "pass"), service="s.yaml")
    assert "sarif_file" in first
    second, _, _ = run_action(tmp_path, scenario(tmp_path, "fail"), service="s.yaml", command="validate")
    assert second["status"] == "fail" and "sarif_file" not in second
    assert not (work / ".nthlayer-output" / "results.sarif").exists()
    assert not (work / ".nthlayer-output" / "comment.md").exists()


@pytest.mark.parametrize("key, produced", [("plan-sarif.file", "results.sarif"), ("plan-markdown.out", "comment.md")])
def test_an_empty_sarif_or_comment_is_not_kept(tmp_path, key, produced):
    # Derived from "pass" by one change: plan writes that file empty. An empty
    # comment would be posted as is; an empty SARIF passes hashFiles.
    fx = scenario(tmp_path, "pass")
    (fx / key).write_text("")
    out, work, _ = run_action(tmp_path, fx, service="s.yaml")
    assert not (work / ".nthlayer-output" / produced).exists()
    assert out["status"] == "pass"
    if produced == "results.sarif":
        assert "sarif_file" not in out


def workflow_commands(proc: subprocess.CompletedProcess, command: str) -> list[str]:
    """The step's `::<command>::` lines: the runner's protocol, not log prose."""
    prefix = f"::{command}::"
    return [line[len(prefix):] for line in proc.stdout.splitlines() if line.startswith(prefix)]


def test_a_set_ignored_input_is_warned_about(tmp_path):
    _, _, quiet = run_action(tmp_path / "a", scenario(tmp_path / "a", "pass"), service="s.yaml")
    _, _, warned = run_action(
        tmp_path / "b", scenario(tmp_path / "b", "pass"), service="s.yaml", grafana_api_key="k"
    )
    assert [w for w in workflow_commands(quiet, "warning") if w.startswith("input ")] == []
    assert [w.split()[1] for w in workflow_commands(warned, "warning") if w.startswith("input ")] == [
        "grafana-api-key"
    ]


def test_generate_stderr_reaches_the_step_log(tmp_path):
    # Derived from "fail" by one change: a stderr line of known bytes.
    fx = scenario(tmp_path, "fail")
    marker = "nthlayer-generate-stderr-7f3a"
    (fx / "plan-json.err").write_text(marker + "\n")
    _, _, proc = run_action(tmp_path, fx, service="s.yaml")
    assert marker in proc.stderr.splitlines()


def test_non_integer_counts_are_unreadable(tmp_path):
    # Derived from "pass" by one change: errors is not an integer.
    fx = scenario(tmp_path, "pass")
    doc = json.loads((fx / "plan-json.out").read_text())
    doc["summary"]["errors"] = "x"
    (fx / "plan-json.out").write_text(json.dumps(doc))
    out, _, _ = run_action(tmp_path, fx, service="s.yaml", fail_on="none")
    assert out["status"] == "fail" and out["should_fail"] == "true" and "json_result" not in out


def test_unknown_fail_on_fails(tmp_path):
    out, _, _ = run_action(tmp_path, scenario(tmp_path, "pass"), service="s.yaml", fail_on="sometimes")
    assert out["should_fail"] == "true"


def test_an_unknown_fail_on_joins_an_earlier_no_verdict_cause(tmp_path):
    out, _, _ = run_action(
        tmp_path, scenario(tmp_path, "pass"), create_service=False, service="nope.yaml", fail_on="sometimes"
    )
    assert out["undecided"] == "true"
    assert out["no_verdict"] == (
        "service manifest 'nope.yaml' is not a readable file; "
        "fail-on 'sometimes' is not one of error, warning, none"
    )


def test_an_unknown_fail_on_is_no_verdict_not_zero_counts(tmp_path):
    # On a passing run an invalid threshold used to fail as "check failed
    # with 0 errors and 0 warnings"; it is a run that cannot judge itself.
    out, _, proc = run_action(tmp_path, scenario(tmp_path, "pass"), service="s.yaml", fail_on="sometimes")
    assert (out["errors"], out["undecided"]) == ("0", "true")
    assert out["no_verdict"] == "fail-on 'sometimes' is not one of error, warning, none"
    assert workflow_commands(proc, "error") == []
    assert run_threshold_step(tmp_path, out) == [f"NthLayer reached no verdict: {out['no_verdict']}"]


# ---- undecided, and what the failing step says [opensrm-w4ox] --------------


def run_threshold_step(tmp_path: Path, outputs: dict) -> list[str]:
    """Run "Check Failure Threshold" with the run step's outputs; its ::error:: lines."""
    step = next(s for s in load_action()["runs"]["steps"] if s["name"] == "Check Failure Threshold")
    # always(): a failed upload or comment step before it must not skip it
    assert step["if"] == "always() && steps.run.outputs.should_fail == 'true'"
    out_expr = re.compile(r"\$\{\{\s*steps\.run\.outputs\.([a-z_]+)\s*\}\}")
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path)}
    env.update({k: out_expr.sub(lambda m: outputs.get(m.group(1), ""), v) for k, v in step["env"].items()})
    proc = subprocess.run(RUNNER_BASH + [step["run"]], env=env, capture_output=True, text=True, timeout=30)
    assert proc.returncode == 1
    return workflow_commands(proc, "error")


def test_a_decided_failure_is_not_undecided_and_reports_counts(tmp_path):
    out, _, _ = run_action(tmp_path, scenario(tmp_path, "fail"), service="broken.yaml")
    assert (out["undecided"], out["no_verdict"]) == ("false", "")
    assert run_threshold_step(tmp_path, out) == [
        f"NthLayer check failed with {out['errors']} errors and {out['warnings']} warnings"
    ]


@pytest.mark.parametrize("command", ["validate", "apply"])
def test_a_crash_is_undecided_and_says_so(tmp_path, command):
    # Derived from "fail" by one change: generate exits 3 (not 0 or 1).
    fx = scenario(tmp_path, "fail")
    (fx / f"{command}.code").write_text("3\n")
    out, _, _ = run_action(tmp_path, fx, service="s.yaml", command=command, fail_on="none")
    assert (out["undecided"], out["should_fail"]) == ("true", "true")
    assert out["no_verdict"] == f"nthlayer {command} exited 3"
    assert run_threshold_step(tmp_path, out) == [f"NthLayer reached no verdict: {out['no_verdict']}"]


def test_a_missing_manifest_names_itself_in_the_failure(tmp_path):
    out, _, _ = run_action(tmp_path, scenario(tmp_path, "fail"), create_service=False, service="nope.yaml")
    assert out["undecided"] == "true"
    assert run_threshold_step(tmp_path, out) == [f"NthLayer reached no verdict: {out['no_verdict']}"]
    assert "nope.yaml" in out["no_verdict"]


def test_an_unreadable_plan_result_is_undecided(tmp_path):
    # Derived from "pass" by one change: stdout is not JSON.
    fx = scenario(tmp_path, "pass")
    (fx / "plan-json.out").write_text("Traceback (most recent call last):\n")
    out, _, _ = run_action(tmp_path, fx, service="s.yaml", fail_on="none")
    assert (out["undecided"], out["should_fail"]) == ("true", "true")
    assert out["no_verdict"] == "nthlayer plan exited 0 and its JSON result could not be read"


@pytest.mark.parametrize("case", ["unreadable-plan", "missing-manifest", "unsupported-command"])
def test_a_no_verdict_cause_is_annotated_once(tmp_path, case):
    # Only the Check Failure Threshold step annotates the cause; the run step
    # writes no ::error:: of its own for it.
    fx = scenario(tmp_path, "pass")
    kwargs = {"service": "s.yaml", "fail_on": "none"}
    if case == "unreadable-plan":
        (fx / "plan-json.out").write_text("Traceback (most recent call last):\n")
    elif case == "missing-manifest":
        kwargs.update(create_service=False, service="nope.yaml")
    else:
        kwargs["command"] = "deploy"
    out, _, proc = run_action(tmp_path, fx, **kwargs)
    assert out["undecided"] == "true"
    errors = workflow_commands(proc, "error") + run_threshold_step(tmp_path, out)
    assert errors == [f"NthLayer reached no verdict: {out['no_verdict']}"]


def test_a_second_apply_leaves_only_its_own_generated_files(tmp_path):
    fx = scenario(tmp_path, "pass")
    _, work, _ = run_action(tmp_path, fx, service="s.yaml", command="apply")
    generated = work / ".nthlayer-output" / "generated"
    first = sorted(p.name for p in generated.iterdir())
    run_action(tmp_path, fx, service="s.yaml", command="apply")
    second = sorted(p.name for p in generated.iterdir())
    assert len(first) == 1 and len(second) == 1 and first != second


@pytest.mark.parametrize("newline", ["\n", "\r\n", "\r"])
def test_a_newline_in_an_input_cannot_rewrite_the_outputs(tmp_path, newline):
    # The service path is quoted back in no_verdict; a line break in it must
    # not add GITHUB_OUTPUT records that override should_fail or undecided.
    service = f"deleted.yaml{newline}should_fail=false{newline}undecided=false"
    out, _, proc = run_action(
        tmp_path, scenario(tmp_path, "fail"), create_service=False, service=service, fail_on="none"
    )
    raw = (tmp_path / "github_output").read_bytes()
    assert b"\r" not in raw
    records = [line.split(b"=", 1)[0] for line in raw.split(b"\n") if line]
    assert records == [b"status", b"errors", b"warnings", b"should_fail", b"undecided", b"no_verdict"]
    assert (out["should_fail"], out["undecided"]) == ("true", "true")
    # text=True reads a CR as a line break, so a CR-led record shows here too.
    assert not any(line.startswith("should_fail") for line in proc.stdout.split("\n"))


@pytest.mark.parametrize("newline", ["\n", "\r"])
def test_a_newline_in_fail_on_cannot_start_a_workflow_command(tmp_path, newline):
    _, _, proc = run_action(
        tmp_path, scenario(tmp_path, "pass"), service="s.yaml", fail_on=f"x{newline}::stop-commands::t"
    )
    # text=True reads a CR as a line break, so a CR-led command shows here too.
    assert not any(line.startswith("::stop-commands::") for line in proc.stdout.split("\n"))
    # fail-on is quoted back in no_verdict; a line break in it must not add a
    # GITHUB_OUTPUT record either.
    _, _, quoted = run_action(
        tmp_path / "q", scenario(tmp_path / "q", "pass"), service="s.yaml",
        fail_on=f"x{newline}should_fail=false{newline}undecided=false",
    )
    raw = (tmp_path / "q" / "github_output").read_bytes()
    keys = [line.split(b"=", 1)[0] for line in raw.replace(b"\r", b"\n").split(b"\n") if b"=" in line]
    assert (keys.count(b"should_fail"), keys.count(b"undecided")) == (1, 1)
    assert parse_output(tmp_path / "q" / "github_output")["undecided"] == "true"


def test_every_action_output_maps_to_a_key_the_run_step_writes(tmp_path):
    passed, _, _ = run_action(tmp_path / "a", scenario(tmp_path / "a", "pass"), service="s.yaml")
    refused, _, _ = run_action(tmp_path / "b", scenario(tmp_path / "b", "fail"), create_service=False, service="x")
    written = set(passed) | set(refused)
    ref = re.compile(r"^\$\{\{ steps\.run\.outputs\.([a-z_]+) \}\}$")
    outputs = load_action()["outputs"]
    for name, spec in outputs.items():
        m = ref.match(spec["value"])
        assert m and m.group(1) == name.replace("-", "_") and m.group(1) in written, name
    assert {"status", "errors", "warnings", "undecided", "json-result", "sarif-file"} <= set(outputs)

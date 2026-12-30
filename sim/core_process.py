"""The core a night runs on: nthlayer-core as a child process (opensrm-xjgb.2).

Spec: docs/superpowers/specs/2026-12-16-night-shift-design.md, "CLI" and
"Safety rails". A night only ever talks to the core it started itself, on a
free loopback port, with the run's own store and manifests.

A night killed outright (SIGKILL, power) cannot stop its core, which goes on
serving. ``stop_left_over`` stops it, and only it: a core is this run's when
its ``GET /ready`` names this run's manifests directory. A process id alone
could since have gone to another program.
"""
from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx

HOST = "127.0.0.1"
START_SECONDS = 60
STOP_SECONDS = 15
ANSWER_SECONDS = 5
# Core reads this one to demand tokens; a night's core is open on loopback.
_NOT_FOR_CORE = ("NTHLAYER_CORE_TOKENS_FILE",)


class CoreError(RuntimeError):
    """The night's core did not start, stopped, or cannot be told apart."""


class Core:
    """A running core. ``launch`` starts one, ``wait_ready`` waits for it."""

    def __init__(self, run_dir: Path, process: subprocess.Popen, port: int) -> None:
        self.run_dir = run_dir
        self.process = process
        self.port = port

    @property
    def url(self) -> str:
        return core_url(self.port)

    @property
    def pid(self) -> int:
        return self.process.pid

    def alive(self) -> bool:
        return self.process.poll() is None

    def wait_ready(self) -> None:
        """Until core serves all of this run's manifests. It skips one it cannot
        load with only a warning, which would hide that service."""
        services = len(list((self.run_dir / "manifests").iterdir()))
        deadline = time.monotonic() + START_SECONDS
        while time.monotonic() < deadline:
            if not self.alive():
                raise CoreError(f"core stopped while starting; see {self.run_dir / 'core.log'}")
            try:
                catalogue = _catalogue(self.port)
            except CoreError:  # slow to answer, as it can be while it starts
                continue
            if catalogue is not None and _is_of(catalogue, self.run_dir):
                if catalogue["manifests"] != services:
                    raise CoreError(f"core loaded {catalogue['manifests']} of {services} manifests; "
                                    f"see {self.run_dir / 'core.log'}")
                return
            time.sleep(0.1)
        raise CoreError(f"core was not ready in {START_SECONDS} s; see {self.run_dir / 'core.log'}")

    def stop(self) -> None:
        self.process.terminate()  # nothing, when it has already ended
        try:
            self.process.wait(STOP_SECONDS)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()


def core_url(port: int) -> str:
    return f"http://{HOST}:{port}"


def launch(run_dir: Path) -> Core:
    """Start core on ``run_dir``'s ``core.db`` and ``manifests/``. It is not
    ready yet: record its pid and port first, then ``wait_ready``."""
    env = {k: v for k, v in os.environ.items() if k not in _NOT_FOR_CORE}
    env["NTHLAYER_STORE_PATH"] = str(run_dir / "core.db")
    env["NTHLAYER_MANIFESTS_DIR"] = str(run_dir / "manifests")
    port = _free_port()
    with open(run_dir / "core.log", "ab") as log:
        process = subprocess.Popen(
            [sys.executable, "-m", "nthlayer_core.cli", "serve", "--host", HOST, "--port", str(port)],
            env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
            # Its own session: a Ctrl-C stops the night, which then stops core.
            start_new_session=True)
    return Core(run_dir, process, port)


def stop_left_over(run_dir: Path, pid: int, port: int) -> bool:
    """Stop the core an earlier, killed session of this run left behind.
    False when nothing of this run's answers on ``port``."""
    catalogue = _catalogue(port)
    if catalogue is None or not _is_of(catalogue, run_dir):
        return False
    try:
        os.kill(pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError) as exc:
        raise CoreError(f"a core serves this run at {core_url(port)}, but it is not process {pid}; "
                        "stop it yourself") from exc
    deadline = time.monotonic() + STOP_SECONDS
    while time.monotonic() < deadline:
        if _catalogue(port) is None:
            return True
        time.sleep(0.1)
    raise CoreError(f"this run's earlier core, process {pid}, did not stop; stop it yourself")


def _free_port() -> int:
    """A port free now. Were another program to take it first, core could not
    bind and would exit, and ``wait_ready`` would not take the other for it."""
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        return sock.getsockname()[1]


def _catalogue(port: int) -> dict | None:
    """What a core on ``port`` says of its manifests; None when nothing there
    answers as a core that is ready."""
    try:
        # trust_env off: a proxy setting must not send this to another host.
        answer = httpx.get(f"{core_url(port)}/ready", timeout=ANSWER_SECONDS, trust_env=False)
        catalogue = answer.json()["checks"]["catalogue"]
        return catalogue if {"directory", "manifests"} <= catalogue.keys() else None
    except httpx.TimeoutException as exc:
        raise CoreError(f"something on {core_url(port)} takes connections and does not answer") from exc
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _is_of(catalogue: dict, run_dir: Path) -> bool:
    return catalogue["directory"] == str(run_dir / "manifests")

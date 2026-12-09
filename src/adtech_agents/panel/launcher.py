"""
Starts and stops the panel's end-to-end runs. Each run is a thread that runs fixed commands
(argument lists built from `RunSettings`, never a shell):

1. `python -m tests.real_world checkout` the case into a temporary directory (case runs only);
2. with the board, `python -m tests.real_world max-account` and `adtech max-api serve` on a free
   port, with a `MAX_API_KEY` made for this run;
3. `adtech audit` (stdout to `report.json`, stderr to `audit.log`);
4. `python -m tests.real_world score` the report (case runs only).

An eval suite is a thread too:

1. `docker info`, since Harbor runs every trial in a container;
2. `python -m tests.harbor_eval export` the suite (or the chosen cases) into a temporary
   directory named after the suite;
3. `harbor run` on it as a job named like the run, into `HARBOR_JOBS_DIR` (output to
   `harbor.log`); the panel reads the job's files as they are written.

Running a finished case run's app is one more thread: `python -m tests.real_world run-app`
(output to `app/app.log`), which builds the case and runs it on the Android emulator.

The case commands live in `tests/`, so the panel runs from the repository root.
"""

from __future__ import annotations

import contextlib
import logging
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from agents.models import get_default_model
from pydantic import ValidationError

from adtech_agents.config import Config
from adtech_agents.panel.preflight import docker_problem, harbor_problem, openai_key_problem
from adtech_agents.panel.runs import (
    AppRecord,
    RunRecord,
    RunSettings,
    SuiteRecord,
    SuiteSettings,
    app_folder,
    load_run,
    run_folder,
    save_app,
    save_run,
    save_suite,
)
from adtech_agents.schemas import AuditReport
from adtech_agents.scoring import CaseScore
from adtech_agents.usage import cost_usd, usage_by_model

MAX_ERROR_CHARS = 500


class RunFailed(Exception):
    pass


APP_SUFFIX = "/app"
"""
A run's app is tracked (and stopped) under the run id plus this.
"""
# `run-app`'s exit statuses (tests/real_world/run_app.py)
APP_SHOWN, APP_NOT_SHOWN = 0, 3
_PENDING: Any = object()

HARBOR_AGENTS = {
    "real-world": "tests.harbor_eval.agent:CorvintAgent",
    "board": "tests.harbor_eval.agent:CorvintAgent",
    "fixtures": "tests.harbor_eval.agent:CorvintAgent",
    "admon": "tests.harbor_eval.agent:AdMonAgent",
}


class Launcher:
    def __init__(
        self,
        config: Config,
        python: Sequence[str] = (sys.executable,),
        harbor: Sequence[str] = (str(Path(sys.executable).with_name("harbor")),),
        docker: Sequence[str] = ("docker",),
    ) -> None:
        self.config = config
        self.runs_dir = config.PANEL_RUNS_DIR
        self.python = list(python)
        """
        The commands that start Python, Harbor and Docker (tests pass stand-ins).
        """
        self.harbor = list(harbor)
        self.docker = list(docker)
        self._lock = threading.Lock()
        self._processes: dict[str, subprocess.Popen[bytes]] = {}
        self._stopping: set[str] = set()

    def start(self, settings: RunSettings) -> RunRecord:
        # Recorded by name, so the run says which models it used even if the defaults change
        settings = settings.model_copy(
            update={
                "auditor_model": settings.auditor_model or get_default_model(),
                "admon_model": (settings.admon_model or self.config.ADMON_MODEL)
                if settings.board
                else None,
            }
        )
        now = datetime.now(UTC)
        name = settings.case_id or Path(settings.repo or "project").name
        run_id = f"{now:%Y%m%d-%H%M%S}-{name}"[:120]
        folder = run_folder(self.runs_dir, run_id)
        folder.mkdir(parents=True, exist_ok=False)
        record = RunRecord(id=run_id, settings=settings, started_at=now)
        save_run(self.runs_dir, record)
        threading.Thread(target=self._execute, args=(record,), daemon=True).start()
        return record

    def start_suite(self, settings: SuiteSettings) -> SuiteRecord:
        if not settings.oracle:
            default = self.config.ADMON_MODEL if settings.suite == "admon" else get_default_model()
            settings = settings.model_copy(update={"model": settings.model or default})
        now = datetime.now(UTC)
        agent = "oracle" if settings.oracle else f"{settings.auditor}-{settings.model}"
        if settings.suite == "admon" and not settings.oracle:
            agent = str(settings.model)
        name = re.sub(r"[^A-Za-z0-9_.-]", "-", f"{settings.suite}-{agent}")
        run_id = f"{name}-{now:%Y%m%d-%H%M%S}"[-120:].lstrip("-_.")
        folder = run_folder(self.runs_dir, run_id)
        folder.mkdir(parents=True, exist_ok=False)
        record = SuiteRecord(id=run_id, settings=settings, started_at=now)
        save_suite(self.runs_dir, record)
        threading.Thread(target=self._execute_suite, args=(record,), daemon=True).start()
        return record

    def start_app(self, run_id: str, fix: bool = False) -> AppRecord:
        """
        Run a finished case run's app on the Android emulator; one at a time, as there is one
        emulator. With `fix`, the integration agent first fixes the run's findings in the build's
        checkout (on the run's auditor model). The caller checks that the case can run there.
        """
        record = load_run(self.runs_dir, run_id)
        if record is None or record.settings.case_id is None:
            raise RunFailed("Only a run on a case has an app to run.")
        if record.status == "running":
            raise RunFailed("The run is still going.")
        report = run_folder(self.runs_dir, run_id) / "report.json"
        if fix and not report.is_file():
            raise RunFailed("The run has no report to fix.")
        with self._lock:
            if any(key.endswith(APP_SUFFIX) for key in self._processes):
                raise RunFailed("An app is already running on the emulator.")
            folder = app_folder(self.runs_dir, run_id)
            folder.mkdir(parents=True, exist_ok=True)
            for name in ("app.log", "screen.png", "fix.json", "fix.diff"):
                (folder / name).unlink(missing_ok=True)
            app = AppRecord(started_at=datetime.now(UTC), fix=fix)
            save_app(self.runs_dir, run_id, app)
            # Reserved until the thread starts the command
            self._processes[run_id + APP_SUFFIX] = _PENDING
        command = ["run-app", record.settings.case_id, "--out", str(folder)]
        if fix:
            command += ["--fix", str(report)]
            if record.settings.auditor_model:
                command += ["--model", record.settings.auditor_model]
        threading.Thread(target=self._execute_app, args=(run_id, command, app), daemon=True).start()
        return app

    def _execute_app(self, run_id: str, run_app: list[str], app: AppRecord) -> None:
        key = run_id + APP_SUFFIX
        folder = app_folder(self.runs_dir, run_id)
        env = dict(os.environ)
        env["PYTHONPATH"] = os.pathsep.join(filter(None, [".", env.get("PYTHONPATH")]))
        command = self._command("tests.real_world", *run_app)
        try:
            code = self._tracked(
                key, command, folder / "app.log", env, self.config.PANEL_APP_TIMEOUT_SECONDS
            )
            if key in self._stopping:
                app.status = "stopped"
            elif code == APP_SHOWN:
                app.status = "shown"
            elif code == APP_NOT_SHOWN:
                app.status = "not_shown"
            else:
                app.status = "error"
                app.error = _last_error(folder / "app.log") or f"run-app exited with {code}"
        except (RunFailed, OSError, subprocess.SubprocessError) as exc:
            app.status = "stopped" if key in self._stopping else "error"
            app.error = str(exc)[:MAX_ERROR_CHARS]
        finally:
            with self._lock:
                self._processes.pop(key, None)
                self._stopping.discard(key)
            app.finished_at = datetime.now(UTC)
            save_app(self.runs_dir, run_id, app)
            logging.info(f"App of run {run_id}: {app.status}")

    def stop(self, run_id: str) -> bool:
        with self._lock:
            process = self._processes.get(run_id)
            if process is None or process is _PENDING:
                return False
            self._stopping.add(run_id)
        _kill(process)
        return True

    def stop_all(self) -> None:
        with self._lock:
            run_ids = list(self._processes)
        for run_id in run_ids:
            self.stop(run_id)

    def _execute(self, record: RunRecord) -> None:
        folder = run_folder(self.runs_dir, record.id)
        settings = record.settings
        work = Path(tempfile.mkdtemp(prefix="corvint-run-"))
        server: subprocess.Popen[bytes] | None = None
        env = dict(os.environ)
        if settings.auditor_model:
            env["OPENAI_DEFAULT_MODEL"] = settings.auditor_model
        try:
            if problem := openai_key_problem():
                raise RunFailed(problem)
            repo = Path(settings.repo).expanduser() if settings.repo else work / "app"
            if settings.case_id:
                self._step(record, "Checking out the case")
                checkout = ("checkout", settings.case_id, "--out", str(repo))
                self._setup(self._command("tests.real_world", *checkout), folder)
            audit = self._command("adtech_agents", "audit", "--repo", str(repo))
            audit += ["--auditor", settings.auditor]
            if settings.board:
                self._step(record, "Starting the mock MAX API")
                account = folder / "max_account.json"
                write = ["max-account", "--out", str(account)]
                if settings.case_id:
                    write += ["--case", settings.case_id]
                self._setup(self._command("tests.real_world", *write), folder)
                port = _free_port()
                env["MAX_API_KEY"] = secrets.token_urlsafe(24)
                serve = ["serve", "--account", str(account), "--port", str(port)]
                serve += ["--latency-ms", str(settings.latency_ms)]
                with (folder / "max_api.log").open("wb") as log:
                    server = subprocess.Popen(
                        self._command("adtech_agents", "max-api", *serve),
                        stdout=log,
                        stderr=subprocess.STDOUT,
                        env=env,
                        start_new_session=True,
                    )
                _wait_for_port(port, self.config.PANEL_SETUP_TIMEOUT_SECONDS, server)
                audit += ["--board", str(folder / "board.jsonl")]
                audit += ["--max-api", f"http://127.0.0.1:{port}"]
                if settings.admon_model:
                    audit += ["--admon-model", settings.admon_model]
            self._step(record, "Auditing")
            code = self._audit(record, audit, folder, env)
            if record.id in self._stopping:
                record.status = "stopped"
            elif code != 0:
                raise RunFailed(
                    _last_error(folder / "audit.log") or f"The audit exited with {code}"
                )
            else:
                report = AuditReport.model_validate_json((folder / "report.json").read_text())
                record.findings = len(report.findings)
                if settings.case_id:
                    self._step(record, "Scoring")
                    record.score = self._score(settings.case_id, folder, settings.board)
                record.status = "finished"
        except (RunFailed, OSError, ValidationError, subprocess.SubprocessError) as exc:
            record.status = "stopped" if record.id in self._stopping else "error"
            record.error = str(exc)[:MAX_ERROR_CHARS]
        finally:
            if server is not None:
                _kill(server)
            shutil.rmtree(work, ignore_errors=True)
            with self._lock:
                self._processes.pop(record.id, None)
                self._stopping.discard(record.id)
            self._finish(record, folder)

    def _execute_suite(self, record: SuiteRecord) -> None:
        folder = run_folder(self.runs_dir, record.id)
        settings = record.settings
        work = Path(tempfile.mkdtemp(prefix="corvint-suite-"))
        env = dict(os.environ)
        env["PYTHONPATH"] = os.pathsep.join(filter(None, [".", env.get("PYTHONPATH")]))
        try:
            if not settings.oracle and (problem := openai_key_problem()):
                raise RunFailed(problem)
            if problem := harbor_problem(self.harbor):
                raise RunFailed(problem)
            self._suite_step(record, "Checking Docker")
            if problem := docker_problem(self.docker):
                raise RunFailed(problem)
            self._suite_step(record, "Exporting the tasks")
            # Harbor names the job's suite after this directory
            tasks = work / settings.suite
            export = ["export", "--suite", settings.suite, "--out", str(tasks)]
            for case_id in settings.case_ids:
                export += ["--case", case_id]
            code = self._tracked(
                record.id,
                self._command("tests.harbor_eval", *export),
                folder / "setup.log",
                env,
                self.config.PANEL_EXPORT_TIMEOUT_SECONDS,
            )
            if code != 0 and record.id not in self._stopping:
                raise RunFailed(_last_error(folder / "setup.log") or "Exporting the tasks failed")
            if record.id not in self._stopping:
                record.tasks = sum(1 for path in tasks.iterdir() if path.is_dir())
                self._suite_step(record, "Running in Harbor")
                command = self._harbor_command(record, tasks)
                code = self._tracked(record.id, command, folder / "harbor.log", env)
            if record.id in self._stopping:
                record.status = "stopped"
            elif code != 0:
                raise RunFailed(_last_error(folder / "harbor.log") or f"Harbor exited with {code}")
            else:
                record.status = "finished"
        except (RunFailed, OSError, subprocess.SubprocessError) as exc:
            record.status = "stopped" if record.id in self._stopping else "error"
            record.error = str(exc)[:MAX_ERROR_CHARS]
        finally:
            shutil.rmtree(work, ignore_errors=True)
            with self._lock:
                self._processes.pop(record.id, None)
                self._stopping.discard(record.id)
            record.step = "Done"
            record.finished_at = datetime.now(UTC)
            save_suite(self.runs_dir, record)
            logging.info(f"Suite {record.id}: {record.status}")

    def _harbor_command(self, record: SuiteRecord, tasks: Path) -> list[str]:
        settings = record.settings
        command = [*self.harbor, "run", "-p", str(tasks), "--job-name", record.id]
        command += ["-o", str(self.config.HARBOR_JOBS_DIR.resolve()), "-y"]
        command += ["-n", str(settings.concurrency), "-k", str(settings.attempts)]
        if settings.oracle:
            return [*command, "-a", "oracle"]
        command += ["-a", HARBOR_AGENTS[settings.suite], "-m", f"openai/{settings.model}"]
        if settings.suite != "admon":
            command += ["--ak", f"auditor={settings.auditor}"]
        if settings.suite == "board":
            command += ["--ak", "board=true"]
        return command

    def _tracked(
        self,
        run_id: str,
        command: list[str],
        log_path: Path,
        env: dict[str, str],
        timeout: float | None = None,
    ) -> int:
        """
        Run `command` (output appended to `log_path`) as the step `stop(run_id)` ends.
        """
        with log_path.open("ab") as log:
            process = subprocess.Popen(
                command, stdout=log, stderr=subprocess.STDOUT, env=env, start_new_session=True
            )
            with self._lock:
                self._processes[run_id] = process
            try:
                return process.wait(timeout)
            except subprocess.TimeoutExpired:
                _kill(process)
                raise RunFailed(f"{' '.join(command[:4])} took over {timeout:.0f} s") from None

    def _suite_step(self, record: SuiteRecord, step: str) -> None:
        record.step = step
        save_suite(self.runs_dir, record)

    def _audit(
        self, record: RunRecord, command: list[str], folder: Path, env: dict[str, str]
    ) -> int:
        with (
            (folder / "report.json").open("wb") as stdout,
            (folder / "audit.log").open("wb") as stderr,
        ):
            process = subprocess.Popen(
                command, stdout=stdout, stderr=stderr, env=env, start_new_session=True
            )
            with self._lock:
                self._processes[record.id] = process
            return process.wait()

    def _command(self, module: str, *args: str) -> list[str]:
        return [*self.python, "-m", module, *args]

    def _setup(self, command: list[str], folder: Path, timeout: float | None = None) -> str:
        with (folder / "setup.log").open("ab") as log:
            result = subprocess.run(
                command,
                stdout=subprocess.PIPE,
                stderr=log,
                timeout=timeout or self.config.PANEL_SETUP_TIMEOUT_SECONDS,
            )
        if result.returncode != 0:
            raise RunFailed(_last_error(folder / "setup.log") or f"{' '.join(command[-4:])} failed")
        return result.stdout.decode()

    def _score(self, case_id: str, folder: Path, board: bool) -> CaseScore:
        score = ["score", case_id, "--report", str(folder / "report.json")]
        if board:
            score.append("--board")
        output = self._setup(self._command("tests.real_world", *score), folder)
        return CaseScore.model_validate_json(output)

    def _step(self, record: RunRecord, step: str) -> None:
        record.step = step
        save_run(self.runs_dir, record)

    def _finish(self, record: RunRecord, folder: Path) -> None:
        try:
            log = (folder / "audit.log").read_text(errors="replace")
        except OSError:
            log = ""
        default = record.settings.auditor_model or get_default_model()
        usage = usage_by_model(log, default)
        record.usage = {model: entry.model_dump() for model, entry in usage.items()}
        record.cost_usd = cost_usd(usage) if usage else None
        record.step = "Done"
        record.finished_at = datetime.now(UTC)
        save_run(self.runs_dir, record)
        logging.info(f"Run {record.id}: {record.status}")


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
        return port


def _wait_for_port(port: int, timeout: float, server: subprocess.Popen[bytes]) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if server.poll() is not None:
            raise RunFailed("The mock MAX API exited at start-up (see max_api.log).")
        with contextlib.suppress(OSError), socket.create_connection(("127.0.0.1", port), 0.5):
            return
        time.sleep(0.2)
    raise RunFailed("The mock MAX API did not start.")


def _kill(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    with contextlib.suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGTERM)
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)


def _last_error(log: Path) -> str | None:
    try:
        lines = log.read_text(errors="replace").splitlines()
    except OSError:
        return None
    errors = [line for line in lines if " ERROR " in line or "Error" in line]
    shown = errors or lines
    return shown[-1] if shown else None

"""
The control panel's HTTP server (`adtech panel`): the built page from `PANEL_DIST` and a JSON API.

    GET  /api/runs               every panel run and Harbor job, newest first
    GET  /api/runs/{id}          one panel run: record, board messages, report
    GET  /api/runs/{id}/events   server-sent events as the run goes: `message` (a board message),
                                 `log` (an audit.log line), `status` (the record), `end`
    POST /api/runs               start a run (`RunSettings`)
    POST /api/suites             start an eval suite as a Harbor job (`SuiteSettings`)
    POST /api/runs/checks        the checks before a run starts (`RunSettings`; see preflight.py)
    POST /api/suites/checks      the checks before a suite starts (`SuiteSettings`)
    POST /api/runs/{id}/stop     stop a run or a suite
    GET  /api/runs/{id}/app      running a case run's app on the Android emulator: state and log
    GET  /api/runs/{id}/app/screen.png   the device's screen when it ended
    POST /api/runs/{id}/app      run it; with {"fix": true}, fixed first (`Launcher.start_app`)
    POST /api/runs/{id}/app/stop stop it
    GET  /api/jobs/{name}        one Harbor job, per trial, with how the panel launched it
    GET  /api/options            cases, suites, models and costs for the New run form

Local only: it listens on 127.0.0.1 and answers only requests addressed to it there (so another
site cannot reach it through DNS rebinding). POSTs need the `X-Corvint-Panel` header, which a
cross-site page cannot send without a CORS preflight this server never grants.
"""

from __future__ import annotations

import json
import logging
import mimetypes
import subprocess
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from agents.models import get_default_model
from pydantic import BaseModel, ValidationError

from adtech_agents.config import Config
from adtech_agents.panel.launcher import APP_SUFFIX, Launcher, RunFailed
from adtech_agents.panel.preflight import Check, run_checks, suite_checks
from adtech_agents.panel.runs import (
    SUITE_NAMES,
    RunSettings,
    SuiteSettings,
    app_folder,
    job_detail,
    list_runs,
    load_app,
    load_run,
    mark_interrupted,
    run_folder,
)
from adtech_agents.schemas import AuditReport, FixReport

PANEL_HEADER = "X-Corvint-Panel"
MAX_BODY_BYTES = 64 * 1024
EVENT_POLL_SECONDS = 0.25
EVENT_HEARTBEAT_SECONDS = 15.0
AUDITOR_SUITES = ("real-world", "board", "fixtures")
# `run-app` prints each step as a line starting with this (tests/real_world/run_app.py)
APP_STEP = "== "
MAX_APP_LOG_LINES = 400


class PanelServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, config: Config, launcher: Launcher, port: int) -> None:
        self.config = config
        self.launcher = launcher
        self._cases: list[dict[str, Any]] | None = None
        self._suites: dict[str, list[str]] | None = None
        self._cases_lock = threading.Lock()
        super().__init__((config.PANEL_HOST, port), PanelHandler)
        self.allowed_hosts = {f"127.0.0.1:{self.port}", f"localhost:{self.port}"}

    @property
    def port(self) -> int:
        port: int = self.server_address[1]
        return port

    def cases(self) -> list[dict[str, Any]]:
        """
        The real-world cases, from `python -m tests.real_world list --json` (once).
        """
        with self._cases_lock:
            if self._cases is None:
                listed = self._listing("tests.real_world")
                cases = listed if isinstance(listed, list) else []
                self._cases = [case for case in cases if case.get("scored")]
            return self._cases

    def suites(self) -> dict[str, list[str]]:
        """
        Each eval suite's case ids, from `python -m tests.harbor_eval list --json` (once).
        """
        with self._cases_lock:
            if self._suites is None:
                listed = self._listing("tests.harbor_eval")
                listed = listed if isinstance(listed, dict) else {}
                self._suites = {suite: listed.get(suite, []) for suite in SUITE_NAMES}
            return self._suites

    def _listing(self, module: str) -> Any:
        try:
            result = subprocess.run(
                [*self.launcher.python, "-m", module, "list", "--json"],
                capture_output=True,
                timeout=60,
            )
            return json.loads(result.stdout) if result.returncode == 0 else None
        except (OSError, ValueError, subprocess.SubprocessError):
            return None


def make_panel_server(config: Config, port: int | None = None) -> PanelServer:
    config.PANEL_RUNS_DIR.mkdir(parents=True, exist_ok=True)
    mark_interrupted(config.PANEL_RUNS_DIR)
    return PanelServer(config, Launcher(config), config.PANEL_PORT if port is None else port)


class PanelHandler(BaseHTTPRequestHandler):
    server: PanelServer

    def log_message(self, format: str, *args: Any) -> None:
        logging.debug("panel: " + format % args)

    def do_GET(self) -> None:
        if not self._host_allowed():
            return
        path = self.path.split("?", 1)[0]
        parts = [part for part in path.split("/") if part]
        config = self.server.config
        match parts:
            case ["api", "runs"]:
                runs = list_runs(config.PANEL_RUNS_DIR, config.HARBOR_JOBS_DIR)
                self._json([run.model_dump(mode="json") for run in runs])
            case ["api", "runs", run_id]:
                self._run(run_id)
            case ["api", "runs", run_id, "events"]:
                self._events(run_id)
            case ["api", "runs", run_id, "app"]:
                self._app(run_id)
            case ["api", "runs", run_id, "app", "screen.png"]:
                self._screen(run_id)
            case ["api", "jobs", name]:
                detail = job_detail(config.HARBOR_JOBS_DIR, name, runs_dir=config.PANEL_RUNS_DIR)
                if detail is None:
                    self._error(HTTPStatus.NOT_FOUND, "No such job.")
                else:
                    self._json(detail.model_dump(mode="json"))
            case ["api", "options"]:
                self._json(self._options())
            case ["api", *_]:
                self._error(HTTPStatus.NOT_FOUND, "No such endpoint.")
            case _:
                self._static(parts)

    def do_POST(self) -> None:
        if not self._host_allowed():
            return
        if self.headers.get(PANEL_HEADER) != "1":
            self._error(HTTPStatus.FORBIDDEN, f"Missing the {PANEL_HEADER} header.")
            return
        parts = [part for part in self.path.split("?", 1)[0].split("/") if part]
        launcher = self.server.launcher
        match parts:
            case ["api", "runs"]:
                settings = self._settings(RunSettings)
                if settings is not None:
                    record = launcher.start(settings)
                    self._json(record.model_dump(mode="json"), HTTPStatus.CREATED)
            case ["api", "suites"]:
                suite = self._settings(SuiteSettings)
                if suite is not None:
                    launched = launcher.start_suite(suite)
                    self._json(launched.model_dump(mode="json"), HTTPStatus.CREATED)
            case ["api", "runs", "checks"]:
                settings = self._settings(RunSettings)
                if settings is not None:
                    self._checks(run_checks(settings, launcher.python))
            case ["api", "suites", "checks"]:
                suite = self._settings(SuiteSettings)
                if suite is not None:
                    checks = suite_checks(suite, launcher.python, launcher.harbor, launcher.docker)
                    self._checks(checks)
            case ["api", "runs", run_id, "stop"]:
                if launcher.stop(run_id):
                    self._json({"stopping": True})
                else:
                    self._error(HTTPStatus.CONFLICT, "Nothing of that run can be stopped now.")
            case ["api", "runs", run_id, "app"]:
                body = self._body()
                if body is None:
                    return
                if (problem := self._app_problem(run_id)) is not None:
                    self._error(HTTPStatus.CONFLICT, problem)
                    return
                try:
                    app = launcher.start_app(run_id, fix=bool(body.get("fix")))
                except RunFailed as exc:
                    self._error(HTTPStatus.CONFLICT, str(exc))
                    return
                self._json(app.model_dump(mode="json"), HTTPStatus.CREATED)
            case ["api", "runs", run_id, "app", "stop"]:
                if launcher.stop(run_id + APP_SUFFIX):
                    self._json({"stopping": True})
                else:
                    self._error(HTTPStatus.CONFLICT, "The app is not running.")
            case _:
                self._error(HTTPStatus.NOT_FOUND, "No such endpoint.")

    def _settings[S: BaseModel](self, model: type[S]) -> S | None:
        body = self._body()
        if body is None:
            return None
        try:
            return model.model_validate(body)
        except ValidationError as exc:
            self._error(HTTPStatus.BAD_REQUEST, "; ".join(e["msg"] for e in exc.errors()))
            return None

    def _checks(self, checks: list[Check]) -> None:
        self._json({"checks": [check.model_dump() for check in checks]})

    def _host_allowed(self) -> bool:
        if self.headers.get("Host") in self.server.allowed_hosts:
            return True
        self._error(HTTPStatus.FORBIDDEN, "The panel only answers on 127.0.0.1 or localhost.")
        return False

    def _run(self, run_id: str) -> None:
        runs_dir = self.server.config.PANEL_RUNS_DIR
        record = load_run(runs_dir, run_id)
        if record is None:
            self._error(HTTPStatus.NOT_FOUND, "No such run.")
            return
        folder = run_folder(runs_dir, run_id)
        report = None
        if record.status == "finished":
            try:
                report = AuditReport.model_validate_json((folder / "report.json").read_text())
            except (OSError, ValidationError):
                report = None
        self._json(
            {
                "record": record.model_dump(mode="json"),
                "board": _read_lines(folder / "board.jsonl"),
                "report": None if report is None else report.model_dump(mode="json"),
            }
        )

    def _app_problem(self, run_id: str) -> str | None:
        """
        Why the run's app cannot run on the emulator, or `None`.
        """
        record = load_run(self.server.config.PANEL_RUNS_DIR, run_id)
        if record is None:
            return "No such run."
        case_id = record.settings.case_id
        if case_id is None:
            return "Only a run on a case has an app to run."
        if not any(c["case_id"] == case_id and c.get("runnable") for c in self.server.cases()):
            return f"{case_id} cannot run on the Android emulator."
        return None

    def _app(self, run_id: str) -> None:
        runs_dir = self.server.config.PANEL_RUNS_DIR
        if load_run(runs_dir, run_id) is None:
            self._error(HTTPStatus.NOT_FOUND, "No such run.")
            return
        folder = app_folder(runs_dir, run_id)
        app = load_app(runs_dir, run_id)
        try:
            log = (folder / "app.log").read_text(errors="replace").splitlines()
        except OSError:
            log = []
        steps = [line.removeprefix(APP_STEP) for line in log if line.startswith(APP_STEP)]
        try:
            fix = FixReport.model_validate_json((folder / "fix.json").read_text())
            diff = (folder / "fix.diff").read_text(errors="replace")
        except (OSError, ValidationError):
            fix, diff = None, None
        self._json(
            {
                "problem": self._app_problem(run_id),
                "record": None if app is None else app.model_dump(mode="json"),
                "step": steps[-1] if steps else None,
                "log": log[-MAX_APP_LOG_LINES:],
                "screen": (folder / "screen.png").is_file(),
                "fix": None if fix is None else fix.model_dump(mode="json"),
                "diff": diff,
            }
        )

    def _screen(self, run_id: str) -> None:
        try:
            folder = app_folder(self.server.config.PANEL_RUNS_DIR, run_id)
            data = (folder / "screen.png").read_bytes()
        except (KeyError, OSError):
            self._error(HTTPStatus.NOT_FOUND, "No screenshot.")
            return
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "image/png")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _events(self, run_id: str) -> None:
        """
        Follow a run: everything already on its board and in its log, then each new line as it is
        written, until the run ends.
        """
        runs_dir = self.server.config.PANEL_RUNS_DIR
        if load_run(runs_dir, run_id) is None:
            self._error(HTTPStatus.NOT_FOUND, "No such run.")
            return
        folder = run_folder(runs_dir, run_id)
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        board = _Follower(folder / "board.jsonl")
        log = _Follower(folder / "audit.log")
        last_status = ""
        last_sent = time.monotonic()
        try:
            while True:
                record = load_run(runs_dir, run_id)
                sent = False
                for line in board.new_lines():
                    self._event("message", line)
                    sent = True
                for line in log.new_lines():
                    self._event("log", json.dumps(line))
                    sent = True
                status = record.model_dump_json() if record else ""
                if status != last_status:
                    self._event("status", status)
                    last_status = status
                    sent = True
                if record is None or (record.status != "running" and not sent):
                    self._event("end", "{}")
                    return
                if sent:
                    last_sent = time.monotonic()
                elif time.monotonic() - last_sent > EVENT_HEARTBEAT_SECONDS:
                    self.wfile.write(b": keep-alive\n\n")
                    self.wfile.flush()
                    last_sent = time.monotonic()
                time.sleep(EVENT_POLL_SECONDS)
        except (BrokenPipeError, ConnectionResetError):
            return

    def _event(self, name: str, data: str) -> None:
        self.wfile.write(f"event: {name}\ndata: {data}\n\n".encode())
        self.wfile.flush()

    def _options(self) -> dict[str, Any]:
        config = self.server.config
        runs = list_runs(config.PANEL_RUNS_DIR, config.HARBOR_JOBS_DIR)
        # Per model: the mean cost of one audit, and of one AdMon question
        audits: dict[str, list[float]] = {}
        questions: dict[str, list[float]] = {}
        for run in runs:
            suite = run.title.split(",")[0]
            if run.cost_usd is None:
                continue
            if run.kind == "e2e" or suite in AUDITOR_SUITES:
                costs = audits
            elif suite == "admon":
                costs = questions
            else:
                continue
            costs.setdefault(run.models[0], []).append(run.cost_usd / (run.trials or 1))
        default_model = get_default_model()
        known = {default_model, config.ADMON_MODEL, *audits, *questions}
        return {
            "cases": self.server.cases(),
            "suites": self.server.suites(),
            "models": sorted(known - {"default", "oracle"}),
            "default_model": default_model,
            "admon_model": config.ADMON_MODEL,
            "cost_per_audit": {model: sum(c) / len(c) for model, c in audits.items()},
            "cost_per_question": {model: sum(c) / len(c) for model, c in questions.items()},
            "auditors": ["platform", "consolidated", "baseline"],
        }

    def _static(self, parts: list[str]) -> None:
        dist = self.server.config.PANEL_DIST.resolve()
        if not (dist / "index.html").is_file():
            self._error(
                HTTPStatus.SERVICE_UNAVAILABLE,
                "The page is not built: cd panel && npm install && npm run build",
            )
            return
        target = (dist / "/".join(parts)).resolve() if parts else dist / "index.html"
        if not target.is_relative_to(dist) or not target.is_file():
            # The page's own routes (#/run/…) all load index.html
            target = dist / "index.html"
        body = target.read_bytes()
        kind = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> Any:
        length = int(self.headers.get("Content-Length") or 0)
        if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            self._error(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "Send JSON.")
            return None
        if length > MAX_BODY_BYTES:
            self._error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Too large.")
            return None
        try:
            return json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            self._error(HTTPStatus.BAD_REQUEST, "Not JSON.")
            return None

    def _json(self, data: object, status: HTTPStatus = HTTPStatus.OK) -> None:
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _error(self, status: HTTPStatus, message: str) -> None:
        self._json({"error": message}, status)


class _Follower:
    """
    Reads the complete lines appended to a file since the last call.
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        self.offset = 0

    def new_lines(self) -> list[str]:
        try:
            with self.path.open("rb") as file:
                file.seek(self.offset)
                data = file.read()
        except OSError:
            return []
        end = data.rfind(b"\n") + 1
        self.offset += end
        return [line for line in data[:end].decode(errors="replace").splitlines() if line]


def _read_lines(path: Path) -> list[Any]:
    try:
        return [json.loads(line) for line in path.read_text().splitlines() if line]
    except (OSError, ValueError):
        return []

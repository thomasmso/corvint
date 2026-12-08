"""
The control panel's HTTP server (`adtech panel`): the built page from `PANEL_DIST` and a JSON API.

    GET  /api/runs               every panel run and Harbor job, newest first
    GET  /api/runs/{id}          one panel run: record, board messages, report
    GET  /api/runs/{id}/events   server-sent events as the run goes: `message` (a board message),
                                 `log` (an audit.log line), `status` (the record), `end`
    POST /api/runs               start a run (`RunSettings`)
    POST /api/runs/{id}/stop     stop a run
    GET  /api/jobs/{name}        one Harbor job, per trial
    GET  /api/options            cases, models and cost per audit for the New run form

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
from pydantic import ValidationError

from adtech_agents.config import Config
from adtech_agents.panel.launcher import Launcher
from adtech_agents.panel.runs import (
    RunSettings,
    job_detail,
    list_runs,
    load_run,
    mark_interrupted,
    run_folder,
)
from adtech_agents.schemas import AuditReport

PANEL_HEADER = "X-Corvint-Panel"
MAX_BODY_BYTES = 64 * 1024
EVENT_POLL_SECONDS = 0.25
EVENT_HEARTBEAT_SECONDS = 15.0
AUDITOR_SUITES = ("real-world", "fixtures")


class PanelServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, config: Config, launcher: Launcher, port: int) -> None:
        self.config = config
        self.launcher = launcher
        self._cases: list[dict[str, Any]] | None = None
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
                try:
                    result = subprocess.run(
                        [*self.launcher.python, "-m", "tests.real_world", "list", "--json"],
                        capture_output=True,
                        timeout=60,
                    )
                    listed = json.loads(result.stdout) if result.returncode == 0 else []
                except (OSError, ValueError, subprocess.SubprocessError):
                    listed = []
                self._cases = [case for case in listed if case.get("scored")]
            return self._cases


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
            case ["api", "jobs", name]:
                detail = job_detail(config.HARBOR_JOBS_DIR, name)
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
        match parts:
            case ["api", "runs"]:
                body = self._body()
                if body is None:
                    return
                try:
                    settings = RunSettings.model_validate(body)
                except ValidationError as exc:
                    message = "; ".join(error["msg"] for error in exc.errors())
                    self._error(HTTPStatus.BAD_REQUEST, message)
                    return
                record = self.server.launcher.start(settings)
                self._json(record.model_dump(mode="json"), HTTPStatus.CREATED)
            case ["api", "runs", run_id, "stop"]:
                if self.server.launcher.stop(run_id):
                    self._json({"stopping": True})
                else:
                    self._error(HTTPStatus.CONFLICT, "That run is not running an audit.")
            case _:
                self._error(HTTPStatus.NOT_FOUND, "No such endpoint.")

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
        costs: dict[str, list[float]] = {}
        for run in runs:
            auditor_run = run.kind == "e2e" or run.title.split(",")[0] in AUDITOR_SUITES
            if run.cost_usd is None or not auditor_run:
                continue
            audits = run.trials or 1
            costs.setdefault(run.models[0], []).append(run.cost_usd / audits)
        default_model = get_default_model()
        models = sorted({default_model, config.ADMON_MODEL, *costs} - {"default", "oracle"})
        return {
            "cases": self.server.cases(),
            "models": models,
            "default_model": default_model,
            "admon_model": config.ADMON_MODEL,
            "cost_per_audit": {model: sum(c) / len(c) for model, c in costs.items()},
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

from __future__ import annotations

import http.client
import json
import sys
import textwrap
import threading
import time
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest
from agents.models import get_default_model
from pydantic import ValidationError

from adtech_agents.agents.admon_agent import build_admon_agent
from adtech_agents.config import Config
from adtech_agents.panel.launcher import Launcher
from adtech_agents.panel.runs import (
    RunRecord,
    RunSettings,
    job_detail,
    list_runs,
    load_run,
    mark_interrupted,
    save_run,
)
from adtech_agents.panel.server import PanelServer
from adtech_agents.step_logger import model_name
from adtech_agents.usage import cost_usd, usage_by_model
from tests.scripted_model import ScriptedModel

LOG = (
    "[adtech] INFO turn 1  model  1000 in (200 cached) / 50 out tokens [gpt-a]\n"
    "[adtech] INFO turn 1  search_code({}) -> 3 hits\n"
    "[adtech] INFO turn 1  model  300 in (0 cached) / 20 out tokens [gpt-b]\n"
    "[adtech] INFO turn 2  model  10 in (0 cached) / 1 out tokens\n"
)


def test_usage_is_counted_per_model() -> None:
    usage = usage_by_model(LOG, "gpt-a")
    assert usage["gpt-a"].model_dump() == {
        "turns": 2,
        "input_tokens": 1010,
        "cached_tokens": 200,
        "output_tokens": 51,
    }
    assert usage["gpt-b"].turns == 1
    assert cost_usd({"no-such-model": usage["gpt-a"]}) is None


def test_model_name_of_an_agent() -> None:
    assert model_name(build_admon_agent("gpt-x")) == "gpt-x"
    assert model_name(build_admon_agent(ScriptedModel([]))) == "ScriptedModel"
    assert model_name(build_admon_agent("gpt-x").clone(model=None)) == get_default_model()


@pytest.mark.parametrize(
    "fields",
    [
        {},
        {"case_id": "spd_android_max_clean", "repo": "/tmp"},
        {"case_id": "../etc"},
        {"repo": "relative/path"},
        {"repo": "/no/such/directory"},
        {"case_id": "spd_android_max_clean", "auditor_model": "gpt; rm -rf /"},
        {"case_id": "spd_android_max_clean", "latency_ms": -1},
        {"case_id": "spd_android_max_clean", "shell": "ls"},
    ],
)
def test_run_settings_refuse(fields: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        RunSettings.model_validate(fields)


def _write_job(jobs: Path) -> None:
    job = jobs / "android-platform-gpt-x"
    trial = job / "spd_android_max_clean__abc"
    (trial / "verifier").mkdir(parents=True)
    (job / "config.json").write_text(
        json.dumps(
            {
                "agents": [
                    {
                        "name": "tests.harbor_eval.agent:CorvintAgent",
                        "model_name": "openai/gpt-x",
                        "kwargs": {"auditor": "platform"},
                    }
                ],
                "datasets": [{"path": "harbor-tasks/real-world"}],
            }
        )
    )
    (job / "result.json").write_text(
        json.dumps(
            {
                "started_at": "2026-12-08T01:00:00.000000",
                "finished_at": "2026-12-08T01:10:00.000000",
                "n_total_trials": 1,
                "stats": {"evals": {"x": {"metrics": [{"passed": 0.0, "reward": 0.5}]}}},
            }
        )
    )
    (trial / "result.json").write_text(
        json.dumps(
            {
                "task_name": "spd_android_max_clean",
                "started_at": "2026-12-08T09:00:00Z",
                "finished_at": "2026-12-08T09:01:00Z",
                "verifier_result": {"rewards": {"reward": 0.5, "passed": 0.0}},
                "agent_result": {"cost_usd": 0.25},
                "exception_info": None,
            }
        )
    )
    (trial / "verifier" / "score.json").write_text(
        json.dumps({"missed": [], "false_positives": ["MAX-OTHER (x): y"]})
    )


def test_runs_and_jobs_are_listed(tmp_path: Path) -> None:
    runs, jobs = tmp_path / "runs", tmp_path / "jobs"
    _write_job(jobs)
    (runs / "r1").mkdir(parents=True)
    settings = RunSettings(case_id="spd_android_max_clean", auditor_model="gpt-y")
    started = datetime(2026, 12, 8, 12, tzinfo=UTC)
    save_run(runs, RunRecord(id="r1", settings=settings, started_at=started))

    rows = list_runs(runs, jobs)
    assert [(row.kind, row.id) for row in rows] == [
        ("e2e", "r1"),
        ("eval", "android-platform-gpt-x"),
    ]
    job = rows[1]
    assert (job.title, job.models, job.trials, job.reward, job.cost_usd) == (
        "real-world, platform auditor",
        ["gpt-x"],
        1,
        0.5,
        0.25,
    )
    assert job.duration_s == 600
    detail = job_detail(jobs, "android-platform-gpt-x")
    assert detail is not None
    assert detail.trials[0].false_positives == ["MAX-OTHER (x): y"]
    assert detail.trials[0].duration_s == 60
    assert job_detail(jobs, "../jobs") is None

    mark_interrupted(runs)
    record = load_run(runs, "r1")
    assert record is not None
    assert (record.status, record.error) == ("error", "The panel stopped while this run was going.")


@pytest.fixture
def panel(tmp_path: Path) -> Iterator[PanelServer]:
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html>panel</html>")
    config = replace(
        Config(),
        PANEL_RUNS_DIR=tmp_path / "runs",
        HARBOR_JOBS_DIR=tmp_path / "jobs",
        PANEL_DIST=dist,
    )
    config.PANEL_RUNS_DIR.mkdir()
    server = PanelServer(config, Launcher(config), 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def _request(
    server: PanelServer,
    method: str,
    path: str,
    body: object = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, bytes]:
    connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=10)
    sent = {"Host": f"127.0.0.1:{server.port}", **(headers or {})}
    payload = None if body is None else json.dumps(body)
    connection.request(method, path, payload, sent)
    response = connection.getresponse()
    return response.status, response.read()


def test_panel_answers_only_on_localhost_and_needs_its_header_to_post(
    panel: PanelServer,
) -> None:
    assert _request(panel, "GET", "/api/runs") == (200, b"[]")
    assert _request(panel, "GET", "/api/runs", headers={"Host": "evil.example"})[0] == 403
    json_type = {"Content-Type": "application/json"}
    assert _request(panel, "POST", "/api/runs", {}, json_type)[0] == 403
    status, body = _request(panel, "POST", "/api/runs", {}, {**json_type, "X-Corvint-Panel": "1"})
    assert status == 400
    assert b"either a case or a project" in body
    assert _request(panel, "GET", "/api/runs/..%2F..%2Fetc")[0] == 404
    assert _request(panel, "GET", "/../../../etc/passwd") == (200, b"<html>panel</html>")


def test_events_replay_the_board_and_log_then_end(panel: PanelServer) -> None:
    runs = panel.config.PANEL_RUNS_DIR
    folder = runs / "r1"
    folder.mkdir()
    record = RunRecord(
        id="r1",
        settings=RunSettings(case_id="spd_android_max_clean"),
        status="finished",
        started_at=datetime.now(UTC),
    )
    save_run(runs, record)
    message = {"id": "m1", "sender": "auditor", "kind": "question", "body": "Which ad units?"}
    (folder / "board.jsonl").write_text(json.dumps(message) + "\n" + '{"id": "m2", "partial')
    (folder / "audit.log").write_text("[adtech] INFO turn 1\n")

    status, body = _request(panel, "GET", "/api/runs/r1/events")
    events = [
        (block.split("\n")[0].removeprefix("event: "), block.split("data: ", 1)[1])
        for block in body.decode().strip().split("\n\n")
    ]
    assert status == 200
    assert [name for name, _ in events] == ["message", "log", "status", "end"]
    assert json.loads(events[0][1])["body"] == "Which ad units?"
    assert json.loads(events[1][1]) == "[adtech] INFO turn 1"
    assert json.loads(events[2][1])["status"] == "finished"


FAKE_PYTHON = textwrap.dedent(
    """
    import json, os, socket, sys, time
    _, module, command, *args = sys.argv[1:]
    def arg(name):
        return args[args.index(name) + 1]
    if module == "tests.real_world" and command == "checkout":
        os.makedirs(arg("--out"))
    elif module == "tests.real_world" and command == "max-account":
        open(arg("--out"), "w").write("{}")
    elif module == "tests.real_world" and command == "score":
        print(json.dumps({"case_id": args[0], "tp": 1, "fp": 0, "fn": 0}))
    elif module == "adtech_agents" and command == "max-api":
        server = socket.socket()
        server.bind(("127.0.0.1", int(arg("--port"))))
        server.listen()
        time.sleep(60)
    elif module == "adtech_agents" and command == "audit":
        if os.environ.get("FAKE_AUDIT") == "hang":
            time.sleep(60)
        if os.environ.get("FAKE_AUDIT") == "fail":
            print("[adtech] ERROR Cannot audit: broken", file=sys.stderr)
            sys.exit(1)
        open(os.environ["FAKE_KEY_FILE"], "w").write(os.environ["MAX_API_KEY"])
        model = os.environ["OPENAI_DEFAULT_MODEL"]
        print(f"turn 1  model  100 in (0 cached) / 10 out tokens [{model}]", file=sys.stderr)
        print(f"turn 1  model  50 in (0 cached) / 5 out tokens [{arg('--admon-model')}]",
              file=sys.stderr)
        print(json.dumps({"summary": "ok", "findings": [], "rejected_findings": []}))
    """
)


def _launcher(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str = "ok") -> Launcher:
    fake = tmp_path / "fake_python.py"
    fake.write_text(FAKE_PYTHON)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("FAKE_AUDIT", mode)
    monkeypatch.setenv("FAKE_KEY_FILE", str(tmp_path / "max_api_key.txt"))
    config = replace(Config(), PANEL_RUNS_DIR=tmp_path / "runs")
    config.PANEL_RUNS_DIR.mkdir()
    return Launcher(config, python=[sys.executable, str(fake)])


def _wait_until_done(launcher: Launcher, run_id: str) -> RunRecord:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        record = load_run(launcher.runs_dir, run_id)
        if record is not None and record.finished_at is not None:
            return record
        time.sleep(0.1)
    raise AssertionError("the run did not finish")


def test_launcher_runs_a_case_with_the_board(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    launcher = _launcher(tmp_path, monkeypatch)
    started = launcher.start(RunSettings(case_id="spd_android_max_clean", latency_ms=0))
    assert started.settings.auditor_model == get_default_model()
    assert started.settings.admon_model == launcher.config.ADMON_MODEL

    record = _wait_until_done(launcher, started.id)
    assert (record.status, record.error, record.findings) == ("finished", None, 0)
    assert record.score is not None and record.score.tp == 1
    assert set(record.usage) == {get_default_model(), launcher.config.ADMON_MODEL}
    key = (tmp_path / "max_api_key.txt").read_text()
    assert len(key) >= 24
    folder = launcher.runs_dir / started.id
    assert key not in "".join(path.read_text() for path in folder.iterdir())


def test_launcher_records_a_failed_audit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    launcher = _launcher(tmp_path, monkeypatch, "fail")
    started = launcher.start(RunSettings(case_id="spd_android_max_clean", board=False))
    record = _wait_until_done(launcher, started.id)
    assert record.status == "error"
    assert record.error == "[adtech] ERROR Cannot audit: broken"


def test_launcher_stops_a_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    launcher = _launcher(tmp_path, monkeypatch, "hang")
    started = launcher.start(RunSettings(case_id="spd_android_max_clean", latency_ms=0))
    deadline = time.monotonic() + 20
    while not launcher.stop(started.id):
        assert time.monotonic() < deadline, "the audit never started"
        time.sleep(0.1)
    assert _wait_until_done(launcher, started.id).status == "stopped"


def test_launcher_needs_the_openai_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    launcher = _launcher(tmp_path, monkeypatch)
    monkeypatch.delenv("OPENAI_API_KEY")
    started = launcher.start(RunSettings(case_id="spd_android_max_clean"))
    record = _wait_until_done(launcher, started.id)
    assert record.status == "error"
    assert record.error is not None and "OPENAI_API_KEY" in record.error

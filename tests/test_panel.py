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
from adtech_agents.panel.launcher import APP_SUFFIX, Launcher, RunFailed
from adtech_agents.panel.preflight import Check, run_checks, suite_checks
from adtech_agents.panel.runs import (
    AppRecord,
    RunRecord,
    RunSettings,
    SuiteRecord,
    SuiteSettings,
    job_detail,
    list_runs,
    load_app,
    load_run,
    load_suite,
    mark_interrupted,
    save_run,
)
from adtech_agents.panel.server import PanelServer
from adtech_agents.schemas import AuditReport
from adtech_agents.step_logger import model_name
from adtech_agents.usage import cost_usd, usage_by_model
from tests.scripted_model import ScriptedModel

CASES_CHECK = "Cases agree with the reference data"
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
    elif module == "tests.real_world" and command == "list":
        print(json.dumps([
            {"case_id": "spd_android_max_clean", "scored": True, "runnable": True},
            {"case_id": "mindustry_ios_max_clean", "scored": True, "runnable": False},
        ]))
    elif module == "tests.real_world" and command == "run-app":
        if "--fix" in args:
            print("== Fixing the findings (integration agent)", flush=True)
            fixed = {"rule_id": "MAX-AD-LOAD-MISSING", "change": "load " + arg("--fix")}
            fix = {"summary": "One fix.", "fixed": [fixed], "not_fixed": []}
            open(os.path.join(arg("--out"), "fix.json"), "w").write(json.dumps(fix))
            diff = "+model " + (arg("--model") if "--model" in args else "default")
            open(os.path.join(arg("--out"), "fix.diff"), "w").write(diff)
        print("== Building", flush=True)
        if os.environ.get("FAKE_AUDIT") == "hang":
            time.sleep(60)
        open(os.path.join(arg("--out"), "screen.png"), "wb").write(b"PNG")
        print("== Waiting for the interstitial")
        sys.exit(3 if os.environ.get("FAKE_AUDIT") == "no-ad" else 0)
    elif module == "tests.harbor_eval" and command == "check":
        cases = [a for i, a in enumerate(args) if i and args[i - 1] == "--case"] or ["c1", "c2"]
        drift = os.environ.get("FAKE_AUDIT") == "drift"
        failed = [{"case_id": cases[0], "problems": ["AppLovinSDK is old"]}] if drift else []
        print(json.dumps({"checked": len(cases), "failed": failed}))
    elif module == "tests.harbor_eval" and command == "export":
        cases = [a for i, a in enumerate(args) if i and args[i - 1] == "--case"] or ["c1", "c2"]
        for case in cases:
            os.makedirs(os.path.join(arg("--out"), case))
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


FAKE_HARBOR = textwrap.dedent(
    """
    import json, os, sys, time
    args = sys.argv[2:]
    def arg(name):
        return args[args.index(name) + 1]
    open(os.environ["FAKE_HARBOR_ARGS"], "w").write(json.dumps(args))
    job = os.path.join(arg("-o"), arg("--job-name"))
    os.makedirs(job)
    open(os.path.join(job, "config.json"), "w").write(json.dumps({
        "agents": [{"name": arg("-a"), "model_name": None, "kwargs": {}}],
        "datasets": [{"path": arg("-p")}],
    }))
    stats = {"n_running_trials": 2, "evals": {}}
    result = {"started_at": "2026-12-08T10:00:00", "n_total_trials": 2, "stats": stats}
    open(os.path.join(job, "result.json"), "w").write(json.dumps(result))
    if os.environ.get("FAKE_AUDIT") == "hang":
        time.sleep(60)
    """
)


def _launcher(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str = "ok") -> Launcher:
    fake = tmp_path / "fake_python.py"
    fake.write_text(FAKE_PYTHON)
    harbor = tmp_path / "fake_harbor.py"
    harbor.write_text(FAKE_HARBOR)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("FAKE_AUDIT", mode)
    monkeypatch.setenv("FAKE_KEY_FILE", str(tmp_path / "max_api_key.txt"))
    monkeypatch.setenv("FAKE_HARBOR_ARGS", str(tmp_path / "harbor_args.json"))
    config = replace(Config(), PANEL_RUNS_DIR=tmp_path / "runs", HARBOR_JOBS_DIR=tmp_path / "jobs")
    config.PANEL_RUNS_DIR.mkdir()
    docker_exit = "1" if mode == "no-docker" else "0"
    return Launcher(
        config,
        python=[sys.executable, str(fake)],
        harbor=[sys.executable, str(harbor)],
        docker=[sys.executable, "-c", f"raise SystemExit({docker_exit})"],
    )


def _suite_checks(launcher: Launcher, settings: SuiteSettings) -> dict[str, Check]:
    checks = suite_checks(settings, launcher.python, launcher.harbor, launcher.docker)
    return {check.name: check for check in checks}


def test_suite_checks_pass(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    launcher = _launcher(tmp_path, monkeypatch)
    checks = _suite_checks(launcher, SuiteSettings(suite="real-world"))
    assert {name: check.status for name, check in checks.items()} == {
        "OpenAI API key": "passed",
        "Harbor": "passed",
        "Docker": "passed",
        CASES_CHECK: "passed",
    }
    snapshot = "Checked 2 cases against the reference snapshot the tasks get."
    assert checks[CASES_CHECK].detail == snapshot


def test_suite_checks_warn_about_cases_that_disagree_with_the_reference_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    launcher = _launcher(tmp_path, monkeypatch, "drift")
    settings = SuiteSettings(suite="real-world", case_ids=["spd_a", "spd_b"])
    cases = _suite_checks(launcher, settings)[CASES_CHECK]
    assert cases.status == "warning"
    assert cases.detail.startswith("1 of 2 cases disagree with the reference snapshot")
    assert cases.items == ["spd_a: AppLovinSDK is old"]


def test_suite_checks_fail_without_docker_or_the_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    launcher = _launcher(tmp_path, monkeypatch, "no-docker")
    monkeypatch.delenv("OPENAI_API_KEY")
    checks = _suite_checks(launcher, SuiteSettings(suite="fixtures"))
    assert checks["Docker"].status == checks["OpenAI API key"].status == "failed"
    oracle = _suite_checks(launcher, SuiteSettings(suite="fixtures", oracle=True))
    assert oracle["OpenAI API key"].status == oracle[CASES_CHECK].status == "skipped"
    admon = _suite_checks(launcher, SuiteSettings(suite="admon"))
    assert admon[CASES_CHECK].status == "skipped"


def test_run_checks_use_todays_reference_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    launcher = _launcher(tmp_path, monkeypatch)
    checks = run_checks(RunSettings(case_id="spd_android_max_clean"), launcher.python)
    assert [(c.name, c.status) for c in checks] == [
        ("OpenAI API key", "passed"),
        (CASES_CHECK, "passed"),
    ]
    assert checks[1].detail == "Checked the case against today's reference data."
    assert len(run_checks(RunSettings(repo=str(tmp_path)), launcher.python)) == 1


def test_the_checks_endpoint(panel: PanelServer) -> None:
    panel.launcher.docker = [sys.executable, "-c", ""]
    headers = {"Content-Type": "application/json", "X-Corvint-Panel": "1"}
    settings = {"suite": "admon", "oracle": True}
    status, body = _request(panel, "POST", "/api/suites/checks", settings, headers)
    names = [check["name"] for check in json.loads(body)["checks"]]
    assert status == 200 and names == ["OpenAI API key", "Harbor", "Docker", CASES_CHECK]


def _wait_for_suite(launcher: Launcher, run_id: str) -> SuiteRecord:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        record = load_suite(launcher.runs_dir, run_id)
        if record is not None and record.finished_at is not None:
            return record
        time.sleep(0.1)
    raise AssertionError("the suite did not finish")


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


def test_launcher_runs_a_suite_as_a_harbor_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    launcher = _launcher(tmp_path, monkeypatch)
    settings = SuiteSettings(suite="real-world", auditor="baseline", case_ids=["a", "b", "c"])
    started = launcher.start_suite(settings.model_copy(update={"concurrency": 2}))
    model = get_default_model()
    assert started.settings.model == model
    assert started.id.startswith(f"real-world-baseline-{model}-")

    record = _wait_for_suite(launcher, started.id)
    assert (record.status, record.error, record.tasks) == ("finished", None, 3)
    args = json.loads((tmp_path / "harbor_args.json").read_text())
    pairs = {(args[i], args[i + 1]) for i in range(len(args) - 1)}
    assert {
        ("-a", "tests.harbor_eval.agent:CorvintAgent"),
        ("--ak", "auditor=baseline"),
        ("-m", f"openai/{model}"),
        ("--job-name", started.id),
        ("-n", "2"),
        ("-k", "1"),
    } <= pairs
    # The exported tasks are named after the suite, so Harbor's job is too
    assert Path(dict(pairs)["-p"]).name == "real-world"
    assert not Path(dict(pairs)["-p"]).exists()
    detail = job_detail(launcher.config.HARBOR_JOBS_DIR, started.id, runs_dir=launcher.runs_dir)
    assert detail is not None and detail.launch is not None
    assert (detail.suite, detail.summary.status) == ("real-world", "finished")


def test_suite_commands_for_the_oracle_and_admon(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    launcher = _launcher(tmp_path, monkeypatch)
    now = datetime.now(UTC)
    tasks = tmp_path / "admon"
    oracle = SuiteRecord(id="o", settings=SuiteSettings(suite="admon", oracle=True), started_at=now)
    admon = SuiteRecord(
        id="a", settings=SuiteSettings(suite="admon", model="gpt-5-nano"), started_at=now
    )
    oracle_command = launcher._harbor_command(oracle, tasks)
    admon_command = launcher._harbor_command(admon, tasks)
    assert oracle_command[-2:] == ["-a", "oracle"]
    assert "-m" not in oracle_command and "--ak" not in oracle_command
    assert admon_command[-4:] == [
        "-a",
        "tests.harbor_eval.agent:AdMonAgent",
        "-m",
        "openai/gpt-5-nano",
    ]
    board = SuiteRecord(id="b", settings=SuiteSettings(suite="board", model="m"), started_at=now)
    assert launcher._harbor_command(board, tasks)[-8:] == [
        "-a",
        "tests.harbor_eval.agent:CorvintAgent",
        "-m",
        "openai/m",
        "--ak",
        "auditor=platform",
        "--ak",
        "board=true",
    ]


def test_a_suite_needs_docker_and_shows_before_harbor_writes_its_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    launcher = _launcher(tmp_path, monkeypatch, "no-docker")
    started = launcher.start_suite(SuiteSettings(suite="fixtures", oracle=True))
    record = _wait_for_suite(launcher, started.id)
    assert record.status == "error"
    assert record.error is not None and "Docker is not running" in record.error
    [row] = list_runs(launcher.runs_dir, launcher.config.HARBOR_JOBS_DIR)
    assert (row.id, row.kind, row.status, row.models) == (started.id, "eval", "error", ["oracle"])
    detail = job_detail(launcher.config.HARBOR_JOBS_DIR, started.id, runs_dir=launcher.runs_dir)
    assert detail is not None and detail.trials == [] and detail.launch is not None


def test_launcher_stops_a_suite(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    launcher = _launcher(tmp_path, monkeypatch, "hang")
    started = launcher.start_suite(SuiteSettings(suite="admon"))
    jobs = launcher.config.HARBOR_JOBS_DIR
    deadline = time.monotonic() + 20
    while not (jobs / started.id / "result.json").is_file():
        assert time.monotonic() < deadline, "Harbor never started"
        time.sleep(0.1)
    assert launcher.stop(started.id)
    assert _wait_for_suite(launcher, started.id).status == "stopped"
    # Harbor's own totals still say running; the launch knows it was stopped
    [row] = list_runs(launcher.runs_dir, jobs)
    assert (row.id, row.status) == (started.id, "stopped")


@pytest.mark.parametrize(
    "fields",
    [
        {"suite": "everything"},
        {"suite": "admon", "case_ids": ["../x"]},
        {"suite": "admon", "model": "gpt; rm -rf /"},
        {"suite": "admon", "concurrency": 100},
        {"suite": "admon", "harbor_args": ["--debug"]},
    ],
)
def test_suite_settings_refuse(fields: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        SuiteSettings.model_validate(fields)


def _finished_run(launcher: Launcher, run_id: str = "r1", **settings: object) -> None:
    (launcher.runs_dir / run_id).mkdir()
    fields = {"case_id": "spd_android_max_clean", **settings}
    record = RunRecord(
        id=run_id,
        settings=RunSettings.model_validate(fields),
        status="finished",
        started_at=datetime.now(UTC),
    )
    save_run(launcher.runs_dir, record)


def _wait_for_app(launcher: Launcher, run_id: str) -> AppRecord:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        app = load_app(launcher.runs_dir, run_id)
        if app is not None and app.finished_at is not None:
            return app
        time.sleep(0.1)
    raise AssertionError("the app run did not finish")


@pytest.mark.parametrize(("mode", "status"), [("ok", "shown"), ("no-ad", "not_shown")])
def test_launcher_runs_a_case_s_app(
    mode: str, status: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    launcher = _launcher(tmp_path, monkeypatch, mode)
    _finished_run(launcher)
    launcher.start_app("r1")
    app = _wait_for_app(launcher, "r1")
    assert (app.status, app.error) == (status, None)
    folder = launcher.runs_dir / "r1" / "app"
    assert (folder / "screen.png").read_bytes() == b"PNG"
    assert (folder / "app.log").read_text().startswith("== Building\n")


def test_launcher_fixes_the_findings_before_running_the_app(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    launcher = _launcher(tmp_path, monkeypatch, "ok")
    _finished_run(launcher, "r1", auditor_model="gpt-6.2-astra")
    with pytest.raises(RunFailed, match="no report to fix"):
        launcher.start_app("r1", fix=True)
    report = launcher.runs_dir / "r1" / "report.json"
    report.write_text(AuditReport(summary="", findings=[], rejected_findings=[]).model_dump_json())
    assert launcher.start_app("r1", fix=True).fix
    app = _wait_for_app(launcher, "r1")
    folder = launcher.runs_dir / "r1" / "app"
    assert (app.status, app.fix) == ("shown", True)
    assert (folder / "app.log").read_text().startswith("== Fixing the findings")
    assert str(report) in (folder / "fix.json").read_text()
    assert (folder / "fix.diff").read_text() == "+model gpt-6.2-astra"
    # A plain run afterwards drops the fix's output
    launcher.start_app("r1")
    assert not _wait_for_app(launcher, "r1").fix
    assert not (folder / "fix.json").exists()


def test_launcher_runs_one_app_at_a_time_and_stops_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    launcher = _launcher(tmp_path, monkeypatch, "hang")
    _finished_run(launcher, "r1")
    _finished_run(launcher, "r2")
    _finished_run(launcher, "r3", case_id=None, repo=str(tmp_path))
    launcher.start_app("r1")
    with pytest.raises(RunFailed, match="already running"):
        launcher.start_app("r2")
    with pytest.raises(RunFailed, match="Only a run on a case"):
        launcher.start_app("r3")
    log = launcher.runs_dir / "r1" / "app" / "app.log"
    deadline = time.monotonic() + 20
    while not (log.is_file() and log.read_text()):
        assert time.monotonic() < deadline, "run-app never started"
        time.sleep(0.1)
    assert launcher.stop("r1" + APP_SUFFIX)
    assert _wait_for_app(launcher, "r1").status == "stopped"


def test_the_app_endpoints(panel: PanelServer, tmp_path: Path) -> None:
    fake = tmp_path / "fake_python.py"
    fake.write_text(FAKE_PYTHON)
    panel.launcher.python = [sys.executable, str(fake)]
    _finished_run(panel.launcher, "r1")
    _finished_run(panel.launcher, "r2", case_id="mindustry_ios_max_clean")
    headers = {"Content-Type": "application/json", "X-Corvint-Panel": "1"}

    status, body = _request(panel, "GET", "/api/runs/r2/app")
    assert status == 200
    assert json.loads(body)["problem"].endswith("cannot run on the Android emulator.")
    assert _request(panel, "POST", "/api/runs/r2/app", {}, headers)[0] == 409
    before = json.loads(_request(panel, "GET", "/api/runs/r1/app")[1])
    assert (before["problem"], before["record"], before["screen"]) == (None, None, False)

    assert _request(panel, "POST", "/api/runs/r1/app", {}, headers)[0] == 201
    _wait_for_app(panel.launcher, "r1")
    after = json.loads(_request(panel, "GET", "/api/runs/r1/app")[1])
    assert after["record"]["status"] == "shown"
    assert after["step"] == "Waiting for the interstitial"
    assert after["screen"] is True
    assert (after["fix"], after["diff"]) == (None, None)
    assert _request(panel, "GET", "/api/runs/r1/app/screen.png") == (200, b"PNG")

    (panel.launcher.runs_dir / "r1" / "report.json").write_text(
        AuditReport(summary="", findings=[], rejected_findings=[]).model_dump_json()
    )
    assert _request(panel, "POST", "/api/runs/r1/app", {"fix": True}, headers)[0] == 201
    _wait_for_app(panel.launcher, "r1")
    fixed = json.loads(_request(panel, "GET", "/api/runs/r1/app")[1])
    assert fixed["record"]["fix"] is True
    assert fixed["fix"]["fixed"][0]["rule_id"] == "MAX-AD-LOAD-MISSING"
    assert fixed["diff"] == "+model default"
    assert _request(panel, "GET", "/api/runs/r2/app/screen.png")[0] == 404

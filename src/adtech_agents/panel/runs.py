"""
What the panel shows: its own end-to-end runs (one folder each under `PANEL_RUNS_DIR`) and
Harbor's eval jobs (`HARBOR_JOBS_DIR`), read from the files they leave behind, so the panel can be
restarted at any time.

A run folder holds `run.json` (`RunRecord`), and as the run goes `board.jsonl`, `audit.log`
(the auditor's stderr), `report.json` (its stdout), `setup.log` and `max_api.log`. A suite started
from the panel has `suite.json` (`SuiteRecord`), `setup.log` and `harbor.log` instead; its
results are Harbor's job of the same name. Running a finished run's app adds `app/` (see
`AppRecord`).
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from adtech_agents.agents.max_audit_agent import AuditorMode
from adtech_agents.scoring import CaseScore

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
"""
Run ids, job names and case ids: one path component, never `..`.
"""
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,79}")

RunStatus = Literal["running", "finished", "error", "stopped"]


class RunSettings(BaseModel):
    """
    What the New run form sends. The launcher builds every command from these fields.
    """

    model_config = ConfigDict(extra="forbid")

    case_id: str | None = None
    """
    A real-world case, checked out for the run and scored afterwards.
    """
    repo: str | None = None
    """
    Or a local project directory, audited as it is.
    """
    auditor: AuditorMode = "platform"
    auditor_model: str | None = None
    """
    `None`: the Agents SDK's default (`OPENAI_DEFAULT_MODEL`).
    """
    board: bool = True
    admon_model: str | None = None
    """
    `None`: `Config.ADMON_MODEL`.
    """
    latency_ms: int = Field(default=5000, ge=0, le=60_000)

    @model_validator(mode="after")
    def _check(self) -> RunSettings:
        if (self.case_id is None) == (self.repo is None):
            raise ValueError("give either a case or a project directory")
        if self.case_id is not None and not NAME.fullmatch(self.case_id):
            raise ValueError("not a case id")
        if self.repo is not None:
            path = Path(self.repo).expanduser()
            if not path.is_absolute() or not path.is_dir():
                raise ValueError("the project must be an existing directory, as an absolute path")
        for model in (self.auditor_model, self.admon_model):
            if model is not None and not MODEL.fullmatch(model):
                raise ValueError(f"not a model name: {model!r}")
        return self


SuiteName = Literal["real-world", "board", "fixtures", "admon"]
SUITE_NAMES: tuple[SuiteName, ...] = ("real-world", "board", "fixtures", "admon")
MAX_SUITE_CASES = 200


class SuiteSettings(BaseModel):
    """
    What the New run form sends for an eval suite: one Harbor job.
    """

    model_config = ConfigDict(extra="forbid")

    suite: SuiteName
    oracle: bool = False
    """
    Harbor's oracle agent (the expected answers, no model calls) instead of Corvint.
    """
    auditor: AuditorMode = "platform"
    """
    For the real-world, board and fixtures suites.
    """
    model: str | None = None
    """
    The auditor's model, or AdMon's for the admon suite. `None`: the default.
    """
    case_ids: list[str] = Field(default_factory=list, max_length=MAX_SUITE_CASES)
    """
    Only these cases; empty: the whole suite.
    """
    concurrency: int = Field(default=4, ge=1, le=16)
    attempts: int = Field(default=1, ge=1, le=5)

    @model_validator(mode="after")
    def _check(self) -> SuiteSettings:
        for case_id in self.case_ids:
            if not NAME.fullmatch(case_id):
                raise ValueError(f"not a case id: {case_id!r}")
        if self.model is not None and not MODEL.fullmatch(self.model):
            raise ValueError(f"not a model name: {self.model!r}")
        return self


class SuiteRecord(BaseModel):
    """
    A suite started from the panel, kept as `suite.json` in a run folder named like its Harbor
    job, so the panel can show it before Harbor writes the job and after Harbor is stopped.
    """

    id: str
    settings: SuiteSettings
    status: RunStatus = "running"
    step: str = "Starting"
    started_at: datetime
    finished_at: datetime | None = None
    error: str | None = None
    tasks: int | None = None


class RunRecord(BaseModel):
    id: str
    settings: RunSettings
    status: RunStatus = "running"
    step: str = "Starting"
    """
    What the run is doing now, e.g. "Checking out the case".
    """
    started_at: datetime
    finished_at: datetime | None = None
    error: str | None = None
    findings: int | None = None
    score: CaseScore | None = None
    usage: dict[str, Any] = {}
    """
    `usage.Usage` per model, from the turn lines in `audit.log`.
    """
    cost_usd: float | None = None


AppStatus = Literal["running", "shown", "not_shown", "error", "stopped"]


class AppRecord(BaseModel):
    """
    Running a finished run's case on the Android emulator (`python -m tests.real_world run-app`),
    in the run's `app/` folder with its output (`app.log`) and screenshot (`screen.png`).
    With `fix`, the integration agent first fixed the run's findings (`fix.json`, `fix.diff`).
    """

    status: AppStatus = "running"
    fix: bool = False
    started_at: datetime
    finished_at: datetime | None = None
    error: str | None = None


class RunSummary(BaseModel):
    """
    One row of the Runs list: a panel run or a Harbor job.
    """

    id: str
    kind: Literal["e2e", "eval"]
    title: str
    models: list[str]
    status: RunStatus
    started_at: datetime | None
    duration_s: float | None
    trials: int | None = None
    passed: float | None = None
    """
    Share of trials (or 1/0 for one run) that passed.
    """
    reward: float | None = None
    cost_usd: float | None = None


class TrialRow(BaseModel):
    trial: str
    case_id: str
    reward: float | None
    passed: bool | None
    missed: list[str] = []
    false_positives: list[str] = []
    error: str | None = None
    cost_usd: float | None = None
    duration_s: float | None = None


class JobDetail(BaseModel):
    summary: RunSummary
    suite: str
    agent: str
    auditor: str | None
    trials: list[TrialRow]
    launch: SuiteRecord | None = None
    """
    Set when the panel started the job.
    """


def run_folder(runs_dir: Path, run_id: str) -> Path:
    if not NAME.fullmatch(run_id):
        raise KeyError(run_id)
    return runs_dir / run_id


def load_run(runs_dir: Path, run_id: str) -> RunRecord | None:
    try:
        return RunRecord.model_validate_json(
            (run_folder(runs_dir, run_id) / "run.json").read_text()
        )
    except (KeyError, OSError, ValidationError):
        return None


def save_run(runs_dir: Path, record: RunRecord) -> None:
    folder = run_folder(runs_dir, record.id)
    temp = folder / "run.json.tmp"
    temp.write_text(record.model_dump_json(indent=2) + "\n")
    temp.replace(folder / "run.json")


def load_suite(runs_dir: Path, run_id: str) -> SuiteRecord | None:
    try:
        return SuiteRecord.model_validate_json(
            (run_folder(runs_dir, run_id) / "suite.json").read_text()
        )
    except (KeyError, OSError, ValidationError):
        return None


def save_suite(runs_dir: Path, record: SuiteRecord) -> None:
    folder = run_folder(runs_dir, record.id)
    temp = folder / "suite.json.tmp"
    temp.write_text(record.model_dump_json(indent=2) + "\n")
    temp.replace(folder / "suite.json")


def app_folder(runs_dir: Path, run_id: str) -> Path:
    return run_folder(runs_dir, run_id) / "app"


def load_app(runs_dir: Path, run_id: str) -> AppRecord | None:
    try:
        path = app_folder(runs_dir, run_id) / "app.json"
        return AppRecord.model_validate_json(path.read_text())
    except (KeyError, OSError, ValidationError):
        return None


def save_app(runs_dir: Path, run_id: str, record: AppRecord) -> None:
    folder = app_folder(runs_dir, run_id)
    temp = folder / "app.json.tmp"
    temp.write_text(record.model_dump_json(indent=2) + "\n")
    temp.replace(folder / "app.json")


def mark_interrupted(runs_dir: Path) -> None:
    """
    Runs and suites still `running` when the panel starts lost their process with the last panel.
    """
    if not runs_dir.is_dir():
        return
    for folder in runs_dir.iterdir():
        for record in (load_run(runs_dir, folder.name), load_suite(runs_dir, folder.name)):
            if record is not None and record.status == "running":
                record.status = "error"
                record.error = "The panel stopped while this run was going."
                record.finished_at = record.finished_at or datetime.now(UTC)
                if isinstance(record, SuiteRecord):
                    save_suite(runs_dir, record)
                else:
                    save_run(runs_dir, record)
        app = load_app(runs_dir, folder.name)
        if app is not None and app.status == "running":
            app.status = "error"
            app.error = "The panel stopped while the app was running."
            app.finished_at = datetime.now(UTC)
            save_app(runs_dir, folder.name, app)


def summarize_run(record: RunRecord) -> RunSummary:
    settings = record.settings
    title = settings.case_id or Path(settings.repo or "").name
    models = [settings.auditor_model or "default"]
    if settings.board:
        models.append(f"AdMon {settings.admon_model or 'default'}")
    passed = None if record.score is None else float(record.score.passed)
    end = record.finished_at
    return RunSummary(
        id=record.id,
        kind="e2e",
        title=title + (", board on" if settings.board else ""),
        models=models,
        status=record.status,
        started_at=record.started_at,
        duration_s=(end - record.started_at).total_seconds() if end else None,
        passed=passed,
        cost_usd=record.cost_usd,
    )


def summarize_suite(record: SuiteRecord) -> RunSummary:
    settings = record.settings
    auditor_suite = settings.suite != "admon" and not settings.oracle
    end = record.finished_at
    return RunSummary(
        id=record.id,
        kind="eval",
        title=settings.suite + (f", {settings.auditor} auditor" if auditor_suite else ""),
        models=["oracle" if settings.oracle else settings.model or "default"],
        status=record.status,
        started_at=record.started_at,
        duration_s=(end - record.started_at).total_seconds() if end else None,
        trials=record.tasks * settings.attempts if record.tasks else None,
    )


def list_runs(runs_dir: Path, jobs_dir: Path) -> list[RunSummary]:
    rows: list[RunSummary] = []
    if runs_dir.is_dir():
        for folder in runs_dir.iterdir():
            record = load_run(runs_dir, folder.name)
            if record is not None:
                rows.append(summarize_run(record))
            suite = load_suite(runs_dir, folder.name)
            if suite is not None and not (jobs_dir / suite.id / "result.json").is_file():
                rows.append(summarize_suite(suite))
    if jobs_dir.is_dir():
        for folder in jobs_dir.iterdir():
            if NAME.fullmatch(folder.name) and (folder / "result.json").is_file():
                detail = job_detail(jobs_dir, folder.name, with_trials=False, runs_dir=runs_dir)
                if detail is not None:
                    rows.append(detail.summary)
    epoch = datetime.min.replace(tzinfo=UTC)
    return sorted(rows, key=lambda row: row.started_at or epoch, reverse=True)


def job_detail(
    jobs_dir: Path, name: str, with_trials: bool = True, runs_dir: Path | None = None
) -> JobDetail | None:
    """
    A Harbor job, with how the panel launched it if it did (from `runs_dir`). Before Harbor has
    written the job, only the launch.
    """
    if not NAME.fullmatch(name):
        return None
    launch = load_suite(runs_dir, name) if runs_dir is not None else None
    detail = _harbor_job(jobs_dir, name, with_trials)
    if detail is None:
        if launch is None:
            return None
        settings = launch.settings
        return JobDetail(
            summary=summarize_suite(launch),
            suite=settings.suite,
            agent="oracle" if settings.oracle else "",
            auditor=None if settings.oracle or settings.suite == "admon" else settings.auditor,
            trials=[],
            launch=launch,
        )
    if launch is not None:
        # Harbor's totals stop updating when it is stopped; the launch knows how it ended
        detail.summary.status = launch.status
        detail.launch = launch
    return detail


def _harbor_job(jobs_dir: Path, name: str, with_trials: bool) -> JobDetail | None:
    """
    `result.json` for the totals, `config.json` for the agent and suite, and each trial's
    `result.json` and `verifier/score.json`.
    """
    folder = jobs_dir / name
    result = _read_json(folder / "result.json")
    config = _read_json(folder / "config.json")
    if not isinstance(result, dict) or not isinstance(config, dict):
        return None
    agent_config = (config.get("agents") or [{}])[0]
    model = agent_config.get("model_name") or "default"
    agent = str(agent_config.get("name") or "")
    auditor = (agent_config.get("kwargs") or {}).get("auditor")
    suite = Path(str((config.get("datasets") or [{}])[0].get("path") or "")).name
    stats = result.get("stats") or {}
    evals = list((stats.get("evals") or {}).values())
    metrics = (evals[0].get("metrics") or [{}])[0] if evals else {}
    running = int(stats.get("n_running_trials") or 0) + int(stats.get("n_pending_trials") or 0)
    trials = _trials(folder)
    costs = [trial.cost_usd for trial in trials if trial.cost_usd is not None]
    started = _datetime(result.get("started_at"))
    finished = _datetime(result.get("finished_at"))
    label = model.removeprefix("openai/") if "oracle" not in agent else "oracle"
    title = suite + (f", {auditor} auditor" if auditor else "")
    summary = RunSummary(
        id=name,
        kind="eval",
        title=title,
        models=[label],
        status="running" if running or finished is None else "finished",
        started_at=started,
        duration_s=(finished - started).total_seconds() if started and finished else None,
        trials=result.get("n_total_trials"),
        passed=metrics.get("passed"),
        reward=metrics.get("reward"),
        cost_usd=round(sum(costs), 4) if costs else None,
    )
    return JobDetail(
        summary=summary,
        suite=suite,
        agent=agent,
        auditor=auditor,
        trials=trials if with_trials else [],
    )


def _trials(folder: Path) -> list[TrialRow]:
    rows = []
    for trial in sorted(folder.iterdir()):
        result = _read_json(trial / "result.json")
        if not isinstance(result, dict) or "task_name" not in result:
            continue
        rewards = (result.get("verifier_result") or {}).get("rewards") or {}
        score = _read_json(trial / "verifier" / "score.json")
        score = score if isinstance(score, dict) else {}
        exception = result.get("exception_info") or {}
        started = _datetime(result.get("started_at"))
        finished = _datetime(result.get("finished_at"))
        passed = rewards.get("passed")
        rows.append(
            TrialRow(
                trial=trial.name,
                case_id=result["task_name"],
                reward=rewards.get("reward"),
                passed=None if passed is None else passed >= 1,
                missed=score.get("missed") or score.get("missing") or [],
                false_positives=score.get("false_positives") or [],
                error=exception.get("exception_type") or score.get("error"),
                cost_usd=(result.get("agent_result") or {}).get("cost_usd"),
                duration_s=(finished - started).total_seconds() if started and finished else None,
            )
        )
    return rows


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def _datetime(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    # Harbor writes job times in local time without a zone, trial times in UTC with one
    return parsed if parsed.tzinfo else parsed.astimezone()

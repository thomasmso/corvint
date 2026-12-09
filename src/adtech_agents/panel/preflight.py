"""
The checks the New run and New suite forms show before you confirm: what the run needs (an
OpenAI key, Harbor, Docker) and whether its cases still agree with the
reference data their audits get (`python -m tests.harbor_eval check`). A failed check blocks the
start; a warning is for you to read first. The launcher repeats the checks it needs when the run
starts.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from adtech_agents.panel.runs import RunSettings, SuiteSettings

DOCKER_CHECK_SECONDS = 20
CASE_CHECK_SECONDS = 300
MAX_ITEMS = 50

CheckStatus = Literal["passed", "warning", "failed", "skipped"]


class Check(BaseModel):
    name: str
    status: CheckStatus
    detail: str
    items: list[str] = []
    """
    One line per case that disagrees, for a warning about the cases.
    """


def openai_key_problem() -> str | None:
    if os.environ.get("OPENAI_API_KEY"):
        return None
    return "OPENAI_API_KEY is not set (in .env where the panel runs)."


def harbor_problem(harbor: list[str]) -> str | None:
    if Path(harbor[0]).exists() or shutil.which(harbor[0]):
        return None
    return "Harbor is not installed: start the panel with uv run --group harbor adtech panel"


def docker_problem(docker: list[str]) -> str | None:
    try:
        result = subprocess.run(
            [*docker, "info"], capture_output=True, timeout=DOCKER_CHECK_SECONDS
        )
    except (OSError, subprocess.TimeoutExpired):
        return "Docker is not available; Harbor needs it running."
    if result.returncode != 0:
        return "Docker is not running; start it, then try again."
    return None


def suite_checks(
    settings: SuiteSettings, python: list[str], harbor: list[str], docker: list[str]
) -> list[Check]:
    checks = []
    if settings.oracle:
        checks.append(Check(name="OpenAI API key", status="skipped", detail="No model calls."))
    else:
        checks.append(_required("OpenAI API key", openai_key_problem(), "Set."))
    checks.append(_required("Harbor", harbor_problem(harbor), "Installed."))
    checks.append(_required("Docker", docker_problem(docker), "Running."))
    name = "Cases agree with the reference data"
    if settings.suite == "admon":
        checks.append(
            Check(name=name, status="skipped", detail="AdMon's cases do not depend on it.")
        )
    elif settings.oracle:
        checks.append(
            Check(name=name, status="skipped", detail="The oracle replays the expected findings.")
        )
    else:
        checks.append(_cases(python, settings.suite, settings.case_ids, live=False))
    return checks


def run_checks(settings: RunSettings, python: list[str]) -> list[Check]:
    checks = [_required("OpenAI API key", openai_key_problem(), "Set.")]
    if settings.case_id:
        checks.append(_cases(python, "real-world", [settings.case_id], live=True))
    return checks


def _required(name: str, problem: str | None, passed: str) -> Check:
    if problem is None:
        return Check(name=name, status="passed", detail=passed)
    return Check(name=name, status="failed", detail=problem)


def _cases(python: list[str], suite: str, case_ids: list[str], live: bool) -> Check:
    name = "Cases agree with the reference data"
    reference = "today's reference data" if live else "the reference snapshot the tasks get"
    command = [*python, "-m", "tests.harbor_eval", "check", "--suite", suite, "--json"]
    for case_id in case_ids:
        command += ["--case", case_id]
    if live:
        command.append("--live")
    try:
        result = subprocess.run(command, capture_output=True, timeout=CASE_CHECK_SECONDS)
        output = json.loads(result.stdout) if result.returncode == 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        output = None
    if not isinstance(output, dict):
        return Check(name=name, status="warning", detail=f"Could not check against {reference}.")
    checked, failed = output.get("checked", 0), output.get("failed", [])
    if not failed:
        cases = "the case" if checked == 1 else f"{checked} cases"
        return Check(name=name, status="passed", detail=f"Checked {cases} against {reference}.")
    items = [f"{entry['case_id']}: {problem}" for entry in failed for problem in entry["problems"]]
    return Check(
        name=name,
        status="warning",
        detail=(
            f"{len(failed)} of {checked} cases disagree with {reference}, so a correct finding "
            "would score as a false positive or a miss. Fix the case or its app first."
        ),
        items=items[:MAX_ITEMS],
    )

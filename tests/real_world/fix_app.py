"""
`run-app --fix`: the integration agent fixes an audit report's findings in the case's checkout
before it is built, printing its steps and the resulting diff.
"""

from __future__ import annotations

import asyncio
import logging
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import openai
from agents import AgentsException
from dotenv import find_dotenv, load_dotenv

from adtech_agents.config import Config
from adtech_agents.context import Context
from adtech_agents.schemas import AuditReport
from adtech_agents.workflows.fix_workflow import fix_findings
from tests.real_world.run_app import AppRunError


def integration_fix(report: Path, out: Path, model: str | None) -> Callable[[Path], None]:
    """
    The `fix` step of `run_app`: fix `report`'s findings, writing `fix.json` and `fix.diff` to
    `out`.
    """
    findings = AuditReport.model_validate_json(report.read_text())

    def fix(app: Path) -> None:
        load_dotenv(find_dotenv(usecwd=True))
        logging.basicConfig(level=logging.INFO, stream=sys.stdout, format="%(message)s", force=True)
        logging.getLogger("httpx").setLevel(logging.WARNING)
        print(f"{len(findings.findings)} findings to fix", flush=True)
        # Staged so the diff afterwards is only the agent's, in files the case added too
        subprocess.run(["git", "-C", str(app), "add", "-A"], capture_output=True, check=True)
        ctx = Context.create(Config())
        try:
            result = asyncio.run(fix_findings(app, findings, ctx, model))
        except (AgentsException, openai.APIError) as exc:
            raise AppRunError(f"The integration agent failed: {exc}") from exc
        finally:
            ctx.shutdown()
        (out / "fix.json").write_text(result.model_dump_json(indent=2))
        for fixed in result.fixed:
            print(f"Fixed {fixed.rule_id}: {fixed.change}", flush=True)
        for skipped in result.not_fixed:
            print(f"Not fixed: {skipped}", flush=True)
        print(result.summary, flush=True)
        diff = subprocess.run(
            ["git", "-C", str(app), "diff"], capture_output=True, text=True, check=False
        ).stdout
        (out / "fix.diff").write_text(diff)
        print(diff or "The integration agent changed nothing.", flush=True)

    return fix

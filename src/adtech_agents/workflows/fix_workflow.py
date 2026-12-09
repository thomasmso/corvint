"""
`fix_findings`: the integration agent fixes an audit report's findings in a copy of the app.
"""

from __future__ import annotations

from pathlib import Path

from agents import Model, RunConfig, Runner
from agents.models import get_default_model

from adtech_agents.agents.integration_agent import build_integration_agent
from adtech_agents.context import Context
from adtech_agents.schemas import AuditReport, FixReport
from adtech_agents.step_logger import StepLogger
from adtech_agents.tools.common import AuditContext


async def fix_findings(
    repo: Path, report: AuditReport, ctx: Context, model: str | Model | None = None
) -> FixReport:
    """
    Edit `repo` in place to fix `report`'s findings; `repo` must be a copy, not the publisher's
    checkout. `model` defaults to the auditor's default model.
    """
    root = repo.resolve()
    findings = "\n".join(
        f.model_dump_json(exclude={"verification_status"}) for f in report.findings
    )
    result = await Runner.run(
        build_integration_agent(model or get_default_model()),
        f"Fix these findings of the audit, one JSON object each:\n{findings}",
        context=AuditContext(repo_root=root, projects=[]),
        max_turns=ctx.config.MAX_TURNS,
        hooks=StepLogger(),
        run_config=RunConfig(tracing_disabled=True),
    )
    return result.final_output_as(FixReport)

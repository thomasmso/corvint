from __future__ import annotations

import asyncio
import json

import pytest
from agents import FunctionTool

from adtech_agents.agents.integration_agent import build_integration_agent
from adtech_agents.config import Config
from adtech_agents.context import Context
from adtech_agents.schemas import AuditReport, Evidence, Finding, FixedFinding, FixReport
from adtech_agents.tools.common import AuditContext, ToolError
from adtech_agents.tools.edit_code import replace_text
from adtech_agents.workflows import fix_workflow
from tests.conftest import MakeRepo
from tests.scripted_model import ScriptedModel, call, reply

ADS = "android/src/Ads.java"
CODE = '\t\tconfig = builder("hardcoded")\n\t\t\t\t.setAdUnitIds(ids);\n'


def test_replace_text_edits_one_exact_match(make_repo: MakeRepo) -> None:
    root = make_repo({ADS: CODE, "README.md": "x x\n"})
    context = AuditContext(repo_root=root, projects=[])
    provider = "\t\t\t\t.setMediationProvider(MAX)\n\t\t\t\t.setAdUnitIds"
    edit = replace_text(ADS, "\t\t\t\t.setAdUnitIds", provider, context)
    assert edit.line == 2
    assert (root / ADS).read_text().splitlines()[1] == "\t\t\t\t.setMediationProvider(MAX)"
    with pytest.raises(ToolError, match="does not occur"):
        replace_text(ADS, "builder( ", "", context)
    with pytest.raises(ToolError, match="occurs 2 times"):
        replace_text("README.md", "x", "y", context)
    with pytest.raises(ToolError, match="without '\\.\\.'"):
        replace_text("../outside.java", "x", "y", context)
    with pytest.raises(ToolError, match="must not be empty"):
        replace_text(ADS, "", "y", context)


def test_fix_findings_runs_the_agent_on_the_copy(
    make_repo: MakeRepo, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = make_repo({ADS: CODE})
    finding = Finding(
        rule_id="MAX-SDK-KEY-MISMATCH",
        subject=None,
        title="SDK key is not the MAX account's",
        severity="high",
        description="Hardcoded key.",
        evidence=[Evidence(file_path=ADS, line_start=1, line_end=1, description="key")],
        recommendation="Use BuildConfig.APPLOVIN_SDK_KEY.",
        verification_status="evidence_verified",
    )
    done = FixReport(
        summary="Read the key from BuildConfig.",
        fixed=[FixedFinding(rule_id="MAX-SDK-KEY-MISMATCH", change="key from BuildConfig")],
        not_fixed=[],
    )
    model = ScriptedModel(
        [
            call("read_file_lines", path=ADS, start_line=1, end_line=2),
            call(
                "replace_text",
                path=ADS,
                old_text='builder("hardcoded")',
                new_text="builder(BuildConfig.APPLOVIN_SDK_KEY)",
            ),
            reply(done.model_dump_json()),
        ]
    )
    report = AuditReport(summary="", findings=[finding], rejected_findings=[])
    ctx = Context.create(Config())
    try:
        result = asyncio.run(fix_workflow.fix_findings(root, report, ctx, model))
    finally:
        ctx.shutdown()
    assert result == done
    assert "builder(BuildConfig.APPLOVIN_SDK_KEY)" in (root / ADS).read_text()
    # The agent got the finding, and the edit's result came back to it
    assert "MAX-SDK-KEY-MISMATCH" in json.dumps(model.inputs[0])
    assert '"line":1' in json.dumps(model.inputs[2]).replace('\\"', '"')


def test_the_agent_has_only_the_read_and_edit_tools() -> None:
    agent = build_integration_agent("gpt-5-nano")
    names = {t.name for t in agent.tools if isinstance(t, FunctionTool)}
    assert names == {"search_code", "read_file_lines", "replace_text"}
    assert isinstance(agent.instructions, str)
    assert "Never write a key" in agent.instructions

from __future__ import annotations

import asyncio
import json

import pytest
from agents import Agent, FunctionTool

from adtech_agents.agents.max_audit_agent import AuditorMode, build_audit_agent
from adtech_agents.config import Config
from adtech_agents.context import Context
from adtech_agents.reference_data import load_reference_data
from adtech_agents.rules import RULES, Platform
from adtech_agents.schemas import AgentOutput, Evidence, Finding
from adtech_agents.tools.common import AuditContext
from adtech_agents.workflows import audit_max_integration_workflow as workflow
from tests.conftest import REFERENCE_DATA, MakeRepo
from tests.scripted_model import ScriptedModel, call, reply

SNAPSHOT = load_reference_data(REFERENCE_DATA)


def _tools(agent: Agent[AuditContext]) -> dict[str, str]:
    return {t.name: t.description for t in agent.tools if isinstance(t, FunctionTool)}


def _instructions(agent: Agent[AuditContext]) -> str:
    assert isinstance(agent.instructions, str)
    return agent.instructions


@pytest.mark.parametrize(
    ("platform", "own", "other"),
    [
        ("ios", ["MAX-SKADNETWORK-MISSING", "didHide", "*.swift"], ["onAdHidden", "setListener"]),
        ("android", ["MAX-STALE-ACTIVITY", "onAdHidden", "*.java"], ["didHide", "SKAdNetwork"]),
    ],
)
def test_platform_auditor_sees_only_its_platform(
    platform: Platform, own: list[str], other: list[str]
) -> None:
    agent = build_audit_agent("platform", (platform,), SNAPSHOT)
    instructions = _instructions(agent)
    for text in own:
        assert text in instructions
    for text in other:
        assert text not in instructions
    tools = _tools(agent)
    assert set(tools) == {"inspect_app_project", "search_code", "read_file_lines"}
    assert ("Podfile" in tools["inspect_app_project"]) == (platform == "ios")
    assert agent.model_settings.tool_choice == "inspect_app_project"


def test_platform_mode_takes_one_platform() -> None:
    with pytest.raises(ValueError, match="one platform"):
        build_audit_agent("platform", ("ios", "android"), SNAPSHOT)


def test_consolidated_auditor_has_both_platforms() -> None:
    agent = build_audit_agent("consolidated", ("android",), SNAPSHOT)
    instructions = _instructions(agent)
    for text in ["### iOS", "### Android", "didHide", "onAdHidden", "Android only", "iOS only"]:
        assert text in instructions
    assert "Podfile" in _tools(agent)["inspect_app_project"]
    assert "AndroidManifest.xml" in _tools(agent)["inspect_app_project"]


def test_baseline_gets_bare_rule_ids_and_our_requirements_but_no_procedure() -> None:
    agent = build_audit_agent("baseline", ("ios",), SNAPSHOT)
    instructions = _instructions(agent)
    assert "Find any AppLovin MAX integration errors" in instructions
    for rule in RULES:
        assert f"- {rule.rule_id}: " in instructions
        assert rule.title not in instructions
    requirements = instructions.split("## Requirements", 1)[1].split("## Rule ids", 1)[0]
    assert SNAPSHOT.latest_sdk_version in requirements
    assert SNAPSHOT.latest_android_sdk_version in requirements
    for text in ["- MAX-NETWORK-MISSING: ", "Unity Ads", "- MAX-CMP-MISSING: "]:
        assert text in requirements
    hints = ["Report when", "inspect_app_project", "didHide", "onAdHidden", "*.gradle", "*.swift"]
    for text in hints:
        assert text not in instructions
    assert set(_tools(agent)) == {"search_code", "read_file_lines"}
    assert agent.model_settings.tool_choice is None


def test_baseline_inspect_is_the_baseline_with_inspect_app_project_first() -> None:
    baseline = _instructions(build_audit_agent("baseline", ("ios",), SNAPSHOT))
    agent = build_audit_agent("baseline-inspect", ("ios",), SNAPSHOT)
    instructions = _instructions(agent)
    assert instructions.replace("Call inspect_app_project, then find", "Find").split() == (
        baseline.split()
    )
    assert set(_tools(agent)) == {"inspect_app_project", "search_code", "read_file_lines"}
    assert "Podfile" in _tools(agent)["inspect_app_project"]
    assert "AndroidManifest.xml" in _tools(agent)["inspect_app_project"]
    assert agent.model_settings.tool_choice == "inspect_app_project"


def _output(summary: str, findings: list[Finding]) -> str:
    return AgentOutput(summary=summary, findings=findings).model_dump_json()


def _finding(path: str) -> Finding:
    return Finding(
        rule_id="MAX-NETWORK-MISSING",
        subject="UnityAds",
        title="Unity Ads adapter missing",
        severity="medium",
        description="d",
        evidence=[Evidence(file_path=path, line_start=None, line_end=None, description="e")],
        recommendation="r",
        verification_status="evidence_verified",
    )


@pytest.mark.parametrize(
    ("mode", "runs"), [("platform", ["ios", "android"]), ("consolidated", [None])]
)
def test_routing_by_mode(
    make_repo: MakeRepo,
    monkeypatch: pytest.MonkeyPatch,
    mode: AuditorMode,
    runs: list[str | None],
) -> None:
    root = make_repo(
        {
            "ios/Podfile": "pod 'AppLovinSDK', '13.7.0'\n",
            "android/build.gradle": (
                "dependencies { implementation 'com.applovin:applovin-sdk:13.7.1' }\n"
            ),
            "android/src/main/AndroidManifest.xml": "<manifest/>\n",
        }
    )
    models: list[ScriptedModel] = []
    built: list[tuple[str, tuple[Platform, ...]]] = []

    def build_with_model(
        auditor: AuditorMode, platforms: tuple[Platform, ...], reference: object
    ) -> Agent[AuditContext]:
        built.append((auditor, platforms))
        path = "ios/Podfile" if platforms == ("ios",) else "android/build.gradle"
        model = ScriptedModel(
            [call("inspect_app_project"), reply(_output("Adapter missing.", [_finding(path)]))]
        )
        models.append(model)
        return build_audit_agent(auditor, platforms, SNAPSHOT).clone(model=model)

    monkeypatch.setattr(workflow, "build_audit_agent", build_with_model)
    ctx = Context.create(Config())
    try:
        report = asyncio.run(workflow.audit_max_integration(root, ctx, SNAPSHOT, mode))
    finally:
        ctx.shutdown()

    inspected = [json.dumps(model.inputs[1]) for model in models]
    if mode == "platform":
        assert built == [("platform", ("ios",)), ("platform", ("android",))]
        assert '\\"platform\\":\\"ios\\"' in inspected[0]
        assert '\\"platform\\":\\"android\\"' not in inspected[0]
        assert '\\"platform\\":\\"android\\"' in inspected[1]
        assert report.summary == "iOS: Adapter missing.\n\nAndroid: Adapter missing."
        assert [f.evidence[0].file_path for f in report.findings] == [
            "ios/Podfile",
            "android/build.gradle",
        ]
    else:
        assert built == [("consolidated", ("ios", "android"))]
        assert '\\"platform\\": \\"ios\\"' in inspected[0]
        assert '\\"platform\\": \\"android\\"' in inspected[0]
        assert report.summary == "Adapter missing."
    assert len(models) == len(runs)

from __future__ import annotations

import asyncio
import json

import pytest
from agents import Agent

from adtech_agents import chat_session
from adtech_agents.agents.max_chat_agent import ChatText
from adtech_agents.chat_session import ChatSession
from adtech_agents.config import Config
from adtech_agents.context import Context
from adtech_agents.tools import chat_tools
from adtech_agents.tools.chat_tools import AuditResult, ChatState
from adtech_agents.workflows.install_pods_workflow import InstallResult
from tests.scripted_model import ScriptedModel, call, reply


def test_conversation_keeps_history_across_messages(monkeypatch: pytest.MonkeyPatch) -> None:
    model = ScriptedModel(
        [
            call("audit_project", source="https://github.com/acme/puzzle"),
            reply("The Google adapter is missing. Open a pull request?"),
            call("install_pods", pods=["AppLovinMediationGoogleAdapter"]),
            reply("Opened https://github.com/acme/puzzle/pull/1"),
        ]
    )
    build = chat_session.build_max_chat_agent

    def build_with_model(text: ChatText, allow_local_paths: bool) -> Agent[ChatState]:
        return build(text, allow_local_paths).clone(model=model)

    async def fake_audit(state: ChatState, source: str) -> AuditResult:
        state.source = source
        return AuditResult(source=source, note="n", summary="Google adapter missing.", findings=[])

    async def fake_install(state: ChatState, pods: list[str]) -> InstallResult:
        assert state.source == "https://github.com/acme/puzzle"
        return InstallResult(pull_request_url=f"{state.source}/pull/1", diff="d")

    monkeypatch.setattr(chat_session, "build_max_chat_agent", build_with_model)
    monkeypatch.setattr(chat_tools, "audit_project", fake_audit)
    monkeypatch.setattr(chat_tools, "install", fake_install)

    ctx = Context.create(Config())
    session = ChatSession(ctx, allow_local_paths=False)

    async def converse() -> list[str]:
        return [
            await session.send("Audit https://github.com/acme/puzzle"),
            await session.send("Yes please"),
        ]

    replies = asyncio.run(converse())
    ctx.shutdown()

    assert replies == [
        "The Google adapter is missing. Open a pull request?",
        "Opened https://github.com/acme/puzzle/pull/1",
    ]
    history = json.dumps(model.inputs[2])
    earlier = [session.text.greeting, "Audit https://github.com/acme/puzzle", "adapter missing."]
    for text in earlier:
        assert json.dumps(text)[1:-1] in history
    assert "pull/1" in json.dumps(model.inputs[3])

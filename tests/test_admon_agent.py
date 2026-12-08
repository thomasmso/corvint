from __future__ import annotations

import asyncio
import json
from collections.abc import Coroutine, Iterator
from typing import Any

import pytest
from agents import FunctionTool

from adtech_agents import cli
from adtech_agents.agents.admon_agent import build_admon_agent
from adtech_agents.config import Config
from adtech_agents.context import Context
from adtech_agents.max_api.schemas import MaxAccount
from adtech_agents.schemas import AccountFact, AdMonAnswer
from adtech_agents.tools import max_api as tools
from adtech_agents.tools.common import ToolError
from adtech_agents.tools.max_api import AdMonContext, MaxApiUnavailable
from adtech_agents.workflows.ask_admon_workflow import ask_admon
from tests.real_world.max_account import FAKE_SDK_KEY, max_account, running_max_api
from tests.scripted_model import ScriptedModel, call, reply

API_KEY = "test-api-key"


@pytest.fixture(scope="module")
def account() -> MaxAccount:
    return max_account()


@pytest.fixture(scope="module")
def url(account: MaxAccount) -> Iterator[str]:
    with running_max_api(account, API_KEY) as url:
        yield url


@pytest.fixture
def ctx(url: str) -> AdMonContext:
    return AdMonContext(max_api_url=url, api_key=API_KEY)


def _android_app_id(account: MaxAccount) -> str:
    return next(app.id for app in account.apps if app.platform == "android")


def test_agent_has_the_max_api_tools_and_its_own_model() -> None:
    agent = build_admon_agent("gpt-5-nano")
    assert agent.model == "gpt-5-nano"
    assert {t.name for t in agent.tools if isinstance(t, FunctionTool)} == {
        "get_account",
        "check_sdk_key",
        "find_apps",
        "get_app",
        "list_ad_units",
        "get_ad_unit",
        "list_networks",
    }
    assert agent.output_type is AdMonAnswer


def test_default_model_is_the_weakest(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ADMON_MODEL", raising=False)
    assert Config().ADMON_MODEL == "gpt-5-nano"


def test_tools_never_return_the_sdk_key(ctx: AdMonContext, account: MaxAccount) -> None:
    app_id = _android_app_id(account)
    outputs = asyncio.run(
        _gather(
            tools.get_account(ctx),
            tools.find_apps(ctx, None, None),
            tools.get_app(ctx, app_id),
            tools.list_ad_units(ctx, app_id),
            tools.list_networks(ctx, app_id),
            tools.get_ad_unit(ctx, account.ad_units[0].id),
        )
    )
    assert all(FAKE_SDK_KEY not in output for output in outputs)
    assert json.loads(outputs[0]) == {"sdk_key_set": True, "sdk_key": tools.SDK_KEY_REDACTED}


async def _gather(*calls: Coroutine[Any, Any, str]) -> list[str]:
    return list(await asyncio.gather(*calls))


def test_check_sdk_key_compares_in_code(ctx: AdMonContext) -> None:
    assert json.loads(asyncio.run(tools.check_sdk_key(ctx, f" {FAKE_SDK_KEY}\n"))) == {
        "matches": True
    }
    assert json.loads(asyncio.run(tools.check_sdk_key(ctx, "YOUR_SDK_KEY"))) == {"matches": False}


def test_lookups(ctx: AdMonContext, account: MaxAccount) -> None:
    android = json.loads(asyncio.run(tools.find_apps(ctx, "android", None)))["apps"]
    assert [app["id"] for app in android] == [_android_app_id(account)]
    unit = account.ad_units[0]
    assert json.loads(asyncio.run(tools.get_ad_unit(ctx, unit.id))) == {
        "found": True,
        "ad_unit": unit.model_dump(),
    }
    missing = json.loads(asyncio.run(tools.get_ad_unit(ctx, "0000000000000000")))
    assert missing["found"] is False


@pytest.mark.parametrize("ad_unit_id", ["../account", "x/../../account", "%2E%2E/account"])
def test_ids_cannot_reach_another_endpoint(ctx: AdMonContext, ad_unit_id: str) -> None:
    output = asyncio.run(tools.get_ad_unit(ctx, ad_unit_id))
    assert json.loads(output)["found"] is False
    assert FAKE_SDK_KEY not in output


def test_empty_id_is_refused(ctx: AdMonContext) -> None:
    with pytest.raises(ToolError, match="must not be empty"):
        asyncio.run(tools.get_app(ctx, " "))


def test_wrong_api_key_and_unreachable_api_are_reported(url: str) -> None:
    wrong = AdMonContext(max_api_url=url, api_key="wrong")
    with pytest.raises(MaxApiUnavailable, match="rejected the API key"):
        asyncio.run(tools.get_account(wrong))
    gone = AdMonContext(max_api_url="http://127.0.0.1:9", api_key=API_KEY, timeout_seconds=2)
    with pytest.raises(MaxApiUnavailable, match="could not be reached"):
        asyncio.run(tools.get_account(gone))


def test_scripted_run_answers_from_the_account(url: str, account: MaxAccount) -> None:
    unit = next(u for u in account.ad_units if u.platform == "android")
    answer = AdMonAnswer(
        answer=f"{unit.id} is an enabled Android {unit.format} ad unit.",
        verdict="true",
        facts=[AccountFact(tool="get_ad_unit", object_id=unit.id, fact="android, enabled")],
    )
    model = ScriptedModel(
        [call("get_ad_unit", ad_unit_id=unit.id), reply(answer.model_dump_json())]
    )
    config = Config(MAX_API_KEY=API_KEY, MAX_API_URL=url)
    ctx = Context.create(config)
    try:
        result = asyncio.run(
            ask_admon(f"Claim: {unit.id} is an Android {unit.format} unit.", ctx, model=model)
        )
    finally:
        ctx.shutdown()
    assert result == answer
    tool_output = json.dumps(model.inputs[1], default=str)
    assert '\\"found\\": true' in tool_output
    assert FAKE_SDK_KEY not in tool_output
    assert API_KEY not in tool_output


def test_ask_needs_the_max_api_key() -> None:
    ctx = Context.create(Config(MAX_API_KEY=""))
    try:
        with pytest.raises(ValueError, match="MAX_API_KEY"):
            asyncio.run(ask_admon("Which ad units are there?", ctx))
    finally:
        ctx.shutdown()


def test_cli_ask_needs_the_max_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "load_dotenv", lambda *args, **kwargs: None)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.delenv("MAX_API_KEY", raising=False)
    assert cli.main(["admon", "ask", "Which ad units are there?"]) == 2

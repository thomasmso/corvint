from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from agents import Agent, FunctionTool
from agents.tool_context import ToolContext

from adtech_agents import board as board_module
from adtech_agents.agents.max_audit_agent import AuditorMode, build_audit_agent
from adtech_agents.board import Board, BoardError, BoardMessage, BoardSeat, render_board_section
from adtech_agents.config import Config
from adtech_agents.context import Context
from adtech_agents.reference_data import load_reference_data
from adtech_agents.rules import Platform
from adtech_agents.schemas import AccountFact, AdMonAnswer, AgentOutput, AuditReport
from adtech_agents.tools.board_tools import wait_for_reply_tool, with_board
from adtech_agents.tools.common import AuditContext
from adtech_agents.workflows import audit_max_integration_workflow as workflow
from adtech_agents.workflows.board_workflow import (
    BoardRun,
    Conversation,
    serve_admon,
    start_message,
)
from tests.conftest import REFERENCE_DATA, MakeRepo
from tests.real_world.max_account import FAKE_SDK_KEY, max_account, running_max_api
from tests.scripted_model import ScriptedModel, call, reply

SNAPSHOT = load_reference_data(REFERENCE_DATA)
API_KEY = "test-api-key"
READ_ACCOUNT = reply(
    AdMonAnswer(answer="Two apps with their ad units.", verdict=None, facts=[]).model_dump_json()
)


def _lines(path: Path) -> list[BoardMessage]:
    return [BoardMessage.model_validate_json(line) for line in path.read_text().splitlines()]


def test_posts_are_appended_to_the_file_and_read_by_recipient(tmp_path: Path) -> None:
    async def scenario() -> Board:
        board = Board(tmp_path / "board.jsonl", run_id="r1")
        await board.post("auditor", "admon", "question", "Which ad units exist?")
        await board.post("auditor", "all", "note", "Reading files: 3 hits")
        await board.post("admon", "auditor", "answer", "Two.", reply_to="m1")
        return board

    board = asyncio.run(scenario())
    saved = _lines(tmp_path / "board.jsonl")
    assert [(m.id, m.sender, m.kind) for m in saved] == [
        ("m1", "auditor", "question"),
        ("m2", "auditor", "note"),
        ("m3", "admon", "answer"),
    ]
    assert {m.run_id for m in saved} == {"r1"}
    assert [m.id for m in board.read("admon")] == ["m1"]
    assert [m.id for m in board.read("auditor")] == ["m3"]
    assert board.read("auditor", since="m3") == []


def test_board_refuses_empty_unknown_reply_and_overflow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(board_module, "MAX_MESSAGES", 2)

    async def scenario() -> None:
        board = Board(tmp_path / "board.jsonl")
        with pytest.raises(BoardError, match="empty"):
            await board.post("auditor", "admon", "question", " ")
        with pytest.raises(BoardError, match="no message m9"):
            await board.post("auditor", "admon", "answer", "x", reply_to="m9")
        await board.post("auditor", "admon", "question", "a")
        for _ in range(3):
            await board.post("auditor", "all", "note", "notes do not count")
        await board.post("admon", "auditor", "status", "statuses do not count", reply_to="m1")
        await board.post("auditor", "admon", "question", "b")
        with pytest.raises(BoardError, match="full"):
            await board.post("auditor", "admon", "question", "c")

    asyncio.run(scenario())


def test_wait_for_returns_the_reply_or_times_out(tmp_path: Path) -> None:
    async def scenario() -> tuple[object, object]:
        board = Board(tmp_path / "board.jsonl")
        question = await board.post("auditor", "admon", "question", "q")

        async def answer_later() -> None:
            await board.post("admon", "auditor", "status", "on it", reply_to=question.id)
            await asyncio.sleep(0.05)
            await board.post("admon", "auditor", "note", "looking it up")
            await board.post("admon", "auditor", "answer", "a", reply_to=question.id)

        task = asyncio.create_task(answer_later())
        found = await board.wait_for("auditor", 5, reply_to=question.id)
        await task
        missing = await board.wait_for("auditor", 0.05, reply_to="m1", start=len(board.messages))
        return found, missing

    found, missing = asyncio.run(scenario())
    assert isinstance(found, tuple)
    assert found[1].body == "a"
    assert missing is None


def test_wait_for_reply_says_when_the_other_member_is_still_working(tmp_path: Path) -> None:
    async def wait(board: Board, message_id: str) -> dict[str, Any]:
        args = json.dumps({"message_id": message_id, "timeout_seconds": 1})
        context = SimpleNamespace(board_seat=BoardSeat(board, "auditor"))
        tool_ctx = ToolContext(
            context, tool_name="wait_for_reply", tool_call_id="c1", tool_arguments=args
        )
        result: dict[str, Any] = json.loads(
            await wait_for_reply_tool.on_invoke_tool(tool_ctx, args)
        )
        return result

    async def scenario() -> tuple[dict[str, Any], dict[str, Any]]:
        board = Board(tmp_path / "board.jsonl")
        await board.post("auditor", "admon", "question", "unseen")
        await board.post("auditor", "admon", "question", "being looked up")
        await board.post("admon", "auditor", "status", "Looking this up.", reply_to="m2")
        return await wait(board, "m1"), await wait(board, "m2")

    unseen, working = asyncio.run(scenario())
    assert unseen == {"reply": None, "detail": "no reply within 1 s"}
    assert working["reply"] is None
    assert working["status"]["body"] == "Looking this up."
    assert "admon is still working on m2: call wait_for_reply again" in working["detail"]


def test_late_replies_skip_seen_replies_and_give_up_after_the_timeout(tmp_path: Path) -> None:
    async def scenario() -> tuple[list[str], list[BoardMessage], list[BoardMessage]]:
        board = Board(tmp_path / "board.jsonl")
        seat = BoardSeat(board, "auditor")
        await board.post("auditor", "admon", "question", "seen")
        await board.post("admon", "auditor", "answer", "a1", reply_to="m1")
        seat.seen.add("m2")
        await board.post("auditor", "admon", "question", "never answered")
        unanswered = [m.id for m in seat.unanswered()]
        late = await workflow._late_replies(seat, 0, 0.05)
        return unanswered, late, await workflow._late_replies(seat, len(board.messages), 1)

    unanswered, late, nothing_asked = asyncio.run(scenario())
    assert unanswered == ["m3"]
    assert late == []
    assert nothing_asked == []


def test_with_board_lists_the_other_members_and_adds_the_tools() -> None:
    agent = with_board(build_audit_agent("platform", ("android",), SNAPSHOT), "auditor")
    assert isinstance(agent.instructions, str)
    section = agent.instructions.split("## Message board", 1)[1]
    assert "- admon: AdMon" in section
    assert "- auditor:" not in section
    assert "Cannot see the app's code or any file" in section
    assert "AdMon cannot read the code" in section
    assert "character for character" in section
    names = {t.name for t in agent.tools if isinstance(t, FunctionTool)}
    assert {"post_message", "wait_for_reply", "read_messages", "search_code"} <= names
    assert "AdMon cannot read the code" not in render_board_section("admon")


def test_admon_answers_a_question_with_an_answer_not_a_verdict(tmp_path: Path) -> None:
    admon = ScriptedModel(
        [
            READ_ACCOUNT,
            reply(AdMonAnswer(answer="Which app?", verdict="unknown", facts=[]).model_dump_json()),
        ]
    )

    async def scenario(ctx: Context) -> BoardMessage:
        board = Board(tmp_path / "board.jsonl")
        run = BoardRun(board, "http://127.0.0.1:1", admon)
        task = asyncio.create_task(serve_admon(run, ctx, ["android"]))
        question = await board.post("auditor", "admon", "question", "What ad units exist?")
        found = await board.wait_for("auditor", 10, reply_to=question.id)
        task.cancel()
        assert found is not None
        return found[1]

    ctx = Context.create(Config(MAX_API_KEY=API_KEY))
    try:
        answer = asyncio.run(scenario(ctx))
    finally:
        ctx.shutdown()
    assert (answer.kind, answer.body) == ("answer", "Which app?")


def test_admon_checks_a_key_from_the_code(tmp_path: Path) -> None:
    key = "k" * 86
    answer = AdMonAnswer(answer=f"{key} is not it.", verdict="false", facts=[])
    admon = ScriptedModel(
        [READ_ACCOUNT, call("check_sdk_key", candidate=key), reply(answer.model_dump_json())]
    )

    async def scenario(url: str, ctx: Context) -> BoardMessage:
        board = Board(tmp_path / "board.jsonl")
        task = asyncio.create_task(serve_admon(BoardRun(board, url, admon), ctx, ["android"]))
        claim = await board.post("auditor", "admon", "claim", f"Claim: {key} is the SDK key.")
        found = await board.wait_for("auditor", 10, reply_to=claim.id)
        task.cancel()
        assert found is not None
        return found[1]

    with running_max_api(max_account(), API_KEY) as url:
        ctx = Context.create(Config(MAX_API_KEY=API_KEY))
        try:
            verdict = asyncio.run(scenario(url, ctx))
        finally:
            ctx.shutdown()
    assert verdict.body.startswith("false: ")
    assert key in json.dumps(admon.inputs[1])
    assert '"matches": false' in json.dumps(admon.inputs[2]).replace('\\"', '"')


def test_admon_keeps_its_read_of_the_account_and_its_last_exchanges() -> None:
    conversation = Conversation(kept=2)
    conversation.overview = [{"role": "user", "content": "start"}, _said("overview")]
    assert not conversation.empty
    for n in range(1, 4):
        task = conversation.task(f"q{n}")
        # what the run returns: its input, then the lookups and answer it added
        conversation.add(task, _result([*task, _said(f"a{n}")]))
    contents = [item.get("content") for item in conversation.task("q4")]
    assert contents == ["start", "overview", "q2", "a2", "q3", "a3", "q4"]


def _said(answer: str) -> Any:
    return {"role": "assistant", "content": answer}


def _result(items: list[Any]) -> Any:
    return cast(Any, SimpleNamespace(to_input_list=lambda: items))


def test_admon_is_told_what_is_audited() -> None:
    assert start_message(["ios", "android"]) == (
        "The run has started: an audit of the iOS and Android app. Read the account overview "
        "for ios, android now, before any question arrives."
    )


def _audit_with_admon(
    make_repo: MakeRepo,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    auditor_steps: Callable[[str], list[Any]],
) -> tuple[AuditReport, list[BoardMessage], ScriptedModel, ScriptedModel, str]:
    """
    An audit on the board against the mock MAX API; `auditor_steps(claim)` scripts the auditor.
    """
    root = make_repo(
        {
            "android/build.gradle": (
                "dependencies { implementation 'com.applovin:applovin-sdk:13.7.1' }\n"
            ),
            "android/src/main/AndroidManifest.xml": "<manifest/>\n",
        }
    )
    account = max_account()
    unit = next(u for u in account.ad_units if u.platform == "android" and u.format == "rewarded")
    claim = f"Claim: {unit.id} is the Android interstitial ad unit."
    auditor = ScriptedModel(auditor_steps(claim))
    answer = AdMonAnswer(
        answer=f"{unit.id} is a rewarded unit, not an interstitial.",
        verdict="false",
        facts=[AccountFact(tool="get_ad_unit", object_id=unit.id, fact="format rewarded")],
    )
    admon = ScriptedModel(
        [READ_ACCOUNT, call("get_ad_unit", ad_unit_id=unit.id), reply(answer.model_dump_json())]
    )

    def build_with_model(
        mode: AuditorMode, platforms: tuple[Platform, ...], reference: object
    ) -> Agent[AuditContext]:
        return build_audit_agent(mode, platforms, SNAPSHOT).clone(model=auditor)

    monkeypatch.setattr(workflow, "build_audit_agent", build_with_model)
    path = tmp_path / "board.jsonl"
    with running_max_api(account, API_KEY) as url:
        ctx = Context.create(Config(MAX_API_KEY=API_KEY))
        try:
            run = BoardRun(Board(path), url, admon)
            report = asyncio.run(
                workflow.audit_max_integration(root, ctx, SNAPSHOT, "platform", run)
            )
        finally:
            ctx.shutdown()
    board_text = path.read_text()
    assert FAKE_SDK_KEY not in board_text
    assert API_KEY not in board_text
    return report, _lines(path), auditor, admon, unit.id


def _output(summary: str) -> Any:
    return reply(AgentOutput(summary=summary, findings=[]).model_dump_json())


def test_audit_with_admon_on_the_board(
    make_repo: MakeRepo, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def steps(claim: str) -> list[Any]:
        return [
            call("inspect_app_project"),
            # m1-m3 are the spawn notes and AdMon's read of the account, m4 is inspect_app_project's
            call("post_message", to="admon", kind="claim", body=claim, refs=None, reply_to=None),
            call("wait_for_reply", message_id="m5", timeout_seconds=30),
            _output("Checked with AdMon."),
        ]

    report, messages, auditor, admon, unit_id = _audit_with_admon(
        make_repo, monkeypatch, tmp_path, steps
    )
    assert report.summary == "Checked with AdMon."
    assert [(m.sender, m.recipient, m.kind) for m in messages] == [
        ("auditor", "all", "note"),
        ("admon", "all", "note"),
        ("admon", "all", "note"),
        ("auditor", "all", "note"),
        ("auditor", "admon", "claim"),
        ("admon", "auditor", "status"),
        ("admon", "all", "note"),
        ("admon", "auditor", "verdict"),
    ]
    spawned, admon_spawned, overview = messages[:3]
    assert spawned.body == "Spawned for the Android audit on ScriptedModel"
    assert admon_spawned.body == "Spawned for this run on ScriptedModel"
    assert overview.body == "Read the account: Two apps with their ad units."
    assert spawned.waited_ms is None and overview.waited_ms is None
    status, note, verdict = messages[5:]
    assert status.reply_to == "m5"
    assert note.body.startswith("Looking up ad units in the MAX account")
    assert note.waited_ms is not None
    assert verdict.reply_to == "m5"
    assert verdict.body.startswith("false: ")
    assert verdict.refs[0].value == unit_id
    # One AdMon conversation: the claim follows its read of the account, which only it got
    assert "audit of the Android app" in json.dumps(admon.inputs[0])
    assert "Two apps with their ad units" in json.dumps(admon.inputs[1])
    assert "is the Android interstitial ad unit" in json.dumps(admon.inputs[1])
    # The auditor got AdMon's verdict back from wait_for_reply
    assert "rewarded unit, not an interstitial" in json.dumps(auditor.inputs[3])
    assert len(auditor.inputs) == 4


def test_auditor_that_finishes_without_waiting_revises_with_the_late_reply(
    make_repo: MakeRepo, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def steps(claim: str) -> list[Any]:
        return [
            call("inspect_app_project"),
            call("post_message", to="admon", kind="claim", body=claim, refs=None, reply_to=None),
            _output("Did not wait."),
            _output("Revised with AdMon's verdict."),
        ]

    report, messages, auditor, _, _ = _audit_with_admon(make_repo, monkeypatch, tmp_path, steps)
    assert report.summary == "Revised with AdMon's verdict."
    waiting = next(m for m in messages if m.body.startswith("Waiting"))
    assert waiting.body == "Waiting for the replies to m5"
    # The revision run continues the first one, with the verdict as data
    revision = json.dumps(auditor.inputs[3])
    assert "came after you finished" in revision
    assert "rewarded unit, not an interstitial" in revision
    assert "Did not wait." in revision

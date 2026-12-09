"""
`StepLogger`: one log line per model turn and tool call, plus a summary when the run ends. As each
tool call starts it also logs a readable line ("Searching the code for …") on `PROGRESS_LOGGER`,
which the quiet chat keeps showing.

Full prompts and responses stay out of the console; see `Config.LOG_AGENT_DATA` for those.
"""

from __future__ import annotations

import contextlib
import json
import logging
import time
from typing import Any

from agents import Agent, RunContextWrapper, RunHooks, Tool
from agents.items import ModelResponse, TResponseInputItem
from agents.models import get_default_model
from agents.run_context import AgentHookContext
from agents.tool_context import ToolContext

from adtech_agents.board import BoardError, BoardSeat
from adtech_agents.tools.common import AuditContext

MAX_ARGS_CHARS = 120
MAX_QUERY_CHARS = 60
PROGRESS_LOGGER = "adtech.progress"


class StepLogger(RunHooks[Any]):
    turn: int
    started: float

    def __init__(self, seat: BoardSeat | None = None, spawned: str | None = None) -> None:
        self.turn = 0
        self.started = time.monotonic()
        self.seat = seat
        """
        When set, each tool call (other than the board's own) is posted to the board as a note.
        """
        self.spawned = spawned
        """
        What the agent is for, e.g. "the Android audit": its start is posted to the board as a note.
        """
        self._tool_started: dict[str, float] = {}

    async def on_agent_start(self, context: AgentHookContext[Any], agent: Agent[Any]) -> None:
        self.started = time.monotonic()
        subject = context.context
        where = f" on {subject.repo_root.name}" if isinstance(subject, AuditContext) else ""
        logging.info(f"{agent.name}: started{where}")
        if self.seat is not None and self.spawned is not None:
            with contextlib.suppress(BoardError):
                await self.seat.board.post(
                    self.seat.member,
                    "all",
                    "note",
                    f"Spawned for {self.spawned} on {model_name(agent)}",
                )

    async def on_llm_start(
        self,
        context: RunContextWrapper[Any],
        agent: Agent[Any],
        system_prompt: str | None,
        input_items: list[TResponseInputItem],
    ) -> None:
        self.turn += 1

    async def on_llm_end(
        self,
        context: RunContextWrapper[Any],
        agent: Agent[Any],
        response: ModelResponse,
    ) -> None:
        usage = response.usage
        cached = usage.input_tokens_details.cached_tokens
        logging.info(
            f"turn {self.turn}  model  {usage.input_tokens} in ({cached} cached) / "
            f"{usage.output_tokens} out tokens [{model_name(agent)}]"
        )

    async def on_tool_start(
        self, context: RunContextWrapper[Any], agent: Agent[Any], tool: Tool
    ) -> None:
        args = context.tool_arguments if isinstance(context, ToolContext) else ""
        logging.getLogger(PROGRESS_LOGGER).info(describe_tool_call(tool.name, args))
        self._tool_started[_call_id(context, tool)] = time.monotonic()

    async def on_tool_end(
        self,
        context: RunContextWrapper[Any],
        agent: Agent[Any],
        tool: Tool,
        result: object,
    ) -> None:
        args = context.tool_arguments if isinstance(context, ToolContext) else ""
        if len(args) > MAX_ARGS_CHARS:
            args = args[:MAX_ARGS_CHARS] + "…"
        logging.info(f"turn {self.turn}  {tool.name}({args}) -> {_summarize(result)}")
        started = self._tool_started.pop(_call_id(context, tool), None)
        if self.seat is not None and tool.name not in BOARD_TOOL_NAMES:
            raw = context.tool_arguments if isinstance(context, ToolContext) else ""
            step = describe_tool_call(tool.name, raw).removesuffix("…")
            waited = None if started is None else round((time.monotonic() - started) * 1000)
            with contextlib.suppress(BoardError):
                await self.seat.board.post(
                    self.seat.member,
                    "all",
                    "note",
                    f"{step}: {_summarize(result)}",
                    waited_ms=waited,
                )

    async def on_agent_end(
        self, context: AgentHookContext[Any], agent: Agent[Any], output: Any
    ) -> None:
        findings = getattr(output, "findings", None)
        outcome = f"{len(findings)} findings" if findings is not None else "done"
        usage = context.usage
        logging.info(
            f"{agent.name}: {outcome} in {time.monotonic() - self.started:.1f}s "
            f"({usage.requests} model calls, {usage.total_tokens} tokens)"
        )


BOARD_TOOL_NAMES = frozenset({"post_message", "wait_for_reply", "read_messages"})


def model_name(agent: Agent[Any]) -> str:
    """
    The model an agent runs on, for pricing its turns: two agents share one log on the board.
    """
    model = agent.model
    if model is None:
        return get_default_model()
    if isinstance(model, str):
        return model
    name = getattr(model, "model", None)
    return name if isinstance(name, str) else type(model).__name__


def _call_id(context: RunContextWrapper[Any], tool: Tool) -> str:
    return context.tool_call_id if isinstance(context, ToolContext) else tool.name


def describe_tool_call(name: str, arguments: str) -> str:
    """
    A line for the publisher, e.g. `Reading PuzzleQuest/AppDelegate.swift, lines 1-40…`.
    """
    try:
        args = json.loads(arguments) if arguments else {}
    except ValueError:
        args = {}
    if not isinstance(args, dict):
        args = {}
    match name:
        case "inspect_app_project":
            return "Reading the dependency and configuration files…"
        case "search_code":
            query = _shown(args.get("query"), MAX_QUERY_CHARS)
            where = _shown(args["glob"], MAX_QUERY_CHARS) if args.get("glob") else "the code"
            return f'Searching {where} for "{query}"…'
        case "read_file_lines":
            path = _shown(args.get("path"), MAX_ARGS_CHARS)
            return f"Reading {path}, lines {args.get('start_line')}-{args.get('end_line')}…"
        case "replace_text":
            return f"Editing {_shown(args.get('path'), MAX_ARGS_CHARS)}…"
        case "get_account" | "check_sdk_key":
            return "Checking the SDK key in the MAX account…"
        case "find_apps" | "get_app":
            return "Looking up the app in the MAX account…"
        case "list_ad_units" | "get_ad_unit":
            return "Looking up ad units in the MAX account…"
        case "list_networks":
            return "Looking up mediation networks in the MAX account…"
        case "post_message":
            return "Posting on the message board…"
        case "wait_for_reply":
            return "Waiting for a reply on the message board…"
        case "read_messages":
            return "Reading the message board…"
        case _:
            return f"Running {name}…"


def _shown(value: object, limit: int) -> str:
    """
    A model-chosen argument made safe to print: the model reads untrusted repository content, so
    control characters (terminal escapes, newlines) are replaced and long values cut.
    """
    text = "".join(c if c.isprintable() else "?" for c in str(value))
    return text if len(text) <= limit else text[:limit] + "…"


def _summarize(result: object) -> str:
    """
    Short description of a tool result, e.g. `3 hits` or `20 lines`.
    """
    text = str(result)
    if text.startswith("error:"):
        return text
    try:
        data = json.loads(text)
    except ValueError:
        return f"{len(text)} chars"
    if not isinstance(data, dict):
        return f"{len(text)} chars"
    if "hits" in data:
        return f"{len(data['hits'])} hits" + (" (truncated)" if data.get("truncated") else "")
    if "lines" in data:
        return f"{len(data['lines'])} of {data.get('total_lines')} lines"
    if "dependencies" in data:
        return f"{len(data['dependencies'])} AppLovin dependencies"
    for key in ("apps", "ad_units", "networks"):
        if isinstance(data.get(key), list):
            return f"{len(data[key])} {key.replace('_', ' ')}"
    if data.get("found") is False:
        return "not in the account"
    if "matches" in data:
        return "matches" if data["matches"] else "does not match"
    return f"{len(text)} chars"

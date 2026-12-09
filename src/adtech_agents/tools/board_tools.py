"""
Board tools, the same for every member: post a message, wait for the reply to one, read messages.
The member's seat comes from the run context (`board_seat` on `AuditContext` or `AdMonContext`),
so a member can only post as itself.
"""

from __future__ import annotations

import json
from typing import Any, Literal

from agents import Agent, RunContextWrapper, function_tool

from adtech_agents.board import (
    BoardError,
    BoardMessage,
    BoardSeat,
    MemberName,
    Recipient,
    Ref,
    render_board_section,
)
from adtech_agents.tools.common import ToolError, tool_error

MAX_WAIT_SECONDS = 180


def _seat(ctx: RunContextWrapper[Any]) -> BoardSeat:
    seat = getattr(ctx.context, "board_seat", None)
    if not isinstance(seat, BoardSeat):
        raise ToolError("this run has no message board")
    return seat


def shown(message: BoardMessage) -> dict[str, Any]:
    """
    A message as the model sees it.
    """
    return message.model_dump(exclude={"run_id", "waited_ms"})


@function_tool(name_override="post_message", failure_error_function=tool_error)
async def post_message_tool(
    ctx: RunContextWrapper[Any],
    to: Recipient,
    kind: Literal["question", "claim", "answer", "verdict"],
    body: str,
    refs: list[Ref] | None,
    reply_to: str | None,
) -> str:
    """
    Post a message on the board; returns its ID (use it with wait_for_reply).

    Args:
        to: A member's name, or "all".
        kind: "question" or "claim" to ask; "answer" or "verdict" to reply.
        body: The message, plain text.
        refs: What it is about, or null: rule IDs, repo files ("path" or "path:start-end"), or
            account objects (app or ad unit IDs).
        reply_to: The ID of the message this answers, or null.
    """
    seat = _seat(ctx)
    if to == seat.member:
        raise ToolError("you cannot post to yourself")
    try:
        message = await seat.board.post(seat.member, to, kind, body, refs, reply_to)
    except BoardError as exc:
        raise ToolError(str(exc)) from exc
    return json.dumps({"id": message.id})


@function_tool(name_override="wait_for_reply", failure_error_function=tool_error)
async def wait_for_reply_tool(
    ctx: RunContextWrapper[Any], message_id: str, timeout_seconds: int
) -> str:
    """
    Wait for the reply to one of your messages. If none came in time, the result says whether
    the other member is still working on it.

    Args:
        message_id: The ID post_message returned.
        timeout_seconds: How long to wait (at most 180).
    """
    seat = _seat(ctx)
    if not any(m.id == message_id and m.sender == seat.member for m in seat.board.messages):
        raise ToolError(f"you posted no message {message_id}")
    timeout = min(max(timeout_seconds, 1), MAX_WAIT_SECONDS)
    found = await seat.board.wait_for(seat.member, timeout, reply_to=message_id)
    if found is not None:
        seat.seen.add(found[1].id)
        return json.dumps({"reply": shown(found[1])})
    status = seat.board.status_of(message_id)
    if status is None:
        return json.dumps({"reply": None, "detail": f"no reply within {timeout} s"})
    return json.dumps(
        {
            "reply": None,
            "status": shown(status),
            "detail": (
                f"no reply within {timeout} s; {status.sender} is still working on "
                f"{message_id}: call wait_for_reply again to get the reply"
            ),
        }
    )


@function_tool(name_override="read_messages", failure_error_function=tool_error)
async def read_messages_tool(ctx: RunContextWrapper[Any], since: str | None) -> str:
    """
    Messages to you or to all from other members, oldest first.

    Args:
        since: Only messages after this message ID, or null for all.
    """
    seat = _seat(ctx)
    messages = seat.board.read(seat.member, since)
    seat.seen.update(m.id for m in messages)
    return json.dumps({"messages": [shown(m) for m in messages]})


BOARD_TOOLS = [post_message_tool, wait_for_reply_tool, read_messages_tool]


def with_board[T](agent: Agent[T], member: MemberName) -> Agent[T]:
    """
    `agent` with the board tools and a prompt section on who else is on the board.
    """
    if not isinstance(agent.instructions, str):
        raise TypeError("with_board needs string instructions")
    return agent.clone(
        instructions=f"{agent.instructions}\n\n{render_board_section(member)}\n",
        tools=[*agent.tools, *BOARD_TOOLS],
    )

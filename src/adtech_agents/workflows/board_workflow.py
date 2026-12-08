"""
AdMon's place on the message board: answer every question or claim to it until the run ends.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import openai
from agents import AgentsException, Model

from adtech_agents.board import Board, BoardError, BoardMessage, BoardSeat, Ref
from adtech_agents.context import Context
from adtech_agents.workflows.ask_admon_workflow import ask_admon


@dataclass(frozen=True)
class BoardRun:
    """
    What an audit needs to run with the board: the board, and where AdMon reads the account.
    """

    board: Board
    max_api_url: str | None = None
    admon_model: str | Model | None = None


async def serve_admon(run: BoardRun, ctx: Context) -> None:
    """
    Answer each question or claim to AdMon (or to all), in order, until cancelled.
    """
    seat = BoardSeat(run.board, "admon")
    cursor = 0
    while True:
        found = await run.board.wait_for("admon", None, start=cursor)
        if found is None:
            continue
        index, message = found
        cursor = index + 1
        if message.kind not in ("question", "claim"):
            continue
        try:
            await _answer(message, seat, run, ctx)
        except BoardError as exc:
            logging.warning(f"AdMon stops answering: {exc}")
            return


async def _answer(message: BoardMessage, seat: BoardSeat, run: BoardRun, ctx: Context) -> None:
    await seat.board.post(
        "admon",
        message.sender,
        "status",
        "Looking this up in the MAX account; each account request can take several seconds.",
        reply_to=message.id,
    )
    try:
        answer = await ask_admon(
            _as_question(message), ctx, run.max_api_url, run.admon_model, seat=seat
        )
    except (AgentsException, openai.APIError) as exc:
        logging.warning(f"AdMon could not answer {message.id}: {exc}")
        await seat.board.post(
            "admon",
            message.sender,
            "answer",
            f"AdMon could not answer ({type(exc).__name__}).",
            reply_to=message.id,
        )
        return
    refs = [
        Ref(type="account", value=fact.object_id or "account", detail=f"{fact.tool}: {fact.fact}")
        for fact in answer.facts
    ]
    if message.kind != "claim" or answer.verdict is None:
        await seat.board.post(
            "admon", message.sender, "answer", answer.answer, refs, reply_to=message.id
        )
    else:
        body = f"{answer.verdict}: {answer.answer}"
        await seat.board.post("admon", message.sender, "verdict", body, refs, reply_to=message.id)


def _as_question(message: BoardMessage) -> str:
    refs = "".join(
        f"\n- {ref.type} {ref.value}" + (f": {ref.detail}" if ref.detail else "")
        for ref in message.refs
    )
    return (
        f"{message.kind.capitalize()} from {message.sender} on the message board "
        f"(message {message.id}):\n{message.body}" + (f"\nAbout:{refs}" if refs else "")
    )

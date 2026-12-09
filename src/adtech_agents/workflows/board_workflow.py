"""
AdMon's place on the message board: read the account when the run starts, then answer every
question or claim to it until the run ends.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field

import openai
from agents import AgentsException, Model, RunResult, TResponseInputItem

from adtech_agents.board import Board, BoardError, BoardMessage, BoardSeat, Ref
from adtech_agents.context import Context
from adtech_agents.rules import PLATFORM_NAMES, Platform
from adtech_agents.schemas import AdMonAnswer
from adtech_agents.workflows.ask_admon_workflow import run_admon


@dataclass(frozen=True)
class BoardRun:
    """
    What an audit needs to run with the board: the board, and where AdMon reads the account.
    """

    board: Board
    max_api_url: str | None = None
    admon_model: str | Model | None = None


SPAWNED = "this run"


@dataclass
class Conversation:
    """
    AdMon's context on the board: its read of the account, then its last `kept` exchanges (a
    question, the lookups it led to and the answer). Older exchanges leave AdMon's context, not
    the board, so a long run neither outgrows the model's context nor re-sends every old lookup
    on each turn.
    """

    kept: int
    overview: list[TResponseInputItem] = field(default_factory=list)
    exchanges: list[list[TResponseInputItem]] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not self.overview and not self.exchanges

    def task(self, message: str) -> list[TResponseInputItem]:
        """
        What AdMon gets for `message`: the overview, the kept exchanges, then the message.
        """
        recent = self.exchanges[max(0, len(self.exchanges) - self.kept) :]
        return [*self.overview, *(item for e in recent for item in e), _user(message)]

    def add(self, task: list[TResponseInputItem], result: RunResult) -> None:
        """
        Keep the exchange `result` added to `task`: its message and everything after.
        """
        self.exchanges.append(result.to_input_list()[len(task) - 1 :])
        del self.exchanges[: max(0, len(self.exchanges) - self.kept)]


def start_message(platforms: Sequence[Platform]) -> str:
    names = " and ".join(PLATFORM_NAMES[p] for p in platforms)
    return (
        f"The run has started: an audit of the {names} app. Read the account overview for "
        f"{', '.join(platforms)} now, before any question arrives."
    )


async def serve_admon(run: BoardRun, ctx: Context, platforms: Sequence[Platform]) -> None:
    """
    Read the account for the audited `platforms`, then answer each question or claim to AdMon
    (or to all), in order, until cancelled. It is one conversation (`Conversation`).
    """
    seat = BoardSeat(run.board, "admon")
    conversation = Conversation(ctx.config.ADMON_KEPT_EXCHANGES)
    try:
        await _read_account(seat, run, ctx, platforms, conversation)
        cursor = 0
        while True:
            found = await run.board.wait_for("admon", None, start=cursor)
            if found is None:
                continue
            index, message = found
            cursor = index + 1
            if message.kind in ("question", "claim"):
                await _answer(message, seat, run, ctx, conversation)
    except BoardError as exc:
        logging.warning(f"AdMon stops answering: {exc}")


async def _read_account(
    seat: BoardSeat,
    run: BoardRun,
    ctx: Context,
    platforms: Sequence[Platform],
    conversation: Conversation,
) -> None:
    task = start_message(platforms)
    try:
        result = await run_admon(task, ctx, run.max_api_url, run.admon_model, seat, SPAWNED)
    except (AgentsException, openai.APIError) as exc:
        logging.warning(f"AdMon could not read the account: {exc}")
        return
    overview = result.final_output_as(AdMonAnswer).answer
    await seat.board.post("admon", "all", "note", f"Read the account: {overview}")
    conversation.overview = result.to_input_list()


async def _answer(
    message: BoardMessage,
    seat: BoardSeat,
    run: BoardRun,
    ctx: Context,
    conversation: Conversation,
) -> None:
    await seat.board.post(
        "admon",
        message.sender,
        "status",
        "Looking this up in the MAX account; each account request can take several seconds.",
        reply_to=message.id,
    )
    spawned = SPAWNED if conversation.empty else None
    task = conversation.task(_as_question(message))
    try:
        result = await run_admon(task, ctx, run.max_api_url, run.admon_model, seat, spawned)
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
    conversation.add(task, result)
    answer = result.final_output_as(AdMonAnswer)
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


def _user(content: str) -> TResponseInputItem:
    return {"role": "user", "content": content}


def _as_question(message: BoardMessage) -> str:
    refs = "".join(
        f"\n- {ref.type} {ref.value}" + (f": {ref.detail}" if ref.detail else "")
        for ref in message.refs
    )
    return (
        f"{message.kind.capitalize()} from {message.sender} on the message board "
        f"(message {message.id}):\n{message.body}" + (f"\nAbout:{refs}" if refs else "")
    )

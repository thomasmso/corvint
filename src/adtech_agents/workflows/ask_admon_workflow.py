"""
`ask_admon`: one question or claim to AdMon, answered from the MAX account. `run_admon` is one
turn of a longer conversation with AdMon, as on the message board.
"""

from __future__ import annotations

from agents import Model, RunConfig, Runner, RunResult, TResponseInputItem

from adtech_agents.agents.admon_agent import build_admon_agent
from adtech_agents.board import BoardSeat
from adtech_agents.context import Context
from adtech_agents.schemas import AdMonAnswer
from adtech_agents.step_logger import StepLogger
from adtech_agents.tools.max_api import AdMonContext


async def ask_admon(
    question: str,
    ctx: Context,
    max_api_url: str | None = None,
    model: str | Model | None = None,
    seat: BoardSeat | None = None,
) -> AdMonAnswer:
    """
    Ask AdMon; `model` defaults to `Config.ADMON_MODEL`, `max_api_url` to `Config.MAX_API_URL`.
    With `seat`, each MAX API lookup is posted to the board as a note.
    """
    result = await run_admon(question, ctx, max_api_url, model, seat)
    return result.final_output_as(AdMonAnswer)


async def run_admon(
    task: str | list[TResponseInputItem],
    ctx: Context,
    max_api_url: str | None = None,
    model: str | Model | None = None,
    seat: BoardSeat | None = None,
    spawned: str | None = None,
) -> RunResult:
    """
    AdMon on `task`, a question or a conversation ending in one (`result.to_input_list()` of the
    previous turn plus the next message). With `spawned`, its start is posted to the board.
    """
    config = ctx.config
    if not config.MAX_API_KEY:
        raise ValueError("MAX_API_KEY is not set: AdMon sends it with every MAX API request")
    return await Runner.run(
        build_admon_agent(model or config.ADMON_MODEL),
        task,
        context=AdMonContext(
            max_api_url=max_api_url or config.MAX_API_URL,
            api_key=config.MAX_API_KEY,
            timeout_seconds=config.HTTP_TIMEOUT_SECONDS,
            board_seat=seat,
        ),
        max_turns=config.ADMON_MAX_TURNS,
        hooks=StepLogger(seat, spawned),
        run_config=RunConfig(tracing_disabled=True),
    )

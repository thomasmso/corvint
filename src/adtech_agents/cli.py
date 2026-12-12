"""
`adtech` command line: `chat` with the agent, `audit` one repository, `eval` the fixture suite,
`install` pods through a pull request, `max-api serve` the mock MAX API, or `admon ask` AdMon
about the MAX account.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
import webbrowser
from collections.abc import Sequence
from pathlib import Path

import openai
from agents import AgentsException
from agents import _debug as agents_debug
from dotenv import find_dotenv, load_dotenv
from pydantic import ValidationError

from adtech_agents.agents.max_audit_agent import AUDITOR_MODES
from adtech_agents.board import Board
from adtech_agents.chat_session import ChatSession
from adtech_agents.config import Config
from adtech_agents.context import Context
from adtech_agents.evals import render_scores, run_suite, save_results
from adtech_agents.github_app import GitHubError
from adtech_agents.max_api.schemas import MaxAccount
from adtech_agents.max_api.server import make_server
from adtech_agents.panel.server import make_panel_server
from adtech_agents.project_changes import ChangeError
from adtech_agents.reference_data import (
    ADAPTER_PODS,
    ReferenceDataError,
    load_reference_data,
)
from adtech_agents.step_logger import PROGRESS_LOGGER
from adtech_agents.tools.inspect_app_project import SDK_POD, UnsupportedProjectError
from adtech_agents.workflows.ask_admon_workflow import ask_admon
from adtech_agents.workflows.audit_max_integration_workflow import audit_max_integration
from adtech_agents.workflows.board_workflow import BoardRun
from adtech_agents.workflows.install_pods_workflow import install_pods
from adtech_agents.workspace import WorkspaceError


def main(argv: Sequence[str] | None = None) -> int:
    # Load .env file
    load_dotenv(find_dotenv(usecwd=True))
    args = build_parser().parse_args(argv)
    config = Config()

    # The chat shows its own progress lines; per-request logs would bury the conversation
    quiet = args.command == "chat" and not args.verbose
    logging.basicConfig(
        level=logging.WARNING if quiet else config.LOG_LEVEL, format=config.LOG_FORMAT
    )
    if quiet:
        # Except the auditor's readable steps, printed like the chat's other progress lines
        progress = logging.getLogger(PROGRESS_LOGGER)
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(logging.Formatter("\n%(message)s"))
        progress.addHandler(handler)
        progress.setLevel(logging.INFO)
        progress.propagate = False
    if config.LOG_AGENT_DATA:
        agents_debug.DONT_LOG_MODEL_DATA = False
        agents_debug.DONT_LOG_TOOL_DATA = False
        logging.getLogger("openai.agents").setLevel(logging.DEBUG)

    logging.info(f"Starting {args.command}: args={vars(args)} config={config}")

    # TODO: Integrate OpenRouter
    if args.command in ("audit", "eval", "chat", "admon") and not config.OPENAI_API_KEY:
        logging.error("OPENAI_API_KEY is not set. Copy .env.example to .env and add your key.")
        return 2

    ctx = Context.create(config)
    try:
        return _run(args, ctx)
    finally:
        ctx.shutdown()


def _run(args: argparse.Namespace, ctx: Context) -> int:
    match args.command:
        case "chat":
            asyncio.run(_chat(ctx))
            return 0
        case "audit":
            board = None
            if args.board is not None:
                if not ctx.config.MAX_API_KEY:
                    logging.error("MAX_API_KEY is not set: AdMon needs it on the message board.")
                    return 2
                board = BoardRun(Board(args.board), args.max_api, args.admon_model)
                logging.info(f"Message board: {args.board} (run {board.board.run_id})")
            try:
                reference_data = (
                    load_reference_data(args.reference_data) if args.reference_data else None
                )
                report = asyncio.run(
                    audit_max_integration(args.repo, ctx, reference_data, args.auditor, board)
                )
            except (UnsupportedProjectError, ReferenceDataError, OSError, ValidationError) as exc:
                logging.error(f"Cannot audit: {exc}")
                return 1
            print(report.model_dump_json(indent=2))
            return 0
        case "eval":
            scores = asyncio.run(run_suite(ctx, args.auditor))
            print(render_scores(scores))
            path = save_results(scores, ctx.config.EVAL_RESULTS_DIR, args.auditor)
            logging.info(f"Saved eval results to {path}")
            return 1 if any(score.error for score in scores) else 0
        # If want to test manually install pods (debugging shortcut essentially)
        case "install":
            try:
                result = install_pods(
                    args.repo, args.pod, ctx, on_step=lambda step: logging.info(f"Step: {step}")
                )
            except (ReferenceDataError, GitHubError, WorkspaceError, ChangeError) as exc:
                logging.error(f"Cannot install: {exc}")
                return 1
            if result.pull_request_url is None:
                print("Nothing to change: every pod already allows its newest version.")
            else:
                print(result.diff)
                if result.build is not None:
                    print(result.build.summary)
                    if result.build.log_tail:
                        print(result.build.log_tail)
                kind = "a draft pull request" if result.draft else "a pull request"
                print(f"Opened {kind}: {result.pull_request_url}")
            return 0
        case "max-api":
            return _serve_max_api(args, ctx.config)
        case "panel":
            return _serve_panel(args, ctx.config)
        case "admon":
            if not ctx.config.MAX_API_KEY:
                logging.error("MAX_API_KEY is not set: AdMon sends it with every MAX API request.")
                return 2
            try:
                answer = asyncio.run(ask_admon(args.question, ctx, args.max_api, args.model))
            except (AgentsException, openai.APIError) as exc:
                logging.error(f"AdMon failed: {exc}")
                return 1
            print(answer.model_dump_json(indent=2))
            return 0
        case _:
            logging.error(f"Unknown command: {args.command}")
            return 2


def _serve_max_api(args: argparse.Namespace, config: Config) -> int:
    if not config.MAX_API_KEY:
        logging.error("MAX_API_KEY is not set: the mock MAX API accepts only requests with it.")
        return 2
    try:
        account = MaxAccount.load(args.account)
    except (OSError, ValidationError) as exc:
        logging.error(f"Cannot load the account: {exc}")
        return 1
    latency = config.MAX_API_LATENCY_SECONDS if args.latency_ms is None else args.latency_ms / 1000
    server = make_server(account, config.MAX_API_KEY, args.host, args.port, latency)
    host, port = server.server_address[:2]
    logging.info(f"Mock MAX API at http://{host!s}:{port} ({latency:g} s per request)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def _serve_panel(args: argparse.Namespace, config: Config) -> int:
    try:
        server = make_panel_server(config, args.port)
    except OSError as exc:
        logging.error(f"Cannot start the panel: {exc}")
        return 1
    url = f"http://127.0.0.1:{server.port}"
    logging.info(f"Control panel at {url}")
    if not (config.PANEL_DIST / "index.html").is_file():
        logging.warning("The page is not built yet: cd panel && npm install && npm run build")
    if args.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.launcher.stop_all()
        server.server_close()
    return 0


async def _chat(ctx: Context) -> None:
    async def show_progress(line: str) -> None:
        print(f"\n{line}", flush=True)

    session = ChatSession(ctx, allow_local_paths=True, on_progress=show_progress)
    print(f"{session.text.greeting}\n{session.text.terminal_quit_hint}")
    while True:
        try:
            message = (await asyncio.to_thread(input, "\n> ")).strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if message.lower() in ("exit", "quit"):
            return
        if not message:
            continue
        try:
            reply = await session.send(message)
        except (AgentsException, openai.APIError) as exc:
            logging.error(f"The agent failed: {exc}")
            continue
        print(f"\n{reply}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    subparser = parser.add_subparsers(dest="command", required=True)

    chat = subparser.add_parser(
        "chat", help="Talk with the agent: audit a project, then open a pull request with pods."
    )
    chat.add_argument(
        "--verbose", action="store_true", help="Also log HTTP requests and every agent step."
    )

    audit = subparser.add_parser("audit", help="Audit one repository; prints the report as JSON.")
    audit.add_argument("--repo", type=Path, required=True)
    audit.add_argument(
        "--reference-data",
        type=Path,
        help="Saved reference data (e.g. tests/evals/reference_data.json) instead of fetching the "
        "newest versions and SKAdNetwork IDs.",
    )
    _add_auditor_argument(audit)
    audit.add_argument(
        "--board",
        type=Path,
        help="Share a message board (this JSONL file, appended to) with AdMon, which reads the "
        "MAX account (needs MAX_API_KEY).",
    )
    audit.add_argument("--max-api", help="MAX API URL for AdMon (default MAX_API_URL).")
    audit.add_argument("--admon-model", help="AdMon's model (default ADMON_MODEL, gpt-5-nano).")

    evaluate = subparser.add_parser("eval", help="Run every fixture eval case (calls the model).")
    _add_auditor_argument(evaluate)

    install = subparser.add_parser(
        "install", help="Install or update pods and open a pull request (GitHub App, see README)."
    )
    install.add_argument("--repo", required=True, help="Local git repository or GitHub URL.")
    install.add_argument(
        "--pod", action="append", required=True, choices=[SDK_POD, *ADAPTER_PODS.values()]
    )

    max_api = subparser.add_parser("max-api", help="The mock MAX API.")
    max_api_commands = max_api.add_subparsers(dest="max_api_command", required=True)
    serve = max_api_commands.add_parser(
        "serve", help="Serve one account from a JSON file until interrupted (needs MAX_API_KEY)."
    )
    serve.add_argument(
        "--account",
        type=Path,
        required=True,
        help="The account as JSON, e.g. from `python -m tests.real_world max-account`.",
    )
    serve.add_argument("--host", default=Config.MAX_API_HOST)
    serve.add_argument("--port", type=int, default=Config.MAX_API_PORT)
    serve.add_argument(
        "--latency-ms",
        type=int,
        help=f"Wait per request (default {Config.MAX_API_LATENCY_SECONDS * 1000:g}).",
    )

    panel = subparser.add_parser(
        "panel",
        help="The internal control panel: start end-to-end runs, watch them live, browse Harbor "
        "jobs (run from the repository root).",
    )
    panel.add_argument("--port", type=int, default=Config.PANEL_PORT)
    panel.add_argument("--open", action="store_true", help="Open it in the browser.")

    admon = subparser.add_parser("admon", help="AdMon, which reads the MAX account.")
    admon_commands = admon.add_subparsers(dest="admon_command", required=True)
    ask = admon_commands.add_parser(
        "ask", help="Ask a question or check a claim about the account; prints the answer as JSON."
    )
    ask.add_argument("question")
    ask.add_argument("--max-api", help="MAX API URL (default MAX_API_URL or the local mock).")
    ask.add_argument("--model", help="AdMon's model (default ADMON_MODEL, gpt-5-nano).")

    return parser


def _add_auditor_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--auditor",
        choices=AUDITOR_MODES,
        default="platform",
        help="platform: one auditor per detected platform (default); consolidated: one auditor "
        "for iOS and Android; baseline: bare rule ids, our requirements and code search only, no "
        "procedure or rule titles; baseline-inspect: baseline plus inspect_app_project.",
    )


if __name__ == "__main__":
    raise SystemExit(main())

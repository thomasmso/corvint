"""
Corvint as a Harbor installed agent: installs this checkout into the task container and runs
`adtech audit` on `/app`, writing the report where the verifier reads it.

    --ak auditor=platform|consolidated|baseline|baseline-inspect   (default platform)
    --ak reference_data=<path>                   (default tests/evals/reference_data.json)
    --ak board=true                              (the board suite: audit with the message board)
    --ak admon_model=<model>                     (with the board; default Config.ADMON_MODEL)
    -m openai/<model>                            (default: the openai-agents default model)

With the board, the agent starts the mock MAX API on the task's `/max/account.json` like
`AdMonAgent` does, and the audit's AdMon member asks it.

The model is always recorded in Harbor's results (`agent_info.model_info`), also without `-m`,
with the token counts from the audit log and their cost in USD at the prices in LiteLLM's model
table (`litellm.model_cost`, the version pinned in uv.lock; cached input at its own price), each
model's turns at its own prices.

The OpenAI key is OPENAI_API_KEY from `--ae`, the environment or this checkout's `.env`. The
auditor's fixed task is used; Harbor's instruction is for agents without one.

`AdMonAgent` (`-a tests.harbor_eval.agent:AdMonAgent`) runs the AdMon suite the same way: it
starts the mock MAX API on the task's `/max/account.json` (no latency, a random API key per
trial) and asks AdMon the question from the instruction. `-m` sets AdMon's model (default
`Config.ADMON_MODEL`).
"""

from __future__ import annotations

import secrets
import shlex
import subprocess
import tempfile
from importlib.metadata import version
from pathlib import Path
from typing import Any, override

from agents.models.default_models import get_default_model
from dotenv import dotenv_values
from harbor.agents.installed.base import BaseInstalledAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

from adtech_agents.agents.max_audit_agent import AUDITOR_MODES
from adtech_agents.config import Config
from adtech_agents.usage import cost_usd, usage_by_model

REPO_ROOT = Path(__file__).resolve().parents[2]
VENV = "/installed-agent/venv"
DEFAULT_REFERENCE_DATA = REPO_ROOT / "tests/evals/reference_data.json"
REFERENCE_DATA = "/installed-agent/reference_data.json"
REPORT = "/logs/agent/report.json"
AUDIT_LOG = "/logs/agent/audit.log"
ANSWER = "/logs/agent/answer.json"
ADMON_LOG = "/logs/agent/admon.log"
MAX_API_LOG = "/logs/agent/max_api.log"
MAX_API_PORT = 8765
MAX_API_URL = f"http://127.0.0.1:{MAX_API_PORT}"
BOARD = "/logs/agent/board.jsonl"


class CorvintAgent(BaseInstalledAgent):
    log_name = "audit.log"
    """
    The run's log under the trial's agent logs, with one line per model turn.
    """

    def __init__(
        self,
        *args: Any,
        auditor: str = "platform",
        reference_data: str | None = None,
        board: bool | str = False,
        admon_model: str | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        if not self.model_name:
            self.model_name = f"openai/{get_default_model()}"
            self._init_model_info()
        if auditor not in AUDITOR_MODES:
            raise ValueError(f"auditor must be one of {', '.join(AUDITOR_MODES)}, got {auditor!r}")
        self._auditor = auditor
        self._reference_data = (
            Path(reference_data)
            if reference_data
            else REPO_ROOT / "tests/evals/reference_data.json"
        )
        self._board = str(board).lower() in ("true", "1", "yes")
        self._admon_model = admon_model or Config().ADMON_MODEL

    @staticmethod
    @override
    def name() -> str:
        return "corvint"

    @override
    def version(self) -> str | None:
        return version("adtech-agents")

    @override
    async def install(self, environment: BaseEnvironment) -> None:
        await self.ensure_system_dependencies(environment, ("python3", "python_venv"))
        with tempfile.TemporaryDirectory() as out:
            subprocess.run(
                ["uv", "build", "--wheel", "--out-dir", out],
                cwd=REPO_ROOT,
                check=True,
                capture_output=True,
            )
            [wheel] = Path(out).glob("*.whl")
            target = f"/installed-agent/{wheel.name}"
            await environment.upload_file(wheel, target)
        await self.exec_as_root(
            environment,
            command=f"python3 -m venv {VENV} && {VENV}/bin/pip install --no-cache-dir -q {target}",
        )

    @override
    async def configure(self, environment: BaseEnvironment) -> None:
        await self._upload_agent_owned_file(environment, self._reference_data, REFERENCE_DATA)

    @override
    async def run(
        self, instruction: str, environment: BaseEnvironment, context: AgentContext
    ) -> None:
        env = {
            "OPENAI_API_KEY": self._openai_api_key(),
            "OPENAI_DEFAULT_MODEL": self._parsed_model_name or get_default_model(),
        }
        audit = (
            f"{VENV}/bin/adtech audit --repo /app --auditor {shlex.quote(self._auditor)} "
            f"--reference-data {REFERENCE_DATA}"
        )
        if self._board:
            audit += (
                f" --board {BOARD} --max-api {MAX_API_URL} "
                f"--admon-model {shlex.quote(self._admon_model)}"
            )
            env["MAX_API_KEY"] = secrets.token_urlsafe(24)
        command = f"{audit} > {REPORT} 2> {AUDIT_LOG}"
        await self.exec_as_agent(
            environment, command=with_max_api(command) if self._board else command, env=env
        )

    def _openai_api_key(self) -> str:
        api_key = self._get_env("OPENAI_API_KEY") or dotenv_values(REPO_ROOT / ".env").get(
            "OPENAI_API_KEY"
        )
        if not api_key:
            raise ValueError("OPENAI_API_KEY is not set (pass it with --ae or put it in .env)")
        return api_key

    @override
    def populate_context_post_run(self, context: AgentContext) -> None:
        log = self.logs_dir / self.log_name
        if not log.is_file():
            return
        text = log.read_text(encoding="utf-8", errors="replace")
        usage = usage_by_model(text, self._parsed_model_name or get_default_model())
        context.n_input_tokens = sum(entry.input_tokens for entry in usage.values())
        context.n_cache_tokens = sum(entry.cached_tokens for entry in usage.values())
        context.n_output_tokens = sum(entry.output_tokens for entry in usage.values())
        context.cost_usd = cost_usd(usage)
        if context.cost_usd is None and usage:
            self.logger.warning(f"No price for one of {', '.join(usage)} in litellm.model_cost")


def with_max_api(command: str) -> str:
    """
    A shell script that runs `command` while the mock MAX API serves /max/account.json on
    MAX_API_PORT, and exits with its status.
    """
    wait_for_api = f"import socket; socket.create_connection(('127.0.0.1', {MAX_API_PORT}), 0.2)"
    return "\n".join(
        [
            f"{VENV}/bin/adtech max-api serve --account /max/account.json "
            f"--port {MAX_API_PORT} --latency-ms 0 > {MAX_API_LOG} 2>&1 &",
            "server=$!",
            "for _ in $(seq 100); do",
            f"  python3 -c {shlex.quote(wait_for_api)} 2>/dev/null && break; sleep 0.1",
            "done",
            command,
            "status=$?",
            'kill "$server"',
            'exit "$status"',
        ]
    )


class AdMonAgent(CorvintAgent):
    log_name = "admon.log"

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        if not kwargs.get("model_name"):
            kwargs["model_name"] = f"openai/{Config().ADMON_MODEL}"
        super().__init__(*args, **kwargs)

    @staticmethod
    @override
    def name() -> str:
        return "corvint-admon"

    @override
    async def configure(self, environment: BaseEnvironment) -> None:
        pass

    @override
    async def run(
        self, instruction: str, environment: BaseEnvironment, context: AgentContext
    ) -> None:
        question = instruction.split("\n---\n", 1)[0].strip()
        await self.exec_as_agent(
            environment,
            command=with_max_api(
                f"{VENV}/bin/adtech admon ask {shlex.quote(question)} --max-api {MAX_API_URL} "
                f"> {ANSWER} 2> {ADMON_LOG}"
            ),
            env={
                "OPENAI_API_KEY": self._openai_api_key(),
                "ADMON_MODEL": self._parsed_model_name or Config().ADMON_MODEL,
                # Fresh per trial: the mock accepts only it, and AdMon's tools send it
                "MAX_API_KEY": secrets.token_urlsafe(24),
            },
        )

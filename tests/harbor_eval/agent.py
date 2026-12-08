"""
Corvint as a Harbor installed agent: installs this checkout into the task container and runs
`adtech audit` on `/app`, writing the report where the verifier reads it.

    --ak auditor=platform|consolidated|baseline   (default platform)
    --ak reference_data=<path>                   (default tests/evals/reference_data.json)
    -m openai/<model>                            (default: the openai-agents default model)

The model is always recorded in Harbor's results (`agent_info.model_info`), also without `-m`.

The OpenAI key is OPENAI_API_KEY from `--ae`, the environment or this checkout's `.env`. The
auditor's fixed task is used; Harbor's instruction is for agents without one.
"""

from __future__ import annotations

import re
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

REPO_ROOT = Path(__file__).resolve().parents[2]
VENV = "/installed-agent/venv"
DEFAULT_REFERENCE_DATA = REPO_ROOT / "tests/evals/reference_data.json"
REFERENCE_DATA = "/installed-agent/reference_data.json"
REPORT = "/logs/agent/report.json"
AUDIT_LOG = "/logs/agent/audit.log"
_TURN_TOKENS = re.compile(r"turn \d+  model  (\d+) in / (\d+) out tokens")


class CorvintAgent(BaseInstalledAgent):
    def __init__(
        self,
        *args: Any,
        auditor: str = "platform",
        reference_data: str | None = None,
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
        api_key = self._get_env("OPENAI_API_KEY") or dotenv_values(REPO_ROOT / ".env").get(
            "OPENAI_API_KEY"
        )
        if not api_key:
            raise ValueError("OPENAI_API_KEY is not set (pass it with --ae or put it in .env)")
        env = {
            "OPENAI_API_KEY": api_key,
            "OPENAI_DEFAULT_MODEL": self._parsed_model_name or get_default_model(),
        }
        await self.exec_as_agent(
            environment,
            command=(
                f"{VENV}/bin/adtech audit --repo /app --auditor {shlex.quote(self._auditor)} "
                f"--reference-data {REFERENCE_DATA} > {REPORT} 2> {AUDIT_LOG}"
            ),
            env=env,
        )

    @override
    def populate_context_post_run(self, context: AgentContext) -> None:
        log = self.logs_dir / "audit.log"
        if not log.is_file():
            return
        turns = _TURN_TOKENS.findall(log.read_text(encoding="utf-8", errors="replace"))
        context.n_input_tokens = sum(int(tokens_in) for tokens_in, _ in turns)
        context.n_output_tokens = sum(int(tokens_out) for _, tokens_out in turns)

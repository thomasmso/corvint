from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from adtech_agents.scoring import score_case
from tests.harbor_eval.export import oracle_report, suite_case_ids, write_task
from tests.real_world.cases import CASES, find_case
from tests.real_world.gh_game_source_utils import AccountChanges
from tests.real_world.max_account import ADMOB_APP_IDS, max_account

BOARD_CASES = [c for c in CASES if c.expected_findings is not None]


def test_the_board_suite_adds_the_account_only_cases_to_the_real_world_suite() -> None:
    real_world = suite_case_ids("real-world")
    board = suite_case_ids("board")
    board_only = {c.case_id for c in CASES if c.board_only}
    assert board_only and not board_only & set(real_world)
    assert set(board) == set(real_world) | board_only


def test_a_case_expects_what_the_account_shows_only_with_the_board() -> None:
    case = find_case("spd_android_max_network_missing")
    without = {f.rule_id for f in case.scored(board=False).expected_findings}
    with_board = {f.rule_id for f in case.scored(board=True).expected_findings}
    assert "MAX-NETWORK-NOT-INTEGRATED" not in without
    assert with_board - without == {"MAX-ADMOB-APP-ID-MISMATCH", "MAX-NETWORK-NOT-INTEGRATED"}


@pytest.mark.parametrize("case", BOARD_CASES, ids=lambda c: c.case_id)
def test_oracle_report_passes_its_board_case(case: Any) -> None:
    scored = case.scored(board=True)
    assert score_case(oracle_report(scored).findings, scored).passed


def test_the_account_changes_a_case_makes() -> None:
    plain = max_account()
    changed = max_account(
        changes=AccountChanges(
            disabled_networks=("UNITY_NETWORK",),
            enabled_networks=("MINTEGRAL_NETWORK",),
            disabled_ad_units=(plain.ad_units[0].id,),
        )
    )
    for app in plain.apps:
        assert app.admob_app_id == ADMOB_APP_IDS[app.platform]
        assert {n.name: n.enabled for n in app.networks} == {
            "ADMOB_NETWORK": True,
            "UNITY_NETWORK": True,
        }
    for app in changed.apps:
        assert {n.name: n.enabled for n in app.networks} == {
            "ADMOB_NETWORK": True,
            "UNITY_NETWORK": False,
            "MINTEGRAL_NETWORK": True,
        }
    assert [u.enabled for u in plain.ad_units] == [True] * len(plain.ad_units)
    assert [u.enabled for u in changed.ad_units] == [False] + [True] * (len(plain.ad_units) - 1)


def test_a_board_task_has_its_account_outside_the_app(tmp_path: Path) -> None:
    app = tmp_path / "app"
    app.mkdir()
    (app / "build.gradle").write_text("")
    case = find_case("spd_android_max_account_network_not_enabled")
    account = max_account(changes=case.account)
    write_task(tmp_path / "board", case.scored(board=True), app, "board", account)
    write_task(tmp_path / "plain", case.scored(board=False), app, "real-world")

    written = json.loads((tmp_path / "board/environment/max/account.json").read_text())
    assert written == json.loads(account.model_dump_json())
    assert "COPY max/ /max/" in (tmp_path / "board/environment/Dockerfile").read_text()
    assert not (tmp_path / "plain/environment/max").exists()
    assert "/max/" not in (tmp_path / "plain/environment/Dockerfile").read_text()
    expected = json.loads((tmp_path / "board/tests/case.json").read_text())["expected_findings"]
    assert "MAX-NETWORK-NOT-ENABLED" in {f["rule_id"] for f in expected}


class _Recorder:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def __call__(self, environment: Any, command: str, env: dict[str, str]) -> None:
        self.calls.append({"command": command, "env": env})


@pytest.mark.parametrize("board", [False, True])
def test_the_agent_starts_the_mock_max_api_only_with_the_board(
    board: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("harbor")
    from tests.harbor_eval.agent import CorvintAgent

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    agent = CorvintAgent(logs_dir=tmp_path, board="true" if board else "false")
    recorder = _Recorder()
    monkeypatch.setattr(agent, "exec_as_agent", recorder)
    asyncio.run(agent.run("instruction", environment=None, context=None))  # type: ignore[arg-type]
    [call] = recorder.calls
    assert ("max-api serve --account /max/account.json" in call["command"]) is board
    assert ("--board /logs/agent/board.jsonl" in call["command"]) is board
    assert ("--admon-model gpt-5-nano" in call["command"]) is board
    assert ("MAX_API_KEY" in call["env"]) is board


def test_the_agent_prices_each_model_s_turns_at_its_own_prices(tmp_path: Path) -> None:
    pytest.importorskip("harbor")
    import litellm
    from harbor.models.agent.context import AgentContext

    from tests.harbor_eval.agent import CorvintAgent

    (tmp_path / "audit.log").write_text(
        "turn 1  model  1000 in (0 cached) / 70 out tokens [gpt-5.6-luna]\n"
        "turn 1  model  400 in (0 cached) / 20 out tokens [gpt-5-nano]\n"
    )
    context = AgentContext()
    CorvintAgent(logs_dir=tmp_path, model_name="openai/gpt-5.6-luna").populate_context_post_run(
        context
    )
    luna, nano = litellm.model_cost["gpt-5.6-luna"], litellm.model_cost["gpt-5-nano"]
    expected = (
        1000 * luna["input_cost_per_token"]
        + 70 * luna["output_cost_per_token"]
        + 400 * nano["input_cost_per_token"]
        + 20 * nano["output_cost_per_token"]
    )
    assert (context.n_input_tokens, context.n_output_tokens) == (1400, 90)
    assert context.cost_usd == pytest.approx(expected, abs=1e-6)

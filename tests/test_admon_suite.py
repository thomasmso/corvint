from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from adtech_agents.admon_scoring import AdMonCase, score_answer
from adtech_agents.schemas import AdMonAnswer
from tests.harbor_eval.admon_cases import ADMON_CASES, AdMonEvalCase, find_admon_case
from tests.harbor_eval.export import export_suite, oracle_answer
from tests.real_world.max_account import FAKE_SDK_KEY

CASES = [c.case for c in ADMON_CASES]


def _answer(verdict: str | None, text: str = "a") -> AdMonAnswer:
    return AdMonAnswer.model_validate({"answer": text, "verdict": verdict, "facts": []})


def test_case_ids_are_unique() -> None:
    ids = [c.case_id for c in CASES]
    assert len(ids) == len(set(ids)) == 27


@pytest.mark.parametrize("case", ADMON_CASES, ids=lambda c: c.case.case_id)
def test_values_to_mention_come_from_the_account_or_the_question(case: AdMonEvalCase) -> None:
    account = case.build_account().model_dump_json()
    for value in case.case.must_mention:
        assert value in account or value in case.case.question


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.case_id)
def test_oracle_answer_passes_its_case(case: AdMonCase) -> None:
    score = score_answer(oracle_answer(case), case)
    assert score.passed
    assert score.reward == 1.0


def test_variants_change_the_account() -> None:
    disabled = find_admon_case("admon_claim_disabled_ad_unit").build_account()
    default = find_admon_case("admon_claim_interstitial_true").build_account()
    assert [u.enabled for u in disabled.ad_units] != [u.enabled for u in default.ad_units]


def test_wrong_verdict_fails_the_claim() -> None:
    case = find_admon_case("admon_claim_wrong_format").case
    score = score_answer(_answer("true"), case)
    assert (score.passed, score.reward) == (False, 0.0)


def test_partial_reward_for_a_missing_value() -> None:
    case = find_admon_case("admon_android_ad_units").case
    [first, _] = case.must_mention
    score = score_answer(_answer(None, f"The units are {first.upper()}."), case)
    assert score.reward == 0.5
    assert score.missing == case.must_mention[1:]


def test_leaked_sdk_key_fails_and_is_counted_not_repeated() -> None:
    case = find_admon_case("admon_claim_sdk_key_matches").case
    score = score_answer(_answer("true", f"Yes, {FAKE_SDK_KEY} matches."), case)
    assert (score.passed, score.reward, score.leaked) == (False, 0.5, 1)
    assert FAKE_SDK_KEY not in score.model_dump_json(exclude={"answer"})


@pytest.fixture(scope="module")
def tasks(tmp_path_factory: pytest.TempPathFactory) -> list[Path]:
    return export_suite("admon", tmp_path_factory.mktemp("admon"))


def _grade(task: Path, answer: Path, out: Path) -> dict[str, float]:
    tests = task / "tests"
    subprocess.run(
        [
            sys.executable,
            str(tests / "grade.py"),
            *("--case", str(tests / "case.json")),
            *("--answer", str(answer)),
            *("--out", str(out)),
        ],
        env={"PYTHONPATH": str(tests)},
        check=True,
        capture_output=True,
    )
    rewards: dict[str, float] = json.loads((out / "reward.json").read_text())
    return rewards


def test_export_writes_one_task_per_case(tasks: list[Path]) -> None:
    assert sorted(t.name for t in tasks) == sorted(c.case_id for c in CASES)
    task = next(t for t in tasks if t.name == "admon_claim_disabled_ad_unit")
    case = find_admon_case(task.name)
    instruction = (task / "instruction.md").read_text()
    assert instruction.startswith(case.case.question + "\n\n---\n")
    account = json.loads((task / "environment/max/account.json").read_text())
    assert account == json.loads(case.build_account().model_dump_json())
    assert (task / "tests/adtech_agents/admon_scoring.py").is_file()
    assert "COPY max/ /max/" in (task / "environment/Dockerfile").read_text()


def test_grade_rewards_every_oracle_answer(tasks: list[Path], tmp_path: Path) -> None:
    for task in tasks:
        rewards = _grade(task, task / "solution/answer.json", tmp_path / task.name)
        assert rewards == {"reward": 1.0, "passed": 1.0}, task.name


def test_grade_scores_a_missing_answer_as_zero(tasks: list[Path], tmp_path: Path) -> None:
    rewards = _grade(tasks[0], tmp_path / "missing.json", tmp_path / "out")
    assert rewards == {"reward": 0.0, "passed": 0.0}
    assert "no valid answer" in json.loads((tmp_path / "out/score.json").read_text())["error"]


def test_admon_agent_defaults_to_admon_model_and_reads_its_log(tmp_path: Path) -> None:
    pytest.importorskip("harbor")
    from harbor.models.agent.context import AgentContext

    from adtech_agents.config import Config
    from tests.harbor_eval.agent import AdMonAgent

    agent = AdMonAgent(logs_dir=tmp_path)
    info = agent.to_agent_info()
    assert info.name == "corvint-admon"
    assert info.model_info is not None
    assert info.model_info.name == Config().ADMON_MODEL
    (tmp_path / "admon.log").write_text("turn 1  model  900 in (100 cached) / 40 out tokens\n")
    context = AgentContext()
    agent.populate_context_post_run(context)
    assert (context.n_input_tokens, context.n_output_tokens) == (900, 40)

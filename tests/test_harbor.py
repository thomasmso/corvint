from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from adtech_agents.evals import load_cases
from adtech_agents.scoring import ScoredCase, score_case
from tests.conftest import SUITE
from tests.harbor_eval.export import export_suite, oracle_report
from tests.real_world.cases import CASES

CASE_ID = "ios_swift_max_sdk_outdated"

REPORT = {
    "summary": "s",
    "findings": [
        {
            "rule_id": "MAX-SDK-OUTDATED",
            "subject": "AppLovinSDK",
            "title": "t",
            "severity": "medium",
            "description": "d",
            "evidence": [
                {"file_path": "Podfile", "line_start": 3, "line_end": 3, "description": "e"}
            ],
            "recommendation": "r",
            "verification_status": "evidence_verified",
        }
    ],
}


@pytest.fixture
def task(tmp_path: Path) -> Path:
    [task] = export_suite("fixtures", tmp_path / "tasks", [CASE_ID])
    return task


def _grade(task: Path, report: Path, out: Path) -> dict[str, float]:
    tests = task / "tests"
    subprocess.run(
        [
            sys.executable,
            str(tests / "grade.py"),
            *("--case", str(tests / "case.json")),
            *("--report", str(report)),
            *("--out", str(out)),
        ],
        env={"PYTHONPATH": str(tests)},
        check=True,
        capture_output=True,
    )
    rewards: dict[str, float] = json.loads((out / "reward.json").read_text())
    return rewards


def test_export_writes_the_app_and_keeps_the_description_out_of_the_task(task: Path) -> None:
    [case] = [c for c in load_cases(SUITE) if c.case_id == CASE_ID]
    assert (task / "environment/app/Podfile").is_file()
    assert (task / "tests/adtech_agents/scoring.py").is_file()
    assert (task / "solution/report.json").is_file()
    exported = json.loads((task / "tests/case.json").read_text())
    assert set(exported) == {"case_id", "expected_findings", "acceptable_findings"}
    for path in task.rglob("*"):
        if path.is_file() and path.suffix in (".md", ".json", ".toml", ".sh"):
            assert case.description not in path.read_text(encoding="utf-8")


def test_grade_rewards_the_oracle_solution(task: Path, tmp_path: Path) -> None:
    rewards = _grade(task, task / "solution/report.json", tmp_path / "out")
    assert rewards == {"reward": 1.0, "passed": 1.0}


def _scored_cases() -> list[ScoredCase]:
    real_world = [
        ScoredCase(
            case_id=c.case_id,
            expected_findings=c.expected_findings,
            acceptable_findings=c.acceptable_findings,
        )
        for c in CASES
        if c.expected_findings is not None
    ]
    return [*load_cases(SUITE), *real_world]


@pytest.mark.parametrize("case", _scored_cases(), ids=lambda c: c.case_id)
def test_oracle_report_passes_its_case(case: ScoredCase) -> None:
    assert score_case(oracle_report(case).findings, case).passed


def test_grade_rewards_a_matching_report(task: Path, tmp_path: Path) -> None:
    report = tmp_path / "report.json"
    report.write_text(json.dumps(REPORT))
    assert _grade(task, report, tmp_path / "out") == {"reward": 1.0, "passed": 1.0}


def test_grade_scores_a_missing_report_as_missing_every_finding(task: Path, tmp_path: Path) -> None:
    rewards = _grade(task, tmp_path / "missing.json", tmp_path / "out")
    assert rewards == {"reward": 0.0, "passed": 0.0}
    assert "no valid report" in json.loads((tmp_path / "out/score.json").read_text())["error"]


def test_grade_gives_partial_reward_for_a_hit_plus_a_false_positive(
    task: Path, tmp_path: Path
) -> None:
    extra = {**REPORT["findings"][0], "rule_id": "MAX-INIT-MISSING", "subject": "ios"}
    report = tmp_path / "report.json"
    report.write_text(json.dumps({**REPORT, "findings": [*REPORT["findings"], extra]}))
    assert _grade(task, report, tmp_path / "out") == {"reward": 0.5, "passed": 0.0}


def test_agent_reads_tokens_and_cost_from_the_audit_log(tmp_path: Path) -> None:
    pytest.importorskip("harbor")
    import litellm
    from harbor.models.agent.context import AgentContext

    from tests.harbor_eval.agent import CorvintAgent

    (tmp_path / "audit.log").write_text(
        "[adtech] INFO turn 1  model  1000 in (0 cached) / 70 out tokens\n"
        "[adtech] INFO turn 1  inspect_app_project({}) -> 3 AppLovin dependencies\n"
        "[adtech] INFO turn 2  model  2500 in (800 cached) / 30 out tokens\n"
    )
    agent = CorvintAgent(logs_dir=tmp_path, model_name="openai/gpt-5.6-luna")
    context = AgentContext()
    agent.populate_context_post_run(context)
    assert (context.n_input_tokens, context.n_cache_tokens, context.n_output_tokens) == (
        3500,
        800,
        100,
    )
    prices = litellm.model_cost["gpt-5.6-luna"]
    expected = (
        2700 * prices["input_cost_per_token"]
        + 800 * prices["cache_read_input_token_cost"]
        + 100 * prices["output_cost_per_token"]
    )
    assert context.cost_usd == pytest.approx(expected, abs=1e-6)


def test_agent_leaves_the_cost_empty_for_an_unpriced_model(tmp_path: Path) -> None:
    pytest.importorskip("harbor")
    from harbor.models.agent.context import AgentContext

    from tests.harbor_eval.agent import CorvintAgent

    (tmp_path / "audit.log").write_text("turn 1  model  10 in (0 cached) / 1 out tokens\n")
    context = AgentContext()
    CorvintAgent(logs_dir=tmp_path, model_name="openai/no-such-model").populate_context_post_run(
        context
    )
    assert context.n_input_tokens == 10
    assert context.cost_usd is None


def test_agent_records_the_model_with_and_without_m(tmp_path: Path) -> None:
    pytest.importorskip("harbor")
    from agents.models.default_models import get_default_model

    from tests.harbor_eval.agent import CorvintAgent

    default = CorvintAgent(logs_dir=tmp_path).to_agent_info().model_info
    assert default is not None
    assert (default.provider, default.name) == ("openai", get_default_model())
    chosen = CorvintAgent(logs_dir=tmp_path, model_name="openai/gpt-x").to_agent_info().model_info
    assert chosen is not None
    assert chosen.name == "gpt-x"


def test_agent_rejects_an_unknown_auditor(tmp_path: Path) -> None:
    pytest.importorskip("harbor")
    from tests.harbor_eval.agent import CorvintAgent

    with pytest.raises(ValueError, match="auditor must be one of"):
        CorvintAgent(logs_dir=tmp_path, auditor="best")

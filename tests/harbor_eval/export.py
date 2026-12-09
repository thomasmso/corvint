"""
Write each eval case as a Harbor task directory: a copy of `task_template/`, plus the case.

    <case_id>/
      task.toml               (template) case id and suite filled in
      instruction.md          (template) rule ids and report schema filled in
      environment/Dockerfile  (template) the app at /app, plus pydantic for the verifier
      environment/app/        the fixture, or the real-world case checked out (without .git)
      tests/test.sh           (template) runs grade.py
      tests/grade.py          (template) the verifier
      tests/adtech_agents/    the scoring code grade.py imports, copied from src/
      tests/case.json         expected and acceptable findings, no description
      solution/solve.sh       (template) copies solution/report.json into place
      solution/report.json    the expected findings as a report

The `board` suite's tasks also have the case's MAX account at environment/max/account.json
(/max/account.json in the container), served by the mock MAX API the agent starts; its cases
also expect what the account shows (`Case.board_findings`).

The agent sees only /app and the instruction; Harbor copies tests/ in after the agent ran.
`harbor run -a oracle` runs solve.sh instead of an agent and must score 1 on every task.

The `admon` suite is laid out the same way from `admon_template/`, with the case's MAX account at
environment/max/account.json instead of an app, the question as the instruction, and
solution/answer.json as the expected answer.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Iterator
from importlib.metadata import version
from pathlib import Path
from typing import Literal

from adtech_agents.admon_scoring import AdMonCase
from adtech_agents.evals import load_cases
from adtech_agents.max_api.schemas import MaxAccount
from adtech_agents.rules import PLATFORMS, RULES, render_rule_ids
from adtech_agents.schemas import AdMonAnswer, AgentOutput, Evidence, Finding
from adtech_agents.scoring import ScoredCase
from tests.harbor_eval.admon_cases import ADMON_CASES, AdMonEvalCase
from tests.real_world.cases import CASES
from tests.real_world.gh_game_source_utils import Case, checkout_case
from tests.real_world.max_account import max_account

Suite = Literal["fixtures", "real-world", "board", "admon"]
SUITES: tuple[Suite, ...] = ("fixtures", "real-world", "board", "admon")

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_SUITE = REPO_ROOT / "tests/evals/cases.jsonl"
SCORING_MODULES = ("rules.py", "schemas.py", "scoring.py")
TEMPLATE = Path(__file__).with_name("task_template")
ADMON_TEMPLATE = Path(__file__).with_name("admon_template")
ADMON_SCORING_MODULES = ("rules.py", "schemas.py", "admon_scoring.py")
# Template files with `{placeholders}`; the others are copied as they are.
FILLED = ("task.toml", "instruction.md", "environment/Dockerfile")


def suite_case_ids(suite: Suite) -> list[str]:
    """
    The scored cases of a suite, without checking any out.
    """
    if suite == "admon":
        return [case.case.case_id for case in ADMON_CASES]
    if suite == "fixtures":
        return [case.case_id for case in load_cases(FIXTURE_SUITE)]
    return [case.case_id for case in suite_cases(suite)]


def export_suite(suite: Suite, out: Path, case_ids: list[str] | None = None) -> list[Path]:
    """
    Write one task per scored case of the suite (or only `case_ids`) under `out`.
    """
    out.mkdir(parents=True, exist_ok=True)
    if suite == "admon":
        return _export_admon(out, case_ids)
    tasks = []
    for case, app, account in _cases(suite, set(case_ids) if case_ids else None):
        task = out / case.case_id
        if task.exists():
            shutil.rmtree(task)
        write_task(task, case, app, suite, account)
        tasks.append(task)
    return tasks


def write_task(
    task: Path, case: ScoredCase, app: Path, suite: Suite, account: MaxAccount | None = None
) -> None:
    """
    With `account`, the task's container also holds it at /max/account.json, for the mock MAX
    API the agent starts (`--ak board=true`).
    """
    shutil.copytree(TEMPLATE, task, ignore=shutil.ignore_patterns("__pycache__", ".DS_Store"))
    fill = {
        "case_id": case.case_id,
        "suite": suite,
        "rule_ids": render_rule_ids(PLATFORMS),
        "schema": json.dumps(AgentOutput.model_json_schema(), indent=2),
        "pydantic": version("pydantic"),
        "copy_account": "" if account is None else "COPY max/ /max/\n",
    }
    for name in FILLED:
        path = task / name
        path.write_text(path.read_text(encoding="utf-8").format(**fill), encoding="utf-8")
    shutil.copytree(app, task / "environment/app", ignore=shutil.ignore_patterns(".git"))
    if account is not None:
        path = task / "environment/max/account.json"
        path.parent.mkdir(parents=True)
        path.write_text(account.model_dump_json(indent=2) + "\n")
    (task / "tests/case.json").write_text(case.model_dump_json(indent=2) + "\n")
    _copy_scoring(task, SCORING_MODULES)
    report = oracle_report(case).model_dump_json(indent=2)
    (task / "solution/report.json").write_text(report + "\n")


def write_admon_task(task: Path, case: AdMonEvalCase) -> None:
    shutil.copytree(ADMON_TEMPLATE, task, ignore=shutil.ignore_patterns("__pycache__", ".DS_Store"))
    fill = {
        "case_id": case.case.case_id,
        "question": case.case.question,
        "schema": json.dumps(AdMonAnswer.model_json_schema(), indent=2),
        "pydantic": version("pydantic"),
    }
    for name in FILLED:
        path = task / name
        path.write_text(path.read_text(encoding="utf-8").format(**fill), encoding="utf-8")
    account = task / "environment/max/account.json"
    account.parent.mkdir(parents=True)
    account.write_text(case.build_account().model_dump_json(indent=2) + "\n")
    (task / "tests/case.json").write_text(case.case.model_dump_json(indent=2) + "\n")
    _copy_scoring(task, ADMON_SCORING_MODULES)
    answer = oracle_answer(case.case).model_dump_json(indent=2)
    (task / "solution/answer.json").write_text(answer + "\n")


def oracle_answer(case: AdMonCase) -> AdMonAnswer:
    """
    An answer with the expected verdict that states every value it must mention.
    """
    return AdMonAnswer(
        answer=" ".join(["The case's expected answer.", *case.must_mention]),
        verdict=case.verdict,
        facts=[],
    )


def _copy_scoring(task: Path, modules: tuple[str, ...]) -> None:
    package = task / "tests/adtech_agents"
    package.mkdir()
    (package / "__init__.py").write_text("")
    for module in modules:
        shutil.copy(REPO_ROOT / "src/adtech_agents" / module, package / module)


def _export_admon(out: Path, case_ids: list[str] | None) -> list[Path]:
    tasks = []
    for case in ADMON_CASES:
        if case_ids and case.case.case_id not in case_ids:
            continue
        task = out / case.case.case_id
        if task.exists():
            shutil.rmtree(task)
        write_admon_task(task, case)
        tasks.append(task)
    return tasks


def oracle_report(case: ScoredCase) -> AgentOutput:
    """
    A report with exactly the expected findings, each citing its first expected file.
    """
    severity = {rule.rule_id: rule.severity for rule in RULES}
    return AgentOutput(
        summary="The case's expected findings.",
        findings=[
            Finding(
                rule_id=expected.rule_id,
                subject=expected.subject,
                title=expected.rule_id,
                severity=severity[expected.rule_id],
                description="Expected finding.",
                evidence=[
                    Evidence(
                        file_path=expected.files[0],
                        line_start=None,
                        line_end=None,
                        description="Expected file.",
                    )
                ],
                recommendation="",
                verification_status="evidence_verified",
            )
            for expected in case.expected_findings
        ],
    )


def suite_cases(suite: Literal["real-world", "board"]) -> list[Case]:
    """
    The scored real-world cases of a suite: the board suite has them all, the real-world suite
    all but those whose defect only the MAX account shows.
    """
    board = suite == "board"
    return [c for c in CASES if c.expected_findings is not None and (board or not c.board_only)]


def _cases(
    suite: Literal["fixtures", "real-world", "board"], only: set[str] | None
) -> Iterator[tuple[ScoredCase, Path, MaxAccount | None]]:
    if suite == "fixtures":
        for eval_case in load_cases(FIXTURE_SUITE):
            if only is None or eval_case.case_id in only:
                app = (FIXTURE_SUITE.parent / eval_case.fixture).resolve()
                yield _scored(eval_case), app, None
        return
    board = suite == "board"
    for case in suite_cases(suite):
        if only is not None and case.case_id not in only:
            continue
        account = max_account(changes=case.account) if board else None
        with checkout_case(case) as app:
            yield case.scored(board), app, account


def _scored(case: ScoredCase) -> ScoredCase:
    return ScoredCase.model_validate(case.model_dump(include=set(ScoredCase.model_fields)))

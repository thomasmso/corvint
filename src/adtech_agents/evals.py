"""
Fixture evals: run the audit on each case and score it (`scoring.py`).
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from adtech_agents.agents.max_audit_agent import AuditorMode
from adtech_agents.context import Context
from adtech_agents.reference_data import load_reference_data
from adtech_agents.scoring import CaseScore, EvalCase, error_score, score_case
from adtech_agents.workflows.audit_max_integration_workflow import audit_max_integration


async def run_suite(ctx: Context, auditor: AuditorMode = "platform") -> list[CaseScore]:
    """
    Run each case; a failed run is recorded as an error so the rest of the suite still runs.
    """
    suite = ctx.config.EVAL_SUITE
    reference_data = load_reference_data(ctx.config.EVAL_REFERENCE_DATA)
    scores = []
    for case in load_cases(suite):
        try:
            report = await audit_max_integration(
                suite.parent / case.fixture, ctx, reference_data, auditor
            )
        except Exception as exc:
            scores.append(error_score(case, str(exc)))
            continue
        score = score_case(report.findings, case)
        scores.append(score.model_copy(update={"report": report}))
    return scores


def save_results(scores: list[CaseScore], results_dir: Path, auditor: AuditorMode) -> Path:
    """
    Write one JSON file per run: the auditor mode and totals, then per case pass/fail, misses,
    false alarms and the full report.
    """
    precision, recall = _precision_recall(scores)
    results = {
        "auditor": auditor,
        "precision": precision,
        "recall": recall,
        "passed": sum(s.passed for s in scores),
        "cases": [{"passed": s.passed, **s.model_dump()} for s in scores],
    }
    results_dir.mkdir(parents=True, exist_ok=True)
    path = results_dir / f"{datetime.now().strftime('%Y-%m-%dT%H%M%S')}.json"
    path.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    return path


def load_cases(suite: Path) -> list[EvalCase]:
    lines = suite.read_text(encoding="utf-8").splitlines()
    return [EvalCase.model_validate(json.loads(line)) for line in lines if line.strip()]


def render_scores(scores: list[CaseScore]) -> str:
    rows = [f"{'case':36} {'':4} {'tp':>3} {'fp':>3} {'fn':>3}"]
    for s in scores:
        error = f"  ERROR: {s.error}" if s.error else ""
        status = "pass" if s.passed else "FAIL"
        rows.append(f"{s.case_id:36} {status:4} {s.tp:>3} {s.fp:>3} {s.fn:>3}{error}")
        for missed in s.missed:
            rows.append(f"    missed: {missed}")
        for false_positive in s.false_positives:
            rows.append(f"    false positive: {false_positive}")
    precision, recall = _precision_recall(scores)
    rows.append(
        f"\npassed={sum(s.passed for s in scores)}/{len(scores)} "
        f"precision={_fmt(precision)} recall={_fmt(recall)} "
        f"false_positives={sum(s.fp for s in scores)}"
    )
    return "\n".join(rows)


def _precision_recall(scores: list[CaseScore]) -> tuple[float | None, float | None]:
    tp, fp, fn = (sum(getattr(s, field) for s in scores) for field in ("tp", "fp", "fn"))
    precision = round(tp / (tp + fp), 2) if tp + fp else None
    recall = round(tp / (tp + fn), 2) if tp + fn else None
    return precision, recall


def _fmt(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.2f}"

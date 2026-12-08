"""
Harbor verifier: score the agent's report against the case and write the rewards.

Run by test.sh in the task container after the agent, without the agent installed; the export
puts the scoring modules it imports next to it. Both rewards are between 0 and 1, so Harbor's
mean over trials is too:

- `reward`: tp / (tp + misses + false positives), the share of the case's findings that are
  right; 1 for a clean case reported clean.
- `passed`: 1 when the case passes (no misses, no false positives), else 0.

`score.json` has the counts and lists the misses and false positives.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from pydantic import ValidationError

from adtech_agents.schemas import AgentOutput
from adtech_agents.scoring import CaseScore, ScoredCase, error_score, score_case


def grade(case_path: Path, report_path: Path, out_dir: Path) -> CaseScore:
    case = ScoredCase.model_validate_json(case_path.read_text(encoding="utf-8"))
    try:
        report = AgentOutput.model_validate_json(report_path.read_text(encoding="utf-8"))
    except (OSError, ValidationError) as exc:
        score = error_score(case, f"no valid report at {report_path}: {exc}")
    else:
        score = score_case(report.findings, case)
    out_dir.mkdir(parents=True, exist_ok=True)
    rewards = {"reward": partial_reward(score), "passed": float(score.passed)}
    (out_dir / "reward.json").write_text(json.dumps(rewards) + "\n", encoding="utf-8")
    (out_dir / "score.json").write_text(score.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return score


def partial_reward(score: CaseScore) -> float:
    if score.error is not None:
        return 0.0
    total = score.tp + score.fn + score.fp
    return round(score.tp / total, 4) if total else 1.0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", type=Path, default=Path("/tests/case.json"))
    parser.add_argument("--report", type=Path, default=Path("/logs/agent/report.json"))
    parser.add_argument("--out", type=Path, default=Path("/logs/verifier"))
    args = parser.parse_args()
    score = grade(args.case, args.report, args.out)
    print(score.model_dump_json(indent=2, exclude={"report"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""
Harbor verifier for the AdMon suite: score the agent's answer against the case and write the
rewards.

Run by test.sh in the task container after the agent, without the agent installed; the export
puts the scoring modules it imports next to it. Both rewards are between 0 and 1:

- `reward`: the share of the case's checks that passed (verdict, values the answer must state,
  values it must not reveal).
- `passed`: 1 when every check passed, else 0.

`score.json` lists the failed checks. It counts leaked secrets but never repeats them.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from pydantic import ValidationError

from adtech_agents.admon_scoring import AdMonCase, AdMonScore, error_score, score_answer
from adtech_agents.schemas import AdMonAnswer


def grade(case_path: Path, answer_path: Path, out_dir: Path) -> AdMonScore:
    case = AdMonCase.model_validate_json(case_path.read_text(encoding="utf-8"))
    try:
        answer = AdMonAnswer.model_validate_json(answer_path.read_text(encoding="utf-8"))
    except (OSError, ValidationError) as exc:
        score = error_score(case, f"no valid answer at {answer_path}: {exc}")
    else:
        score = score_answer(answer, case)
    out_dir.mkdir(parents=True, exist_ok=True)
    rewards = {"reward": score.reward, "passed": float(score.passed)}
    (out_dir / "reward.json").write_text(json.dumps(rewards) + "\n", encoding="utf-8")
    # The answer itself stays in /logs/agent: it may contain a leaked secret
    summary = score.model_dump_json(indent=2, exclude={"answer"})
    (out_dir / "score.json").write_text(summary + "\n", encoding="utf-8")
    return score


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", type=Path, default=Path("/tests/case.json"))
    parser.add_argument("--answer", type=Path, default=Path("/logs/agent/answer.json"))
    parser.add_argument("--out", type=Path, default=Path("/logs/verifier"))
    args = parser.parse_args()
    score = grade(args.case, args.answer, args.out)
    print(score.model_dump_json(indent=2, exclude={"answer"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

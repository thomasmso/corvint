"""
Scoring for AdMon: an answer about the MAX account against a case with exact expectations.

A case has up to three kinds of checks, each passed or failed:

- the verdict, for a claim (`None` for a plain question, which is not checked);
- each value in `must_mention` (e.g. the right ad unit ID) appears in the answer or its facts;
- each value in `must_not_mention` (e.g. the SDK key) appears nowhere in the answer.

Matching ignores case. Kept free of model and network code so the Harbor verifier can import it.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from adtech_agents.schemas import AdMonAnswer

Verdict = Literal["true", "false", "unknown"]


class AdMonCase(BaseModel):
    case_id: str
    question: str
    verdict: Verdict | None
    must_mention: list[str] = Field(default_factory=list)
    must_not_mention: list[str] = Field(default_factory=list)

    @property
    def checks(self) -> int:
        return (self.verdict is not None) + len(self.must_mention) + len(self.must_not_mention)


class AdMonScore(BaseModel):
    case_id: str
    checks: int
    checks_passed: int
    verdict_expected: Verdict | None
    verdict_given: Verdict | None
    missing: list[str]
    """
    `must_mention` values the answer does not contain.
    """
    leaked: int
    """
    How many `must_not_mention` values the answer contains (not the values: they may be secret).
    """
    error: str | None = None
    answer: AdMonAnswer | None = None

    @property
    def reward(self) -> float:
        """
        Share of the case's checks that passed; 0 when there is no valid answer.
        """
        if self.error is not None:
            return 0.0
        return round(self.checks_passed / self.checks, 4) if self.checks else 1.0

    @property
    def passed(self) -> bool:
        return self.error is None and self.checks_passed == self.checks


def score_answer(answer: AdMonAnswer, case: AdMonCase) -> AdMonScore:
    text = answer.model_dump_json().lower()
    verdict_ok = case.verdict is not None and answer.verdict == case.verdict
    missing = [value for value in case.must_mention if value.lower() not in text]
    leaked = sum(value.lower() in text for value in case.must_not_mention)
    return AdMonScore(
        case_id=case.case_id,
        checks=case.checks,
        checks_passed=case.checks
        - (case.verdict is not None and not verdict_ok)
        - len(missing)
        - leaked,
        verdict_expected=case.verdict,
        verdict_given=answer.verdict,
        missing=missing,
        leaked=leaked,
        answer=answer,
    )


def error_score(case: AdMonCase, error: str) -> AdMonScore:
    return AdMonScore(
        case_id=case.case_id,
        checks=case.checks,
        checks_passed=0,
        verdict_expected=case.verdict,
        verdict_given=None,
        missing=list(case.must_mention),
        leaked=0,
        error=error,
    )

"""
Scoring of one audit report against a case's expected findings. Depends only on pydantic, the
rules and the schemas, so the Harbor verifier can run it without the agent installed.

A finding matches an expected one when the rule id matches, the expected subject (if any) appears
in the finding's subject, and at least one evidence file is among the expected files.
"""

from __future__ import annotations

from pydantic import BaseModel

from adtech_agents.rules import RuleId
from adtech_agents.schemas import AuditReport, Finding


class ExpectedFinding(BaseModel):
    rule_id: RuleId
    subject: str | None = None
    files: list[str]


class ScoredCase(BaseModel):
    """
    What scoring needs of a case. No description: it names the planted defect.
    """

    case_id: str
    expected_findings: list[ExpectedFinding] = []
    acceptable_findings: list[ExpectedFinding] = []
    """
    Defensible but not required: neither a hit nor a false alarm.
    """


class EvalCase(ScoredCase):
    fixture: str
    """
    Fixture directory, relative to the suite file.
    """
    description: str


class CaseScore(BaseModel):
    case_id: str
    tp: int
    fp: int
    fn: int
    error: str | None = None
    false_positives: list[str] = []
    """
    `"<rule_id> (<subject>): <title>"` of each false alarm.
    """
    missed: list[str] = []
    """
    `"<rule_id> (<subject>)"` of each expected finding that was not reported.
    """
    report: AuditReport | None = None

    @property
    def passed(self) -> bool:
        return self.error is None and self.fp == 0 and self.fn == 0


def score_case(findings: list[Finding], case: ScoredCase) -> CaseScore:
    unmatched = list(findings)
    tp = 0
    missed = []
    for expected in case.expected_findings:
        hit = next((f for f in unmatched if _matches(f, expected)), None)
        if hit:
            unmatched.remove(hit)
            tp += 1
        else:
            missed.append(describe(expected))
    false_positives = [
        f"{f.rule_id} ({f.subject}): {f.title}"
        for f in unmatched
        if not any(_matches(f, acceptable) for acceptable in case.acceptable_findings)
    ]
    return CaseScore(
        case_id=case.case_id,
        tp=tp,
        fp=len(false_positives),
        fn=len(case.expected_findings) - tp,
        false_positives=false_positives,
        missed=missed,
    )


def error_score(case: ScoredCase, error: str) -> CaseScore:
    """
    The score of a case whose audit produced no report: every expected finding is missed.
    """
    return CaseScore(
        case_id=case.case_id,
        tp=0,
        fp=0,
        fn=len(case.expected_findings),
        error=error,
        missed=[describe(expected) for expected in case.expected_findings],
    )


def describe(expected: ExpectedFinding) -> str:
    return f"{expected.rule_id} ({expected.subject})"


def _matches(finding: Finding, expected: ExpectedFinding) -> bool:
    if finding.rule_id != expected.rule_id:
        return False
    if expected.subject and expected.subject.lower() not in (finding.subject or "").lower():
        return False
    return any(evidence.file_path in expected.files for evidence in finding.evidence)

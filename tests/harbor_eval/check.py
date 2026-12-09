"""
Check, before a suite runs, that its cases still agree with the reference data the audit gets:
the snapshot every Harbor task uploads (`tests/evals/reference_data.json`), or with `live`
today's, which the panel's end-to-end runs fetch.

Where our inspection reports an AppLovin SDK that does not allow the newest release, or an
Info.plist missing some of AppLovin's SKAdNetwork IDs, the case has to expect or accept the rule
that reports it, and a case that expects one of those rules has to show it. Otherwise a new SDK
release or SKAdNetwork ID turns a correct finding into a false positive (or a miss), which the
oracle cannot catch because it replays the expected findings. Real-world cases are also checked
against their recorded tree hashes.

Checking out every real-world case takes about half a minute, so their results are cached under
the game source cache, by the case's definition, the reference data and the code that checks out
and inspects it.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from pydantic import BaseModel, TypeAdapter, ValidationError

from adtech_agents.config import Config
from adtech_agents.evals import load_cases
from adtech_agents.reference_data import ReferenceData
from adtech_agents.schemas import IosProjectInfo, ProjectInfo
from adtech_agents.scoring import ScoredCase
from adtech_agents.tools.inspect_app_project import UnsupportedProjectError, inspect_app_project
from tests.harbor_eval.export import FIXTURE_SUITE, REPO_ROOT, Suite, suite_cases
from tests.real_world.cases import CASES
from tests.real_world.gh_game_source_utils import (
    CACHE_DIR,
    Case,
    CheckoutError,
    checkout_case,
    tree_hash,
)

SNAPSHOT = REPO_ROOT / "tests/evals/reference_data.json"
WORKERS = 8
RESULTS_CACHE = CACHE_DIR.parent / "case-checks.json"
# What a cached result depends on besides the case and the reference data
CODE = [
    *sorted((REPO_ROOT / "src/adtech_agents/tools").glob("*.py")),
    *(REPO_ROOT / "src/adtech_agents" / name for name in ("schemas.py", "reference_data.py")),
    REPO_ROOT / "src/adtech_agents/config.py",
    REPO_ROOT / "tests/changes.py",
    REPO_ROOT / "tests/real_world/gh_game_source_utils.py",
    Path(__file__),
]
_RESULTS = TypeAdapter(dict[str, list[str]])


class CaseCheck(BaseModel):
    case_id: str
    problems: list[str]


def check_suite(
    suite: Suite, reference: ReferenceData, only: list[str] | None = None
) -> list[CaseCheck]:
    """
    One check per scored case of the suite (or only `only`); the admon suite has nothing to check.
    """
    config = Config()
    checks: list[Callable[[], CaseCheck]] = []
    cached = _load_results()
    keys: dict[str, str] = {}
    if suite == "fixtures":
        for case in load_cases(FIXTURE_SUITE):
            if not only or case.case_id in only:
                app = (FIXTURE_SUITE.parent / case.fixture).resolve()
                checks.append(lambda c=case, a=app: _check_fixture(c, a, reference, config))
    elif suite in ("real-world", "board"):
        base = _digest(reference.model_dump_json(), *(path.read_bytes() for path in CODE))
        keys = {real.case_id: _digest(base, repr(real)) for real in CASES}
        for real in suite_cases(suite):
            if not only or real.case_id in only:
                if (key := keys[real.case_id]) in cached:
                    known = CaseCheck(case_id=real.case_id, problems=cached[key])
                    checks.append(lambda known=known: known)
                else:
                    checks.append(lambda c=real: _check_real_world(c, reference, config))
    with ThreadPoolExecutor(WORKERS) as pool:
        results = list(pool.map(lambda check: check(), checks))
    if keys:
        # Results for old code, data or cases do not pile up
        current = set(keys.values())
        kept = {key: problems for key, problems in cached.items() if key in current}
        _save_results(kept | {keys[r.case_id]: r.problems for r in results})
    return results


def reference_problems(case: ScoredCase, projects: list[ProjectInfo]) -> list[str]:
    """
    Where the inspection of the case's app and the case's expected findings disagree.
    """
    expected = {finding.rule_id for finding in case.expected_findings}
    allowed = expected | {finding.rule_id for finding in case.acceptable_findings}
    problems = []

    outdated = [
        (dependency, project.latest_sdk_version)
        for project in projects
        for dependency in project.dependencies
        if dependency.allows_latest_version is False
    ]
    if "MAX-SDK-OUTDATED" not in allowed:
        for dependency, latest in outdated:
            version = getattr(dependency, "resolved_version", None) or dependency.version
            problems.append(
                f"{dependency.name} {version} ({dependency.source_file}) does not allow the "
                f"newest release, {latest}, but the case does not expect MAX-SDK-OUTDATED"
            )
    if "MAX-SDK-OUTDATED" in expected and not outdated:
        latest = ", ".join(sorted({project.latest_sdk_version for project in projects}))
        problems.append(
            f"The case expects MAX-SDK-OUTDATED, but its SDK allows the newest release, {latest}"
        )

    plists = [
        plist
        for project in projects
        if isinstance(project, IosProjectInfo)
        for plist in project.info_plists
    ]
    # A plist that lists some IDs but not all: what a new ID in AppLovin's list looks like. One
    # with none may be an extension's, which the rule does not count.
    partial = [p for p in plists if p.skadnetwork_id_count and p.missing_applovin_skadnetwork_ids]
    if "MAX-SKADNETWORK-MISSING" not in allowed:
        for plist in partial:
            missing = plist.missing_applovin_skadnetwork_ids
            problems.append(
                f"{plist.path} lacks {len(missing)} of AppLovin's SKAdNetwork IDs "
                f"({', '.join(missing[:3])}{', …' if len(missing) > 3 else ''}), but the case "
                "does not expect MAX-SKADNETWORK-MISSING"
            )
    if "MAX-SKADNETWORK-MISSING" in expected and not any(
        p.missing_applovin_skadnetwork_ids for p in plists
    ):
        problems.append(
            "The case expects MAX-SKADNETWORK-MISSING, but no Info.plist lacks any of AppLovin's "
            "SKAdNetwork IDs"
        )
    return problems


def _check_fixture(
    case: ScoredCase, app: Path, reference: ReferenceData, config: Config
) -> CaseCheck:
    return CaseCheck(case_id=case.case_id, problems=_inspected(case, app, reference, config))


def _check_real_world(case: Case, reference: ReferenceData, config: Config) -> CaseCheck:
    scored = ScoredCase(
        case_id=case.case_id,
        expected_findings=case.expected_findings or [],
        acceptable_findings=case.acceptable_findings,
    )
    try:
        with checkout_case(case) as app:
            problems = []
            actual = tree_hash(app)
            if actual != case.tree_hash:
                problems.append(
                    f"Its checkout's tree hash is {actual}, not the recorded {case.tree_hash}"
                )
            problems += _inspected(scored, app, reference, config)
    except CheckoutError as exc:
        problems = [f"It does not check out: {exc}"]
    return CaseCheck(case_id=case.case_id, problems=problems)


def _inspected(case: ScoredCase, app: Path, reference: ReferenceData, config: Config) -> list[str]:
    try:
        projects = inspect_app_project(app, config, reference)
    except (UnsupportedProjectError, OSError) as exc:
        return [f"Inspecting it failed: {exc}"]
    return reference_problems(case, projects)


def _digest(*parts: str | bytes) -> str:
    sha = hashlib.sha256()
    for part in parts:
        data = part.encode() if isinstance(part, str) else part
        sha.update(len(data).to_bytes(8, "big") + data)
    return sha.hexdigest()


def _load_results() -> dict[str, list[str]]:
    try:
        return _RESULTS.validate_json(RESULTS_CACHE.read_bytes())
    except (OSError, ValidationError):
        return {}


def _save_results(results: dict[str, list[str]]) -> None:
    with contextlib.suppress(OSError):
        RESULTS_CACHE.parent.mkdir(parents=True, exist_ok=True)
        RESULTS_CACHE.write_text(json.dumps(results))

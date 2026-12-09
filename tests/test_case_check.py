from __future__ import annotations

from adtech_agents.reference_data import ReferenceData, load_reference_data
from tests.harbor_eval.check import SNAPSHOT, check_suite


def _problems(reference: ReferenceData, *case_ids: str) -> dict[str, list[str]]:
    return {c.case_id: c.problems for c in check_suite("fixtures", reference, list(case_ids))}


def test_every_fixture_agrees_with_the_snapshot() -> None:
    checks = check_suite("fixtures", load_reference_data(SNAPSHOT))
    assert len(checks) > 40
    assert [c for c in checks if c.problems] == []


def test_a_new_release_and_skadnetwork_id_are_caught() -> None:
    snapshot = load_reference_data(SNAPSHOT)
    newer = snapshot.model_copy(
        update={
            "latest_sdk_version": "99.0.0",
            "skadnetwork_ids": [*snapshot.skadnetwork_ids, "zzzzzzzzzz.skadnetwork"],
        }
    )
    problems = _problems(
        newer,
        "ios_swift_max_clean",
        "ios_swift_max_sdk_outdated",
        "ios_swift_max_skadnetwork_missing",
        "ios_swift_max_decoy_extension_plist",
    )
    [sdk, skadnetwork] = problems["ios_swift_max_clean"]
    assert sdk.startswith("AppLovinSDK ") and "newest release, 99.0.0" in sdk
    assert "MAX-SDK-OUTDATED" in sdk
    assert "lacks 1 of AppLovin's SKAdNetwork IDs (zzzzzzzzzz.skadnetwork)" in skadnetwork
    # Each still expects the rule the new data triggers, or lists none of the IDs
    [only_skadnetwork] = problems["ios_swift_max_sdk_outdated"]
    assert "MAX-SKADNETWORK-MISSING" in only_skadnetwork
    assert problems["ios_swift_max_skadnetwork_missing"] == [
        p for p in problems["ios_swift_max_skadnetwork_missing"] if "MAX-SDK-OUTDATED" in p
    ]


def test_an_expected_finding_the_reference_data_no_longer_shows_is_caught() -> None:
    # The fixture pins 13.6.4, so reference data where that is the newest admits it
    older = load_reference_data(SNAPSHOT).model_copy(update={"latest_sdk_version": "13.6.4"})
    [problem] = _problems(older, "ios_swift_max_sdk_outdated")["ios_swift_max_sdk_outdated"]
    assert problem == (
        "The case expects MAX-SDK-OUTDATED, but its SDK allows the newest release, 13.6.4"
    )

from __future__ import annotations

from typing import Any

import httpx
import pytest

from adtech_agents import reference_data
from adtech_agents.config import Config
from adtech_agents.reference_data import ReferenceDataError, fetch_reference_data

NETWORKS = {
    "MediatedNetworks": [
        {"Name": "ADMOB_NETWORK", "LatestVersions": {"Android": "25.5.0.0", "Ios": "13.11.0.0"}},
        {"Name": "UNITY_NETWORK", "LatestVersions": {"Android": "4.16.0.0", "Ios": "4.21.0.1"}},
        {"Name": "MOLOCO_NETWORK", "LatestVersions": {"Ios": "4.12.0.0"}},
    ]
}
SKAN = {"skadnetwork_ids": [{"skadnetwork_id": "LUDVB6Z3BS.skadnetwork"}]}


def _maven_metadata(*versions: str) -> str:
    listed = "".join(f"<version>{v}</version>" for v in versions)
    return (
        '<?xml version="1.0" encoding="UTF-8"?><metadata><groupId>com.applovin</groupId>'
        f"<versioning><latest>{versions[-1]}</latest><versions>{listed}</versions></versioning>"
        "</metadata>"
    )


def _serve(responses: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Serves each URL's value: a string as the body (Maven XML), anything else as JSON.
    """

    def get(url: str, config: Config) -> httpx.Response:
        body = responses[url]
        if isinstance(body, str):
            return httpx.Response(200, text=body)
        return httpx.Response(200, json=body)

    monkeypatch.setattr(reference_data, "_get", get)


def _all(config: Config, **overrides: Any) -> dict[str, Any]:
    responses: dict[str, Any] = {
        config.SDK_VERSIONS_URL: {"versions": [{"name": "13.7.0"}]},
        config.ANDROID_SDK_VERSIONS_URL: _maven_metadata("13.7.1"),
        config.ADAPTER_VERSIONS_URL: NETWORKS,
        config.SKADNETWORK_IDS_URL: SKAN,
    }
    responses.update({getattr(config, name): value for name, value in overrides.items()})
    return responses


def test_fetch_picks_newest_releases_adapters_and_lowercases_ids(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = Config()
    ios = ["13.6.4", "13.10.0", "13.7.0", "14.0.0-beta1"]
    android = ["9.15.3", "13.10.0", "13.7.1", "14.0.0-beta1"]
    _serve(
        _all(
            config,
            SDK_VERSIONS_URL={"versions": [{"name": v} for v in ios]},
            ANDROID_SDK_VERSIONS_URL=_maven_metadata(*android),
        ),
        monkeypatch,
    )
    data = fetch_reference_data(config)
    assert data.latest_sdk_version == "13.10.0"
    assert data.adapter_versions == {
        "AppLovinMediationGoogleAdapter": "13.11.0.0",
        "AppLovinMediationUnityAdsAdapter": "4.21.0.1",
    }
    assert data.skadnetwork_ids == ["ludvb6z3bs.skadnetwork"]
    assert data.latest_android_sdk_version == "13.10.0"
    assert data.android_adapter_versions == {
        "com.applovin.mediation:google-adapter": "25.5.0.0",
        "com.applovin.mediation:unityads-adapter": "4.16.0.0",
    }


def test_fetch_without_releases_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    config = Config()
    _serve(_all(config, SDK_VERSIONS_URL={"versions": [{"name": "14.0.0-beta1"}]}), monkeypatch)
    with pytest.raises(ReferenceDataError, match="no AppLovinSDK releases"):
        fetch_reference_data(config)


def test_fetch_without_android_releases_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    config = Config()
    _serve(_all(config, ANDROID_SDK_VERSIONS_URL=_maven_metadata("14.0.0-beta1")), monkeypatch)
    with pytest.raises(ReferenceDataError, match="no applovin-sdk releases"):
        fetch_reference_data(config)


def test_fetch_with_unparseable_maven_metadata_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    config = Config()
    _serve(_all(config, ANDROID_SDK_VERSIONS_URL="<metadata>"), monkeypatch)
    with pytest.raises(ReferenceDataError, match="cannot parse"):
        fetch_reference_data(config)


@pytest.mark.parametrize(
    ("platform", "message"),
    [
        ("Ios", "no iOS adapter version for UNITY_NETWORK"),
        ("Android", "no Android adapter version for UNITY_NETWORK"),
    ],
)
def test_fetch_without_adapter_version_fails(
    platform: str, message: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = Config()
    networks = {
        "MediatedNetworks": [
            {"Name": "ADMOB_NETWORK", "LatestVersions": {"Android": "1.0", "Ios": "1.0"}},
            {"Name": "UNITY_NETWORK", "LatestVersions": {"Android": "1.0", "Ios": "1.0"}},
        ]
    }
    del networks["MediatedNetworks"][1]["LatestVersions"][platform]
    _serve(_all(config, ADAPTER_VERSIONS_URL=networks), monkeypatch)
    with pytest.raises(ReferenceDataError, match=message):
        fetch_reference_data(config)


def test_http_error_becomes_reference_data_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(url: str, **kwargs: Any) -> httpx.Response:
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(httpx, "get", fail)
    with pytest.raises(ReferenceDataError, match="cannot fetch"):
        fetch_reference_data(Config())

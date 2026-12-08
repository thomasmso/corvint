"""
Reference data from outside the repository, fetched by our code from the fixed URLs in `Config`
(never by the model): the newest published AppLovin SDK versions for iOS and Android, the newest
adapter versions for both, and AppLovin's SKAdNetwork IDs.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import httpx
from pydantic import BaseModel

from adtech_agents.config import Config

ADAPTER_PODS = {
    "ADMOB_NETWORK": "AppLovinMediationGoogleAdapter",
    "UNITY_NETWORK": "AppLovinMediationUnityAdsAdapter",
}
"""
Integration Manager network name -> CocoaPods adapter pod, for the networks we install.
"""

ADAPTER_ARTIFACTS = {
    "ADMOB_NETWORK": "com.applovin.mediation:google-adapter",
    "UNITY_NETWORK": "com.applovin.mediation:unityads-adapter",
}
"""
Integration Manager network name -> Maven adapter artifact (group:artifact), for the same networks.
"""


class ReferenceDataError(Exception):
    """
    Reference data could not be fetched, so the run stops instead of auditing without it.
    """


class ReferenceData(BaseModel):
    latest_sdk_version: str
    """
    Newest `AppLovinSDK` release on CocoaPods trunk (pre-releases excluded).
    """
    adapter_versions: dict[str, str]
    """
    Adapter pod (one per `ADAPTER_PODS` entry) -> newest iOS adapter version.
    """
    skadnetwork_ids: list[str]
    """
    AppLovin's SKAdNetwork IDs, lowercase.
    """
    latest_android_sdk_version: str
    """
    Newest `com.applovin:applovin-sdk` release on Maven Central (pre-releases excluded).
    """
    android_adapter_versions: dict[str, str]
    """
    Adapter artifact (one per `ADAPTER_ARTIFACTS` entry) -> newest Android adapter version.
    """


def fetch_reference_data(config: Config) -> ReferenceData:
    versions = _get_json(config.SDK_VERSIONS_URL, config)["versions"]
    releases = [v["name"] for v in versions if _is_release(v["name"])]
    if not releases:
        raise ReferenceDataError(f"no AppLovinSDK releases at {config.SDK_VERSIONS_URL}")

    android_releases = [
        v for v in _maven_versions(config.ANDROID_SDK_VERSIONS_URL, config) if _is_release(v)
    ]
    if not android_releases:
        raise ReferenceDataError(f"no applovin-sdk releases at {config.ANDROID_SDK_VERSIONS_URL}")

    networks = _get_json(config.ADAPTER_VERSIONS_URL, config)["MediatedNetworks"]
    ios_versions = _latest_adapter_versions(networks, "Ios", config)
    android_versions = _latest_adapter_versions(networks, "Android", config)

    skan = _get_json(config.SKADNETWORK_IDS_URL, config)["skadnetwork_ids"]
    return ReferenceData(
        latest_sdk_version=max(releases, key=version_key),
        adapter_versions={pod: ios_versions[name] for name, pod in ADAPTER_PODS.items()},
        skadnetwork_ids=sorted(item["skadnetwork_id"].lower() for item in skan),
        latest_android_sdk_version=max(android_releases, key=version_key),
        android_adapter_versions={
            artifact: android_versions[name] for name, artifact in ADAPTER_ARTIFACTS.items()
        },
    )


def load_reference_data(path: Path) -> ReferenceData:
    return ReferenceData.model_validate_json(path.read_text(encoding="utf-8"))


def version_key(version: str) -> tuple[int, ...]:
    """
    `"13.6.4"` -> `(13, 6, 4)`, for comparing numeric versions.
    """
    return tuple(int(part) for part in version.split("."))


def _is_release(version: str) -> bool:
    return all(part.isdigit() for part in version.split("."))


def _latest_adapter_versions(
    networks: list[dict[str, Any]], platform: str, config: Config
) -> dict[str, str]:
    """
    Integration Manager network name -> newest adapter version on `platform` ("Ios" or "Android"),
    for every network in `ADAPTER_PODS`.
    """
    versions = {n["Name"]: n.get("LatestVersions", {}).get(platform) for n in networks}
    missing = [name for name in ADAPTER_PODS if not versions.get(name)]
    if missing:
        raise ReferenceDataError(
            f"no {'iOS' if platform == 'Ios' else platform} adapter version for "
            f"{', '.join(missing)} at {config.ADAPTER_VERSIONS_URL}"
        )
    return {name: versions[name] for name in ADAPTER_PODS}


def _maven_versions(url: str, config: Config) -> list[str]:
    try:
        root = ET.fromstring(_get(url, config).text)
    except ET.ParseError as exc:
        raise ReferenceDataError(f"cannot parse {url}: {exc}") from exc
    return [v.text.strip() for v in root.iterfind("versioning/versions/version") if v.text]


def _get_json(url: str, config: Config) -> Any:
    try:
        return _get(url, config).json()
    except ValueError as exc:
        raise ReferenceDataError(f"cannot fetch {url}: {exc}") from exc


def _get(url: str, config: Config) -> httpx.Response:
    try:
        response = httpx.get(url, timeout=config.HTTP_TIMEOUT_SECONDS, follow_redirects=True)
        response.raise_for_status()
        return response
    except httpx.HTTPError as exc:
        raise ReferenceDataError(f"cannot fetch {url}: {exc}") from exc

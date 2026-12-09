"""
The mock MAX API's account for the real-world cases: the `[max_app]` apps and ad units of
`games.toml`, with Google AdMob and Unity Ads enabled (the adapters the forks integrate). A case
can change it (`AccountChanges`): the board suite's account-only defects.

The SDK key and AdMob app IDs are made up: the real SDK key stays in ~/.gradle/gradle.properties,
and the AdMob app IDs only need to differ from Google's sample ID, which the forks ship.
"""

from __future__ import annotations

import base64
import hashlib
import threading
from collections.abc import Iterator
from contextlib import contextmanager

from adtech_agents.max_api.schemas import AdFormat, AdUnit, App, MaxAccount, Network
from adtech_agents.max_api.server import make_server
from adtech_agents.rules import PLATFORM_NAMES, Platform
from tests.real_world.gh_game_source_utils import NO_CHANGES, AccountChanges, MaxApp, load_max_app

# Shaped like a real SDK key (86 URL-safe characters)
FAKE_SDK_KEY = base64.urlsafe_b64encode(hashlib.sha512(b"corvint mock MAX API").digest())[
    :86
].decode()

ADMOB_APP_IDS: dict[Platform, str] = {
    "android": "ca-app-pub-6408203716248179~2719405863",
    "ios": "ca-app-pub-6408203716248179~9081734562",
}

INTEGRATED_NETWORKS = ("ADMOB_NETWORK", "UNITY_NETWORK")
NETWORKS = {
    "ADMOB_NETWORK": "Google AdMob",
    "UNITY_NETWORK": "Unity Ads",
    "MINTEGRAL_NETWORK": "Mintegral",
}
"""
Integration Manager name -> display name, for the networks the forks integrate and those a case
enables without an adapter.
"""


def max_account(max_app: MaxApp | None = None, changes: AccountChanges = NO_CHANGES) -> MaxAccount:
    max_app = max_app or load_max_app()
    networks = [*INTEGRATED_NETWORKS, *changes.enabled_networks]
    packages: dict[Platform, str] = {
        "android": max_app.android_package,
        "ios": max_app.ios_bundle_id,
    }
    apps = [
        App(
            id=f"{platform}-{package}",
            name=f"{package.rsplit('.', 1)[-1]} ({PLATFORM_NAMES[platform]})",
            platform=platform,
            package_name=package,
            admob_app_id=ADMOB_APP_IDS[platform],
            networks=[
                Network(
                    name=name,
                    display_name=NETWORKS[name],
                    enabled=name not in changes.disabled_networks,
                )
                for name in networks
            ],
        )
        for platform, package in packages.items()
    ]
    ad_units = [
        AdUnit(
            id=unit_id,
            name=f"{PLATFORM_NAMES[app.platform]} {ad_format}",
            app_id=app.id,
            platform=app.platform,
            format=_ad_format(ad_format),
            enabled=unit_id not in changes.disabled_ad_units,
        )
        for app in apps
        for ad_format, unit_id in max_app.ad_units[app.platform].items()
    ]
    return MaxAccount(sdk_key=FAKE_SDK_KEY, apps=apps, ad_units=ad_units)


@contextmanager
def running_max_api(
    account: MaxAccount, api_key: str, latency_seconds: float = 0.0
) -> Iterator[str]:
    """
    Serve `account` on a free local port in a background thread; yields the base URL.
    """
    server = make_server(account, api_key, latency_seconds=latency_seconds)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    try:
        yield f"http://{host!s}:{port}"
    finally:
        server.shutdown()
        server.server_close()


def _ad_format(name: str) -> AdFormat:
    match name:
        case "interstitial" | "rewarded" | "banner" | "mrec" | "app_open" | "native":
            return name
    raise ValueError(f"games.toml: unknown ad format {name}")

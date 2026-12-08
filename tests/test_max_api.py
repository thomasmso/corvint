from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest

from adtech_agents import cli
from adtech_agents.max_api.schemas import MaxAccount
from adtech_agents.max_api.server import make_server
from tests.real_world.gh_game_source_utils import load_max_app
from tests.real_world.max_account import ADMOB_APP_IDS, FAKE_SDK_KEY, max_account

API_KEY = "test-api-key"
LATENCY = 0.2


@pytest.fixture(scope="module")
def account() -> MaxAccount:
    return max_account()


@pytest.fixture(scope="module")
def client(account: MaxAccount) -> Iterator[httpx.Client]:
    server = make_server(account, API_KEY, latency_seconds=LATENCY)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    headers = {"Authorization": f"Bearer {API_KEY}"}
    with httpx.Client(base_url=f"http://{host!s}:{port}", headers=headers) as client:
        yield client
    server.shutdown()
    server.server_close()


def test_data_is_the_max_app_of_games_toml(account: MaxAccount) -> None:
    max_app = load_max_app()
    assert {(app.platform, app.package_name) for app in account.apps} == {
        ("android", max_app.android_package),
        ("ios", max_app.ios_bundle_id),
    }
    assert {(u.platform, u.format, u.id) for u in account.ad_units} == {
        (platform, ad_format, unit_id)
        for platform, units in max_app.ad_units.items()
        for ad_format, unit_id in units.items()
    }
    assert len(account.sdk_key) == 86
    assert all("3940256099942544" not in app_id for app_id in ADMOB_APP_IDS.values())


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong"}])
def test_requests_without_the_api_key_are_rejected(
    client: httpx.Client, headers: dict[str, str]
) -> None:
    response = httpx.get(client.base_url.join("/account"), headers=headers)
    assert response.status_code == 401
    assert FAKE_SDK_KEY not in response.text


def test_account_serves_the_sdk_key(client: httpx.Client) -> None:
    assert client.get("/account").json() == {"sdk_key": FAKE_SDK_KEY}


def test_apps_filter_by_platform_and_package(client: httpx.Client) -> None:
    package = load_max_app().android_package
    assert len(client.get("/apps").json()) == 2
    [app] = client.get("/apps", params={"platform": "android", "package_name": package}).json()
    assert app["admob_app_id"] == ADMOB_APP_IDS["android"]
    assert {n["name"] for n in app["networks"]} == {"ADMOB_NETWORK", "UNITY_NETWORK"}
    assert client.get("/apps", params={"package_name": "com.example.other"}).json() == []


def test_app_ad_units_and_networks(client: httpx.Client, account: MaxAccount) -> None:
    app = account.apps[0]
    assert client.get(f"/apps/{app.id}").json()["package_name"] == app.package_name
    units = client.get(f"/apps/{app.id}/ad_units").json()
    assert {u["id"] for u in units} == {u.id for u in account.ad_units if u.app_id == app.id}
    assert len(client.get(f"/apps/{app.id}/networks").json()) == len(app.networks)

    unit = account.ad_units[0]
    assert client.get(f"/ad_units/{unit.id}").json() == unit.model_dump()


@pytest.mark.parametrize("path", ["/apps/nope", "/apps/nope/ad_units", "/ad_units/nope", "/x"])
def test_unknown_objects_are_404(client: httpx.Client, path: str) -> None:
    response = client.get(path)
    assert response.status_code == 404
    assert "error" in response.json()


def test_every_request_waits(client: httpx.Client) -> None:
    start = time.monotonic()
    client.get("/account")
    assert time.monotonic() - start >= LATENCY


def test_serve_needs_an_api_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, account: MaxAccount
) -> None:
    path = tmp_path / "account.json"
    path.write_text(account.model_dump_json())
    monkeypatch.setattr(cli, "load_dotenv", lambda *args, **kwargs: None)
    monkeypatch.delenv("MAX_API_KEY", raising=False)
    assert cli.main(["max-api", "serve", "--account", str(path)]) == 2


def test_serve_rejects_bad_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "account.json"
    path.write_text("{}")
    monkeypatch.setattr(cli, "load_dotenv", lambda *args, **kwargs: None)
    monkeypatch.setenv("MAX_API_KEY", API_KEY)
    assert cli.main(["max-api", "serve", "--account", str(path)]) == 1

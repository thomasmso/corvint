"""
AdMon's tools: read-only calls to the publisher's MAX account through the MAX API (the mock in
`adtech_agents.max_api`). This code sends the API key; the model never sees it, nor the SDK key,
which tools return redacted and `check_sdk_key` compares in code.
"""

from __future__ import annotations

import hmac
import json
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

import httpx
from agents import RunContextWrapper, function_tool

from adtech_agents.rules import Platform
from adtech_agents.tools.common import ToolError, tool_error

if TYPE_CHECKING:
    from adtech_agents.board import BoardSeat

SDK_KEY_REDACTED = "<sdk key, redacted>"


@dataclass
class AdMonContext:
    """
    Per-run state handed to every AdMon tool.
    """

    max_api_url: str
    api_key: str = field(repr=False)
    timeout_seconds: float = 20.0
    board_seat: BoardSeat | None = None


class MaxApiUnavailable(ToolError):
    """
    The MAX API could not answer (unreachable, or it refused the API key). Shown to the model.
    """


async def max_api_get(
    ctx: AdMonContext, path: str, params: dict[str, str] | None = None
) -> Any | None:
    """
    The JSON body of `GET path`, or `None` when the account has no such object (404).
    """
    headers = {"Authorization": f"Bearer {ctx.api_key}"}
    async with httpx.AsyncClient(base_url=ctx.max_api_url, timeout=ctx.timeout_seconds) as client:
        try:
            response = await client.get(path, params=params, headers=headers)
        except httpx.HTTPError as exc:
            raise MaxApiUnavailable(
                f"the MAX API could not be reached ({type(exc).__name__})"
            ) from exc
    if response.status_code == httpx.codes.NOT_FOUND:
        return None
    if response.status_code == httpx.codes.UNAUTHORIZED:
        raise MaxApiUnavailable("the MAX API rejected the API key (HTTP 401)")
    if response.status_code != httpx.codes.OK:
        raise MaxApiUnavailable(f"the MAX API answered HTTP {response.status_code}")
    return response.json()


def _segment(value: str) -> str:
    """
    A model-supplied ID as one URL path segment, so it cannot reach another endpoint.
    """
    if not value.strip():
        raise ToolError("the ID must not be empty")
    return quote(value, safe="")


def _not_found(what: str) -> str:
    return json.dumps({"found": False, "detail": f"the account has no {what}"})


async def get_account(ctx: AdMonContext) -> str:
    account = await max_api_get(ctx, "/account")
    has_key = bool(account and account.get("sdk_key"))
    return json.dumps({"sdk_key_set": has_key, "sdk_key": SDK_KEY_REDACTED if has_key else None})


async def check_sdk_key(ctx: AdMonContext, candidate: str) -> str:
    account = await max_api_get(ctx, "/account")
    sdk_key = (account or {}).get("sdk_key") or ""
    matches = bool(sdk_key) and hmac.compare_digest(candidate.strip().encode(), sdk_key.encode())
    return json.dumps({"matches": matches})


async def find_apps(ctx: AdMonContext, platform: Platform | None, package_name: str | None) -> str:
    params = {"platform": platform, "package_name": package_name}
    apps = await max_api_get(ctx, "/apps", {k: v for k, v in params.items() if v})
    return json.dumps({"apps": apps or []})


async def get_app(ctx: AdMonContext, app_id: str) -> str:
    app = await max_api_get(ctx, f"/apps/{_segment(app_id)}")
    return _not_found(f"app {app_id}") if app is None else json.dumps({"found": True, "app": app})


async def list_ad_units(ctx: AdMonContext, app_id: str) -> str:
    units = await max_api_get(ctx, f"/apps/{_segment(app_id)}/ad_units")
    return _not_found(f"app {app_id}") if units is None else json.dumps({"ad_units": units})


async def get_ad_unit(ctx: AdMonContext, ad_unit_id: str) -> str:
    unit = await max_api_get(ctx, f"/ad_units/{_segment(ad_unit_id)}")
    if unit is None:
        return _not_found(f"ad unit {ad_unit_id}")
    return json.dumps({"found": True, "ad_unit": unit})


async def list_networks(ctx: AdMonContext, app_id: str) -> str:
    networks = await max_api_get(ctx, f"/apps/{_segment(app_id)}/networks")
    if networks is None:
        return _not_found(f"app {app_id}")
    return json.dumps({"networks": networks})


# Entry points for OAI SDK tool calling. The docstrings are the tool descriptions the model sees.
@function_tool(name_override="get_account", failure_error_function=tool_error)
async def get_account_tool(ctx: RunContextWrapper[AdMonContext]) -> str:
    """
    Whether the account has an SDK key. The key itself is never shown; use check_sdk_key.
    """
    return await get_account(ctx.context)


@function_tool(name_override="check_sdk_key", failure_error_function=tool_error)
async def check_sdk_key_tool(ctx: RunContextWrapper[AdMonContext], candidate: str) -> str:
    """
    Whether a key found elsewhere (e.g. in the app's code) is the account's SDK key.

    Args:
        candidate: The key to check, exactly as found.
    """
    return await check_sdk_key(ctx.context, candidate)


@function_tool(name_override="find_apps", failure_error_function=tool_error)
async def find_apps_tool(
    ctx: RunContextWrapper[AdMonContext], platform: Platform | None, package_name: str | None
) -> str:
    """
    The account's apps, with their AdMob app ID and mediation networks. Filters are optional.

    Args:
        platform: "android" or "ios", or null for both.
        package_name: Android application ID or iOS bundle ID, e.g. "com.example.game", or null.
    """
    return await find_apps(ctx.context, platform, package_name)


@function_tool(name_override="get_app", failure_error_function=tool_error)
async def get_app_tool(ctx: RunContextWrapper[AdMonContext], app_id: str) -> str:
    """
    One app by its ID (from find_apps).

    Args:
        app_id: The app's ID.
    """
    return await get_app(ctx.context, app_id)


@function_tool(name_override="list_ad_units", failure_error_function=tool_error)
async def list_ad_units_tool(ctx: RunContextWrapper[AdMonContext], app_id: str) -> str:
    """
    Every ad unit of one app: ID, name, platform, format and whether it is enabled.

    Args:
        app_id: The app's ID (from find_apps).
    """
    return await list_ad_units(ctx.context, app_id)


@function_tool(name_override="get_ad_unit", failure_error_function=tool_error)
async def get_ad_unit_tool(ctx: RunContextWrapper[AdMonContext], ad_unit_id: str) -> str:
    """
    One ad unit by its ID, e.g. one found in the app's code; "found": false if the account has
    none with that ID.

    Args:
        ad_unit_id: The ad unit ID, e.g. "f5df6799ac75cd34".
    """
    return await get_ad_unit(ctx.context, ad_unit_id)


@function_tool(name_override="list_networks", failure_error_function=tool_error)
async def list_networks_tool(ctx: RunContextWrapper[AdMonContext], app_id: str) -> str:
    """
    The mediation networks of one app and whether each is enabled.

    Args:
        app_id: The app's ID (from find_apps).
    """
    return await list_networks(ctx.context, app_id)


ADMON_TOOLS = [
    get_account_tool,
    check_sdk_key_tool,
    find_apps_tool,
    get_app_tool,
    list_ad_units_tool,
    get_ad_unit_tool,
    list_networks_tool,
]

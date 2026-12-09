"""
HTTP server for the mock MAX API. Every request needs `Authorization: Bearer <API key>` and
waits `latency_seconds` before it is answered, like a slow remote API.

    GET /account                    the account's SDK key
    GET /apps?platform=&package_name=
    GET /apps/{app_id}
    GET /apps/{app_id}/ad_units
    GET /apps/{app_id}/networks
    GET /ad_units/{ad_unit_id}

A 404 means the account has no such object. The data is never wrong or stale.
"""

from __future__ import annotations

import hmac
import json
import logging
import re
import time
from collections.abc import Callable
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

from adtech_agents.max_api.schemas import MaxAccount

logger = logging.getLogger(__name__)

Route = Callable[[MaxAccount, re.Match[str], dict[str, str]], Any]


class NotFound(Exception):
    pass


def _account(account: MaxAccount, match: re.Match[str], query: dict[str, str]) -> Any:
    return {"sdk_key": account.sdk_key}


def _apps(account: MaxAccount, match: re.Match[str], query: dict[str, str]) -> Any:
    return [
        app.model_dump()
        for app in account.apps
        if query.get("platform", app.platform) == app.platform
        and query.get("package_name", app.package_name) == app.package_name
    ]


def _find_app(account: MaxAccount, app_id: str) -> Any:
    for app in account.apps:
        if app.id == app_id:
            return app
    raise NotFound(f"no app {app_id}")


def _app(account: MaxAccount, match: re.Match[str], query: dict[str, str]) -> Any:
    return _find_app(account, match["app_id"]).model_dump()


def _app_ad_units(account: MaxAccount, match: re.Match[str], query: dict[str, str]) -> Any:
    app = _find_app(account, match["app_id"])
    return [unit.model_dump() for unit in account.ad_units if unit.app_id == app.id]


def _app_networks(account: MaxAccount, match: re.Match[str], query: dict[str, str]) -> Any:
    return [network.model_dump() for network in _find_app(account, match["app_id"]).networks]


def _ad_unit(account: MaxAccount, match: re.Match[str], query: dict[str, str]) -> Any:
    for unit in account.ad_units:
        if unit.id == match["ad_unit_id"]:
            return unit.model_dump()
    raise NotFound(f"no ad unit {match['ad_unit_id']}")


_ROUTES: list[tuple[re.Pattern[str], Route]] = [
    (re.compile(r"/account"), _account),
    (re.compile(r"/apps"), _apps),
    (re.compile(r"/apps/(?P<app_id>[^/]+)"), _app),
    (re.compile(r"/apps/(?P<app_id>[^/]+)/ad_units"), _app_ad_units),
    (re.compile(r"/apps/(?P<app_id>[^/]+)/networks"), _app_networks),
    (re.compile(r"/ad_units/(?P<ad_unit_id>[^/]+)"), _ad_unit),
]


def make_server(
    account: MaxAccount,
    api_key: str,
    host: str = "127.0.0.1",
    port: int = 0,
    latency_seconds: float = 5.0,
) -> ThreadingHTTPServer:
    """
    A server bound to `host:port` (port 0 picks a free one; see `server.server_address`). Call
    `serve_forever()` to run it.
    """
    if not api_key:
        raise ValueError("the MAX API needs an API key")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            time.sleep(latency_seconds)
            status, body = self._answer()
            payload = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def _answer(self) -> tuple[HTTPStatus, Any]:
            given = self.headers.get("Authorization", "").removeprefix("Bearer ")
            if not hmac.compare_digest(given.encode(), api_key.encode()):
                return HTTPStatus.UNAUTHORIZED, {"error": "missing or invalid API key"}
            url = urlsplit(self.path)
            query = {key: values[-1] for key, values in parse_qs(url.query).items()}
            for pattern, route in _ROUTES:
                if match := pattern.fullmatch(url.path.rstrip("/")):
                    try:
                        return HTTPStatus.OK, route(account, match, query)
                    except NotFound as exc:
                        return HTTPStatus.NOT_FOUND, {"error": str(exc)}
            return HTTPStatus.NOT_FOUND, {"error": f"no endpoint {url.path}"}

        def log_message(self, format: str, *args: Any) -> None:
            # The request line only; headers (with the API key) are never logged
            logger.info(f"max-api: {format % args}")

    return _Server((host, port), Handler)


class _Server(ThreadingHTTPServer):
    # The default backlog of 5 refuses connections when agents send requests in parallel
    request_queue_size = 64

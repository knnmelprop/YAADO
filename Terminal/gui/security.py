"""Access control for the local GUI server.

The server runs solvers and writes files, so another web page or another user on the
machine must not reach it. As in Jupyter, a request needs the token created at startup,
and must be addressed to this server by its local name.
"""

from __future__ import annotations

import secrets
from http.cookies import CookieError, SimpleCookie
from urllib.parse import parse_qs

from starlette.datastructures import Headers
from starlette.responses import PlainTextResponse, Response
from starlette.types import ASGIApp, Receive, Scope, Send

TOKEN_HEADER = "x-yaado-token"
#: Static files of the frontend. They hold no user data and load without the token.
PUBLIC_PREFIX = "/assets/"

_NO_TOKEN = (
    "This page needs the link that YAADO printed in the terminal.\n"
    "Copy that link, with its token, or run yaado again.\n"
)


def cookie_name(port: int) -> str:
    """Name of the token cookie. Browsers share cookies between ports, hence the port."""
    return f"yaado-token-{port}"


class LocalAccessMiddleware:
    """Reject requests from other sites, for other host names, or without the token.

    Checking the Host header stops DNS rebinding, where a hostile site points its own name
    at 127.0.0.1. Checking Origin stops other local pages, which browsers count as the same
    site and send this server's cookie from.

    Args:
        app: Application to protect.
        token: Token that a request must carry in its cookie, header or query string.
        port: Port the server listens on.
    """

    def __init__(self, app: ASGIApp, token: str, port: int) -> None:
        self.app = app
        self.token = token
        self.cookie = cookie_name(port)
        self.hosts = frozenset({f"127.0.0.1:{port}", f"localhost:{port}"})
        self.origins = frozenset(f"http://{host}" for host in self.hosts)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Pass an allowed request on, and answer any other one here."""
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        refusal = self._refusal(scope)
        if refusal is None:
            await self.app(scope, receive, send)
        elif scope["type"] == "websocket":
            await receive()
            await send({"type": "websocket.close", "code": 1008})
        else:
            await refusal(scope, receive, send)

    def _refusal(self, scope: Scope) -> Response | None:
        """Answer for a request that must not pass, or None to let it through."""
        headers = Headers(scope=scope)
        if headers.get("host") not in self.hosts:
            return PlainTextResponse("Unknown host name.\n", status_code=400)
        origin = headers.get("origin")
        if origin is not None and origin not in self.origins:
            return PlainTextResponse("Requests from other sites are not allowed.\n", status_code=403)
        if scope["path"].startswith(PUBLIC_PREFIX) or self._has_token(scope, headers):
            return None
        return PlainTextResponse(_NO_TOKEN, status_code=403)

    def _has_token(self, scope: Scope, headers: Headers) -> bool:
        """Whether the request carries the startup token."""
        cookies = SimpleCookie()
        try:
            cookies.load(headers.get("cookie", ""))
        except CookieError:
            cookies.clear()
        candidates = [
            headers.get(TOKEN_HEADER, ""),
            cookies[self.cookie].value if self.cookie in cookies else "",
            *parse_qs(scope.get("query_string", b"").decode("latin-1")).get("token", []),
        ]
        expected = self.token.encode()
        return any(secrets.compare_digest(item.encode(), expected) for item in candidates)

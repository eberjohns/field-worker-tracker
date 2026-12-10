"""Security headers on every API response (audit 2026-12-01 M7, doc 14 "Headers").

The VPS edge proxy sets the same headers for the whole site and replaces these (its header block
is deferred, so a response never carries two copies). On Render nothing sits in front of the API,
so the API sends them itself; the static site's headers are set in Render (runbook 09 §2).

A pure ASGI middleware: it only adds headers to ``http.response.start``, so streamed responses
(the live map's event stream) pass through untouched.
"""

from typing import Final

from starlette.types import ASGIApp, Message, Receive, Scope, Send

# API responses are JSON or files: nothing may load from them, and nothing may frame them.
API_CSP: Final[str] = "default-src 'none'; frame-ancestors 'none'"
HSTS: Final[str] = "max-age=31536000; includeSubDomains"
# FastAPI's own docs pages load their scripts from a CDN: no CSP there.
_DOCS_PATHS: Final[tuple[str, ...]] = ("/docs", "/redoc")

BASE_HEADERS: Final[tuple[tuple[bytes, bytes], ...]] = (
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"strict-origin-when-cross-origin"),
    (b"permissions-policy", b"camera=(), microphone=(), payment=(), usb=()"),
)


def _is_https(scope: Scope) -> bool:
    if scope.get("scheme") == "https":
        return True
    for name, value in scope.get("headers") or []:
        if name == b"x-forwarded-proto":
            return value.split(b",")[0].strip().lower() == b"https"
    return False


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        extra: list[tuple[bytes, bytes]] = list(BASE_HEADERS)
        path = scope.get("path", "")
        if not path.startswith(_DOCS_PATHS):
            extra.append((b"content-security-policy", API_CSP.encode()))
        if _is_https(scope):
            extra.append((b"strict-transport-security", HSTS.encode()))

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers") or [])
                present = {name.lower() for name, _ in headers}
                headers.extend((n, v) for n, v in extra if n not in present)
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_headers)

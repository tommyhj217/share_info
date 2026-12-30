"""서버 하나로 묶는다: 화면과 /api."""
from __future__ import annotations

import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from starlette.applications import Starlette
from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.responses import PlainTextResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from . import web
from .backup import Daily
from .store import Store
from .wiki import Writer

# Referrer-Policy 를 no-referrer 로 두면 브라우저가 폼에 Origin: null 을 보내 same_origin 검사에 걸린다
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
    "X-Content-Type-Options": "nosniff", "Referrer-Policy": "same-origin", "Cache-Control": "no-store",
}
WEB_BODY, API_BODY = 64 * 1024, 1024 * 1024


class Front:
    """정한 주소로 온 요청만 받고(DNS 바꿔치기 막기), 너무 큰 것을 막고, 보안 머리말을 붙인다."""

    def __init__(self, app: ASGIApp, hosts: list[str]) -> None:
        self.app, self.hosts = app, {h.lower() for h in hosts}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        hosts = [v.decode("latin-1").lower() for k, v in scope["headers"] if k == b"host"]
        if len(hosts) != 1 or hosts[0] not in self.hosts:
            return await PlainTextResponse("이 주소로는 열 수 없습니다. 서버의 TK_BASE_URL 과 같은 주소로 들어오세요.", 421)(scope, receive, send)
        if scope["method"] not in ("GET", "HEAD"):
            size = next((v for k, v in scope["headers"] if k == b"content-length"), b"")
            if not size.isdigit() or int(size) > (API_BODY if scope["path"].startswith("/api/") else WEB_BODY):
                return await PlainTextResponse("보낸 내용이 너무 큽니다.", 413)(scope, receive, send)

        async def out(m: Message) -> None:
            if m["type"] == "http.response.start":
                h = MutableHeaders(scope=m)
                for k, v in HEADERS.items():
                    h[k] = v
            await send(m)
        await self.app(scope, receive, out)


def create(store: Store, base_url: str, port: int, daily: Daily, writer: Writer) -> ASGIApp:
    u = urlsplit(base_url)
    if u.scheme not in ("http", "https") or not u.netloc or u.path or u.query:
        raise SystemExit("TK_BASE_URL 은 http://서버주소:8080 처럼 적어 주세요. 뒤에 경로를 붙이지 않습니다.")

    @asynccontextmanager
    async def life(_: Starlette) -> AsyncIterator[None]:
        ts = [threading.Thread(target=x.run, name=type(x).__name__, daemon=True) for x in (daily, writer)]
        for t in ts:
            t.start()
        yield
        daily.stop.set(), writer.stop.set()
        ts[0].join(10)                                         # 만들던 백업이 있으면 마치고 끈다. 쓰던 위키는 다음에 다시 쓴다

    async def missing(_: Request, __: Exception) -> Response:
        return PlainTextResponse("그런 화면이 없습니다.", 404)
    return Front(Starlette(routes=web.routes(store, base_url, daily), lifespan=life, exception_handlers={404: missing}), [u.netloc, f"127.0.0.1:{port}", f"localhost:{port}"])

"""화면과 PC 도구가 부르는 길(/api). 공개하기, 맞음·틀림, 고치기, 지우기, 구성원 바꾸기는 화면에만 있다.

화면은 비밀번호로 만든 쿠키만, /api 는 도구 토큰만 본다. 서로의 것은 통하지 않는다.
글은 모두 글자 그대로 보여 준다(자동 이스케이프, 마크다운·HTML 해석 없음).
"""
from __future__ import annotations

import hmac
import json
import logging
import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from starlette.routing import Route

from . import history, people, wiki
from .backup import KST, Daily
from .people import Me
from .store import Refused, Store

COOKIE = "share_info"
HERE = Path(__file__).parent
log = logging.getLogger("history_server")


def when(s: str) -> str:
    return datetime.fromisoformat(s).astimezone(KST).strftime("%Y-%m-%d %H:%M") if s else ""


def ago(s: str) -> str:
    if not s:
        return ""
    n = max(0, int((datetime.now(UTC) - datetime.fromisoformat(s)).total_seconds()))
    return "방금" if n < 60 else f"{n // 60}분 전" if n < 3600 else f"{n // 3600}시간 전" if n < 86400 else f"{n // 86400}일 전" if n < 7 * 86400 else when(s)[:10]


env = Environment(loader=FileSystemLoader(HERE / "templates"), autoescape=True, undefined=StrictUndefined, trim_blocks=True, lstrip_blocks=True)
env.filters |= {"when": when, "ago": ago, "short": lambda s, n=90: s if len(s) <= n else s[: n - 1] + "…"}
env.globals |= {"CSS": "\n".join((HERE / f).read_text(encoding="utf-8") for f in ("atrimem/console.css", "templates/own.css")), "KINDS": history.KINDS, "CHECK": history.CHECK}


def back_to(path: str) -> str:
    """이 서버 안의 화면으로만 돌아간다."""
    return path if path.startswith("/") and not path.startswith(("//", "/\\")) and not re.search(r"[\x00-\x1f]", path) else "/"


def routes(store: Store, base_url: str, daily: Daily) -> list[Route]:
    Form = dict[str, str]
    View = Callable[[Request, Me, Form], Response]

    def show(page: str, me: Me | None = None, status: int = 200, **data: Any) -> Response:
        menu = []
        if me:
            with store.read() as db:
                menu = people.projects(db, me)[:15]
        return HTMLResponse(env.get_template(page).render({"at": "", "error": "", **data, "me": me, "menu": menu, "base_url": base_url, "backup": daily.status() if me else None}), status)

    def same_origin(req: Request) -> bool:
        origin = req.headers.get("origin")
        return origin is None or origin == f"{req.url.scheme}://{req.headers.get('host')}" or origin == base_url

    def person(view: View) -> Callable[[Request], Awaitable[Response]]:
        """로그인한 사람만. POST 는 화면에 심은 확인값(csrf)까지 맞아야 한다."""
        async def run(req: Request) -> Response:
            me = await run_in_threadpool(people.who, store, req.cookies.get(COOKIE, ""))
            if not me:
                return RedirectResponse(f"/login?next={quote(req.url.path, safe='/')}", 303) if req.method == "GET" else PlainTextResponse("로그인이 필요합니다.", 401)
            form: Form = {}
            if req.method == "POST":
                form = {k: v for k, v in (await req.form(max_files=0, max_fields=30)).items() if isinstance(v, str)}
                if not (same_origin(req) and hmac.compare_digest(form.get("csrf", "").encode(), me.csrf.encode())):
                    return PlainTextResponse("이 화면에서 보낸 요청이 아닙니다. 새로 고친 뒤 다시 해 주세요.", 403)
            try:
                return await run_in_threadpool(view, req, me, form)
            except Refused as e:
                said = str(e)
                return await run_in_threadpool(lambda: show("message.html", me, 404 if said in (people.NONE, history.NOTHING) else 409, text=said))
        return run

    def num(req: Request) -> int:
        n = str(req.path_params["id"])
        if len(n) > 12:
            raise Refused(history.NOTHING)
        return int(n)

    # ---- 로그인
    async def login(req: Request) -> Response:
        nxt = back_to(req.query_params.get("next", "/"))
        if req.method == "GET":
            return show("login.html", next=nxt)
        if not same_origin(req):
            return PlainTextResponse("이 화면에서 보낸 요청이 아닙니다.", 403)
        form = await req.form(max_files=0, max_fields=10)
        try:
            cookie = await run_in_threadpool(people.login, store, str(form.get("name", "")), str(form.get("password", "")), req.client.host if req.client else "")
        except Refused as e:
            return show("login.html", status=401, next=nxt, error=str(e))
        out = RedirectResponse(nxt, 303)
        out.set_cookie(COOKIE, cookie, max_age=people.LOGIN_HOURS * 3600, httponly=True, samesite="lax", secure=base_url.startswith("https://"))
        return out

    async def join(req: Request) -> Response:
        secret = req.path_params["secret"]
        name = await run_in_threadpool(people.invited, store, secret)
        if not name:
            return show("message.html", status=410, text="초대 링크가 이미 쓰였거나 24시간이 지났습니다. 관리자에게 새 링크를 받으세요.")
        if req.method == "GET":
            return show("join.html", name=name)
        if not same_origin(req):
            return PlainTextResponse("이 화면에서 보낸 요청이 아닙니다.", 403)
        form = await req.form(max_files=0, max_fields=10)
        try:
            if form.get("password") != form.get("again"):
                raise Refused("두 비밀번호가 서로 다릅니다.")
            await run_in_threadpool(people.join, store, secret, str(form.get("password", "")))
        except Refused as e:
            return show("join.html", status=400, name=name, error=str(e))
        return RedirectResponse("/login?next=/me", 303)

    def logout(req: Request, me: Me, form: Form) -> Response:
        people.logout(store, req.cookies.get(COOKIE, ""))
        out = RedirectResponse("/login", 303)
        out.delete_cookie(COOKIE)
        return out

    # ---- 보기
    def home(req: Request, me: Me, form: Form) -> Response:
        with store.read() as db:
            got = history.overview(db, me)
        return show("home.html", me, at="/", items=got, problem=people.alone_only(store, base_url))

    def project(req: Request, me: Me, form: Form) -> Response:
        pid, tab, before = num(req), req.query_params.get("show", ""), req.query_params.get("before", "")
        one = int(w) if (w := req.query_params.get("who", "")).isdigit() and len(w) < 10 else 0
        with store.read() as db:
            p = dict(people.inside(db, me, pid))
            days = history.feed(db, me, pid, 41 if tab else 5, before if tab else "", one if tab else 0) if tab in ("", "log") else []
            more = days[39]["ended"] if len(days) > 40 else ""
            rows = history.items(db, me, pid, tuple(k for k in history.KINDS if k != "done"), who=one) if tab == "all" else []
            who, by, page = people.members(db, pid), history.writers(db, me, pid) if tab else [], wiki.view(db, me, pid) if not tab else None
        return show("project.html", me, at=f"/p/{pid}", p=p, tab=tab, days=days[:40], more=more, rows=rows, who=who, w=page, by=by, one=one)

    def team(req: Request, me: Me, form: Form) -> Response:
        with store.read() as db:
            return show("team.html", me, at="/team", rows=history.team(db, me))

    def session(req: Request, me: Me, form: Form) -> Response:
        with store.read() as db:
            return show("session.html", me, s=history.session(db, me, num(req)))

    def item(req: Request, me: Me, form: Form) -> Response:
        with store.read() as db:
            return show("item.html", me, x=history.item(db, me, num(req)))

    def find(req: Request, me: Me, form: Form) -> Response:
        q, pid = req.query_params.get("q", "")[:500], req.query_params.get("p", "")
        with store.read() as db:
            return show("find.html", me, at="/find", q=q, pid=int(pid) if pid.isdigit() and len(pid) < 10 else 0, got=history.find(db, me, q, int(pid) if pid.isdigit() and len(pid) < 10 else 0))

    # ---- 바꾸기
    def act(req: Request, me: Me, form: Form) -> Response:
        kind = req.path_params["kind"]
        history.act(store, me, kind, [num(req)], form.get("do", "?"), form)
        return RedirectResponse(back_to(form.get("back", "/")), 303)

    def setting(req: Request, me: Me, form: Form) -> Response:
        pid = num(req)
        if req.method == "POST":
            what = form.get("do", "")
            people.settle(store, me, pid, what, form)
            return RedirectResponse("/" if what in ("leave", "erase") else f"/p/{pid}" if what == "look" else f"/p/{pid}/set", 303)
        with store.read() as db:
            return show("set.html", me, at=f"/p/{pid}", p=dict(people.inside(db, me, pid)), who=people.members(db, pid), others=people.outside(db, pid))

    def mine(req: Request, me: Me, form: Form) -> Response:
        new = ""
        if req.method == "POST":
            if form.get("revoke", "").isdigit():
                people.revoke(store, me, int(form["revoke"][:12]))
                return RedirectResponse("/me", 303)
            new = people.issue(store, me, form.get("label", ""), int(form["days"]) if form.get("days", "").isdigit() else 90)
        return show("me.html", me, at="/me", new=new, tokens=people.tokens(store, me))

    # ---- PC 도구가 부르는 길
    def api(run: Callable[[Me, dict[str, Any]], dict[str, Any]]) -> Callable[[Request], Awaitable[Response]]:
        async def view(req: Request) -> Response:
            scheme, _, token = req.headers.get("authorization", "").partition(" ")
            me = await run_in_threadpool(people.verify, store, token.strip()) if scheme.lower() == "bearer" else None
            if not me:
                return JSONResponse({"error": "토큰이 맞지 않거나 끊겼습니다. 웹의 '도구 연결' 에서 새로 만들어 `share-info connect` 를 다시 실행하세요."}, 401)
            try:
                try:
                    body = json.loads(await req.body())
                    if not isinstance(body, dict):
                        raise ValueError
                except (ValueError, RecursionError):
                    raise Refused("보낸 내용의 모양이 맞지 않습니다.") from None
                return JSONResponse(await run_in_threadpool(run, me, body))
            except Refused as e:
                return JSONResponse({"error": str(e), "none": str(e) == people.NONE}, 409)
            except Exception as e:                             # 받은 글이 로그에 남지 않게 종류와 자리만
                tb = e.__traceback__
                while tb and tb.tb_next:
                    tb = tb.tb_next
                log.error("api %s failed: %s at %s:%s", req.url.path, type(e).__name__, tb.tb_frame.f_code.co_name if tb else "?", tb.tb_lineno if tb else 0)
                return JSONResponse({"error": "서버에서 처리하지 못했습니다. 저장된 것은 없습니다."}, 500)
        return view

    def open_(run: Callable[[Me, dict[str, Any]], dict[str, Any]]) -> Callable[[Me, dict[str, Any]], dict[str, Any]]:
        """둘 이상이 HTTP 로 쓰면 이력을 주고받지 않는다. PC 는 두었다가 다시 보낸다."""
        def go(me: Me, d: dict[str, Any]) -> dict[str, Any]:
            if why := people.alone_only(store, base_url):
                return {"later": why}
            return run(me, d)
        return go

    def key(d: dict[str, Any]) -> str:
        if not re.fullmatch(r"[0-9a-f]{64}", str(d.get("project"))):
            raise Refused("보낸 내용의 모양이 맞지 않습니다.")
        return str(d["project"])
    calls: dict[str, Callable[[Me, dict[str, Any]], dict[str, Any]]] = {
        "hello": lambda me, d: {"name": me.name, "later": people.alone_only(store, base_url)},
        "project": lambda me, d: people.register(store, me, key(d), str(d.get("name") or "")),
        "session": open_(lambda me, d: history.take(store, me, d)),
        "brief": open_(lambda me, d: history.brief(store, me, key(d))),
        "find": open_(lambda me, d: history.found(store, me, str(d.get("q") or "")[:500])),
    }
    async def healthy(_: Request) -> Response:
        return PlainTextResponse("ok")
    return [Route("/healthz", healthy), Route("/login", login, methods=["GET", "POST"]), Route("/join/{secret}", join, methods=["GET", "POST"]), Route("/logout", person(logout), methods=["POST"]),
            Route("/", person(home)), Route("/find", person(find)), Route("/team", person(team)), Route("/me", person(mine), methods=["GET", "POST"]), Route("/p/{id:int}", person(project)), Route("/p/{id:int}/set", person(setting), methods=["GET", "POST"]),
            Route("/s/{id:int}", person(session)), Route("/i/{id:int}", person(item)), Route("/{kind}/{id:int}/do", person(act), methods=["POST"]),
            *(Route(f"/api/{k}", api(f), methods=["POST"]) for k, f in calls.items())]

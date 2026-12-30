"""/api/… : PC 의 share-info 가 부르는 곳. MCP 와 같은 토큰을 쓴다.

세션의 대화(lines)는 이 파일의 함수 안에서 메모리로만 지나간다. 저장 파일, 로그, 오류 글, 임시 파일, 백업 어디에도 적지 않는다.
요약을 저장한 뒤에만 성공이라고 답하므로, 서버가 도중에 꺼지면 PC 가 두었다가 다시 보낸다.
"""
from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any, Literal
from urllib.parse import urlsplit

import anyio
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from . import azure, decisions, members, summarize, tasks, usage
from .mask import clean
from .store import Actor, Refused, Store, name_key, stamp, text_field

log = logging.getLogger("team_knowledge")
MOST_BYTES = 4 * 1024 * 1024
MOST_CHARS = 240_000             # 한 번에 모델에 보낼 글. PC 가 이보다 작게 줄여 보낸다
AT_ONCE = 2


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class ProjectIn(_In):
    key: str = Field(max_length=64)
    name: str = Field(max_length=200)
    join: bool = False


class LineIn(_In):
    who: str = Field(pattern="^[UPANE]$")
    text: str = Field(max_length=40_000)
    t: str = Field("", max_length=40)
    k: int = Field(0, ge=0, le=100_000)


class SaidIn(_In):
    """사용자가 '결정: …' 으로 직접 적은 것. AI 를 거치지 않는다."""
    topic: str = Field(max_length=500)
    what: str = Field(max_length=4000)
    why: str = Field("", max_length=4000)
    t: str = Field("", max_length=40)
    k: int = Field(0, ge=0, le=100_000)


class SessionIn(_In):
    project: str = Field(max_length=64)
    session: str = Field(pattern="^[0-9a-f]{16,64}$")
    after: int = Field(ge=0)
    upto: int = Field(ge=0)
    tool: str = Field(max_length=40)
    started: str = Field(max_length=40)
    ended: str = Field(max_length=40)
    cut: bool = False
    partial: bool = False
    files: list[str] = Field(default_factory=list, max_length=500)
    lines: list[LineIn] = Field(default_factory=list, max_length=4000)
    said: list[SaidIn] = Field(default_factory=list, max_length=100)


class CheckIn(_In):
    name: str = Field(min_length=1, max_length=60)
    how: Literal["run", "seen"]
    result: Literal["pass", "fail", "unknown", "none"]
    tests: int | None = Field(None, ge=0, le=10_000_000)
    at: str = Field("", max_length=40)
    commit: str = Field("", pattern="^[0-9a-f]{0,40}$")
    same: bool | None = None
    part: bool = False


class EvidenceIn(_In):
    """'다 했다' 는 보고에 붙는 확인 결과. PC 의 share-info 가 기록에서 만든다."""
    project: str = Field(max_length=64)
    report: int = Field(ge=1, le=1_000_000_000)
    at: str = Field(max_length=40)
    commit: str = Field("", pattern="^[0-9a-f]{0,40}$")
    dirty: bool | None = None
    items: list[CheckIn] = Field(default_factory=list, max_length=20)
    cautions: list[str] = Field(default_factory=list, max_length=5)


class DigestIn(_In):
    lines: list[LineIn] = Field(max_length=400)


def _time(s: str) -> str:
    try:
        return stamp(datetime.fromisoformat(s))
    except ValueError:
        return stamp()


def plain_http(base_url: str) -> bool:
    """암호화되지 않고 다른 컴퓨터까지 가는 주소인가."""
    u = urlsplit(base_url)
    return u.scheme != "https" and (u.hostname or "") not in ("127.0.0.1", "localhost", "::1")


def alone_only(store: Store, base_url: str) -> str:
    """HTTP 는 혼자 시험할 때만. 두 사람부터는 가린 대화라도 암호화하지 않고 받지 않는다."""
    if plain_http(base_url) and sum(bool(m["active"]) for m in members.people(store)) > 1:
        return "쓰는 사람이 둘 이상인데 서버 주소가 HTTP 라 세션을 받지 않습니다. 서버를 HTTPS 로 바꾸면 기다리던 것부터 다시 받습니다 (README '팀이 쓰기 전에 HTTPS 로')."
    return ""


def take(store: Store, who: Actor, p: SessionIn) -> dict[str, Any]:
    if again := decisions.had(store, who, p.session, p.after):
        return again
    with store.read() as db:
        decisions.space_of(db, who, p.project, new=True)                          # 모르는 프로젝트면 모델을 부르기 전에 멈춘다
    if p.upto <= p.after or sum(len(x.text) for x in p.lines) > MOST_CHARS:
        raise Refused("보낸 범위가 맞지 않거나 너무 큽니다.")
    lines = [summarize.Line(x.who, clean(x.text)[0], _time(x.t or p.ended), x.k) for x in p.lines]      # PC 가 가렸어도 Azure 로 보내기 전에 한 번 더
    files = [f for f in dict.fromkeys(clean(x)[0] for x in p.files) if summarize.inside(f)]
    got: dict[str, Any] = {"goal": "", "done": [], "failed": [], "remaining": [], "decisions": [], "changes": [], "unplaced": [], "tried": [], "facts": [], "fact_changes": [], "dropped": 0}
    have = decisions.own(store, who, p.project, p.session)
    if any(x.who in "UPA" for x in lines):
        said = " ".join(x.text for x in lines if x.who in "UPA")
        got = summarize.session(usage.Meter(store, who, "session"), lines, files, decisions.nearest(have, said), decisions.nearest(decisions.own(store, who, p.project, p.session, "fact"), said))
    direct = []
    for x in p.said:
        topic, what = text_field("주제", x.topic, 80, one_line=True)[0], " ".join(clean(x.what)[0].split())[:300]
        why = " ".join(clean(x.why)[0].split())[:500]
        if what:
            direct.append({"topic": topic, "what": what, "what_by": "said", "why": why, "why_by": "said" if why else "none", "alternatives": [], "files": [], "t": _time(x.t or p.ended), "k": x.k})
    known = {summarize.key(d["what"]) for d in direct}
    got["changes"] = [d for d in got["changes"] if not d["what"] or summarize.key(d["what"]) not in known]
    for d in list(direct):                                         # 주제까지 직접 적었으니, 같은 주제의 내 결정이 하나면 그것을 바꾸거나 이유를 더한 것이다
        old = [k for k in have if name_key(k.topic) == name_key(d["topic"]) and k.t <= d["t"]]
        if len(old) == 1 and (summarize.key(old[0].what) != summarize.key(d["what"]) or d["why"]):
            direct.remove(d)
            got["changes"].append({**d, "of": old[0].name, "swap": True})
    got["decisions"] = [*direct, *(d for d in got["decisions"] if summarize.key(d["what"]) not in known)]
    head = p.model_dump(exclude={"lines", "files", "said"}) | {"started": _time(p.started), "ended": _time(p.ended), "tool": clean(p.tool)[0][:40]}
    return decisions.collect(store, who, head, got)


def routes(store: Store, base_url: str) -> list[Route]:
    gate = anyio.Semaphore(AT_ONCE)
    Run = Callable[[Request, Actor, Any], Awaitable[Any]]

    def call(model: type[_In] | None, run: Run) -> Callable[[Request], Awaitable[Response]]:
        async def view(req: Request) -> Response:
            scheme, _, token = req.headers.get("authorization", "").partition(" ")
            who = await anyio.to_thread.run_sync(members.verify, store, token.strip()) if scheme.lower() == "bearer" else None
            if not who:
                return JSONResponse({"error": "토큰이 맞지 않거나 끊겼습니다. 웹의 '내 연결' 에서 새로 만들어 `share-info connect` 를 다시 실행하세요."}, 401)
            if model and who.read_only:
                return JSONResponse({"error": "읽기만 하는 토큰입니다. '읽고 올리기' 토큰으로 연결하세요."}, 403)
            try:
                got = await run(req, who, model.model_validate_json(await req.body()) if model else None)
                return JSONResponse(got, headers={"Cache-Control": "no-store"})
            except azure.NotNow as e:
                return JSONResponse({"error": str(e), "later": True, **({"until": e.until} if e.until else {}), **({"stuck": True} if e.stuck else {})}, 503)
            except Refused as e:
                return JSONResponse({"error": str(e)}, 409)
            except ValidationError as e:                           # 넣은 값은 되풀이하지 않는다
                return JSONResponse({"error": "보낸 내용의 모양이 맞지 않습니다: " + "; ".join(f"{'.'.join(str(x) for x in d['loc'][:1])} {d['type']}" for d in e.errors(include_input=False, include_url=False)[:5])}, 400)
            except Exception as e:                                 # 대화가 로그에 남지 않게 종류와 자리만
                tb = e.__traceback__
                while tb and tb.tb_next:
                    tb = tb.tb_next
                log.error("api %s failed: %s at %s:%s", req.url.path, type(e).__name__, tb.tb_frame.f_code.co_name if tb else "?", tb.tb_lineno if tb else 0)
                return JSONResponse({"error": "서버에서 처리하지 못했습니다. 저장된 것은 없습니다.", "later": True}, 500)
        return view

    async def hello(req: Request, who: Actor, _: None) -> Any:
        def get() -> dict[str, Any]:
            with store.read() as db:
                return {"name": db.execute("SELECT name FROM members WHERE id=?", (who.member,)).fetchone()[0], "read_only": who.read_only, "problem": azure.problem() or alone_only(store, base_url) or usage.reached(store)}
        return await anyio.to_thread.run_sync(get)

    async def project(req: Request, who: Actor, p: ProjectIn) -> Any:
        return await anyio.to_thread.run_sync(decisions.register, store, who, p.key, p.name, p.join)

    async def session(req: Request, who: Actor, p: SessionIn) -> Any:
        if why := await anyio.to_thread.run_sync(alone_only, store, base_url):
            raise azure.NotNow(why)
        async with gate:
            return await anyio.to_thread.run_sync(take, store, who, p)

    async def evidence(req: Request, who: Actor, p: EvidenceIn) -> Any:
        if why := await anyio.to_thread.run_sync(alone_only, store, base_url):
            raise azure.NotNow(why)
        items = [{**i.model_dump(), "name": " ".join(clean(i.name)[0].split())[:60], "at": _time(i.at or p.at)} for i in p.items]
        cautions = [" ".join(clean(c[:1000])[0].split())[:300] for c in p.cautions]
        return await anyio.to_thread.run_sync(tasks.attach, store, who, p.report, p.project, _time(p.at), p.commit, p.dirty, items, cautions)

    async def digest(req: Request, who: Actor, p: DigestIn) -> Any:
        if why := await anyio.to_thread.run_sync(alone_only, store, base_url):
            raise azure.NotNow(why)
        if sum(len(x.text) for x in p.lines) > MOST_CHARS:
            raise Refused("보낸 글이 너무 깁니다.")
        async with gate:
            return await anyio.to_thread.run_sync(summarize.digest, usage.Meter(store, who, "digest"), [summarize.Line(x.who, clean(x.text)[0]) for x in p.lines])

    async def known(req: Request, who: Actor, _: None) -> Any:
        return await anyio.to_thread.run_sync(decisions.cached, store, who, req.query_params.get("project", "")[:64])

    return [Route("/api/hello", call(None, hello)), Route("/api/decisions", call(None, known)), Route("/api/project", call(ProjectIn, project), methods=["POST"]),
            Route("/api/sessions", call(SessionIn, session), methods=["POST"]), Route("/api/evidence", call(EvidenceIn, evidence), methods=["POST"]), Route("/api/digest", call(DigestIn, digest), methods=["POST"])]

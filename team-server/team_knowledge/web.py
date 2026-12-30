"""사람이 쓰는 웹 화면. 승인 · 거절 · 되돌리기 · 민감 표시 · 문서 가져오기 · 토큰 만들기 · 프로젝트 구성원은 여기에만 있다.

로그인은 비밀번호로 만든 세션 쿠키만 본다. Authorization 머리말(MCP 토큰)은 읽지 않는다.
글은 모두 글자 그대로 보여 준다(자동 이스케이프, 마크다운·HTML 해석 없음).
"""
from __future__ import annotations

import difflib
import hmac
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException
from starlette.formparsers import MultiPartParser
from starlette.requests import Request
from starlette.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response
from starlette.routing import Route

from . import access, api, azure, decisions, handover, importer, knowledge, members, store as st, tasks, timeline, usage, works
from .backup import KST, Daily
from .store import Actor, Refused, Store

COOKIE = "tk_session"
ACTIONS = {"propose": "제안 올림", "approve": "승인", "reject": "거절", "undo": "되돌림", "post": "인계 올림", "claim": "인계 가져감", "member_add": "사람 추가", "member_invite": "초대 링크 만듦",
           "member_on": "사람 켬", "member_off": "사람 끔", "password_set": "비밀번호 정함", "token_issue": "토큰 만듦", "token_revoke": "토큰 끊음", "scrub": "남은 값 가림",
           "hide": "에이전트에게 숨김", "unhide": "에이전트에게 다시 보임", "merge": "민감한 글로 옮김", "import": "문서 가져옴",
           "collect": "자동으로 모음", "share": "공개함", "unshare": "공개 거둠", "discard": "글을 지움", "confirm": "결정을 확정", "wrong": "틀린 결정으로 표시", "reopen": "확인 전으로 돌림",
           "why": "이유를 적음", "revise": "내 말로 바꿈", "why_said": "내 말로 이유를 더함", "lift": "팀 지식으로 올림", "replace": "결정이 바뀜", "pair_same": "같은 결정으로 묶음", "pair_different": "다른 결정으로 둠", "auto_share": "자동 공유 바꿈", "repo_add": "프로젝트 등록", "field_set": "분야 정함",
           "task_propose": "할 일 제안", "task_add": "할 일 만듦", "task_edit": "할 일 고침", "task_accept": "제안을 받아들임", "task_refuse": "제안을 받지 않음", "task_state": "상태 바꿈", "assign": "담당자 바꿈", "offer": "맡김",
           "accept": "맡은 일을 받음", "give_back": "맡은 일을 돌려줌", "take": "담당자가 바뀜", "report": "보고", "evidence": "확인 결과를 붙임", "link": "할 일과 이음", "memo_add": "메모 적음", "memo_drop": "메모 지움", "memo_task": "메모를 할 일로 옮김",
           "project_add": "프로젝트 만듦", "project_name": "프로젝트 이름 바꿈", "project_shut": "구성원만 보게 닫음", "member_role": "구성원 권한 바꿈", "member_remove": "구성원에서 제거", "summary_on": "대화 요약 켬", "summary_off": "대화 요약 끔",
           "note": "기록 적음", "note_change": "기록을 바꿈", "note_close": "끝냈다고 함", "note_ok": "맞다고 확인", "note_no": "틀렸다고 표시", "said": "사람이 친 글과 맞춰 봄", "work_new": "공통 작업 시작", "work_take": "작업을 맡음",
           "work_state": "작업의 상태 바꿈", "proof": "돌린 확인을 붙임"}
MultiPartParser.spool_max_size = importer.MOST_BYTES * 2       # 받은 파일이 가리기 전에 임시 파일로 디스크에 닿지 않게 메모리에만 둔다
env = Environment(loader=FileSystemLoader(Path(__file__).with_name("templates")), autoescape=True, undefined=StrictUndefined, trim_blocks=True, lstrip_blocks=True)
env.filters["when"] = lambda s: datetime.fromisoformat(s).astimezone(KST).strftime("%Y-%m-%d %H:%M") if s else ""
def _ago(s: str) -> str:
    """AtriMem 의 relative_time 처럼. 일주일이 넘으면 날짜."""
    if not s:
        return ""
    secs = max(0, int((datetime.now(UTC) - datetime.fromisoformat(s)).total_seconds()))
    return "방금" if secs < 60 else f"{secs // 60}분 전" if secs < 3600 else f"{secs // 3600}시간 전" if secs < 86400 else f"{secs // 86400}일 전" if secs < 7 * 86400 else env.filters["when"](s)[:10]


env.filters |= {"ago": _ago, "ai": timeline.ai_name, "short": lambda s: s if len(s) <= 90 else s[:89] + "…"}
TABS = (("", "모두"), ("decision", "정한 것"), ("left", "남은 일과 막힘"), ("tried", "안 된 것"))
CSS = "\n".join((Path(__file__).parent / f).read_text(encoding="utf-8") for f in ("atrimem/console.css", "templates/own.css"))
env.globals.update(CSS=CSS, TABS=TABS, menu=[], at="",ACTIONS=ACTIONS, FIELDS=handover.FIELDS, STATUS=handover.STATUS, SCOPES=members.SCOPES, leftovers=importer.leftovers, CLIENT=importer.CLIENT, TASK=tasks.STATE, PRIORITY=tasks.PRIORITY, ROLES=access.ROLES, KINDS=timeline.KINDS, RESULT=timeline.RESULT)


def _text(r: dict[str, Any]) -> list[str]:
    return [f"요약: {r['summary']}", f"근거: {r['source'] or '적지 않음'}", f"태그: {r['tags']}", "", *r["body"].split("\n")]


def diff(old: dict[str, Any], new: dict[str, Any]) -> list[tuple[str, str]]:
    a, b = _text(old), _text(new)
    out: list[tuple[str, str]] = []
    for op, i, j, k, m in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "equal":
            out += [("same", x) for x in a[i:j]]
        else:
            out += [("del", x) for x in a[i:j]] + [("add", x) for x in b[k:m]]
    return out


def routes(store: Store, base_url: str, daily: Daily) -> list[Route]:
    secure = base_url.startswith("https://")
    View = Callable[[Request, members.Session, dict[str, str]], Response]

    def show(page: str, /, me: members.Session | None = None, status: int = 200, **data: Any) -> Response:
        if me:
            data = {"menu": access.listing(store, Actor(me.member, "web"))[:12], **data}
        return HTMLResponse(env.get_template(page).render(me=me, error=data.pop("error", ""), base_url=base_url, backup=daily.status() if me else None, http_alone=api.plain_http(base_url), **data), status)

    def same_origin(req: Request) -> bool:
        origin = req.headers.get("origin")
        return origin is None or origin == f"{req.url.scheme}://{req.headers.get('host')}" or origin == base_url

    def person(view: View) -> Callable[[Request], Awaitable[Response]]:
        """로그인한 사람만. POST 는 화면에 심은 확인값(csrf)까지 맞아야 한다."""
        async def run(req: Request) -> Response:
            me = await run_in_threadpool(members.session, store, req.cookies.get(COOKIE, ""))
            if not me:
                back = quote(req.url.path, safe="/") if req.method == "GET" else "/"
                return RedirectResponse(f"/login?next={back}", 303) if req.method == "GET" else PlainTextResponse("로그인이 필요합니다.", 401)
            form, files = {}, []
            if req.method == "POST":
                try:
                    got = await req.form(max_files=importer.MOST_FILES if req.url.path == "/import" else 0, max_fields=importer.MOST_FILES + 20)
                except HTTPException:
                    return show("message.html", me, 413, text=f"한 번에 {importer.MOST_FILES}개까지 가져올 수 있습니다. 폴더를 나눠서 다시 골라 주세요.")
                form = {k: v for k, v in got.items() if isinstance(v, str)}
                form["picked"] = ",".join(str(v) for v in got.getlist("pick"))
                files = [(f.filename or "", await f.read()) for f in got.getlist("files") if isinstance(f, UploadFile) and f.filename]
            req.state.files = files
            if req.method == "POST" and not (same_origin(req) and hmac.compare_digest(form.get("csrf", "").encode(), me.csrf.encode())):
                return PlainTextResponse("이 화면에서 보낸 요청이 아닙니다. 새로 고친 뒤 다시 해 주세요.", 403)
            try:
                return await run_in_threadpool(view, req, me, form)
            except Refused as e:
                return show("message.html", me, 409, text=str(e))
            except OverflowError:                              # 저장소가 담을 수 없는 큰 번호
                return show("message.html", me, 409, text="그런 번호가 없습니다.")
        return run

    def web(me: members.Session) -> Actor:
        return Actor(me.member, "web")

    # ---- 로그인
    async def login(req: Request) -> Response:
        nxt = req.query_params.get("next", "/")
        nxt = nxt if nxt.startswith("/") and not nxt.startswith(("//", "/\\")) else "/"
        if req.method == "GET":
            return show("login.html", next=nxt)
        if not same_origin(req):
            return PlainTextResponse("이 화면에서 보낸 요청이 아닙니다.", 403)
        form = await req.form()
        try:
            cookie = await run_in_threadpool(members.login, store, str(form.get("name", "")), str(form.get("password", "")), req.client.host if req.client else "")
        except Refused as e:
            return show("login.html", status=401, next=nxt, error=str(e))
        out = RedirectResponse(nxt, 303)
        out.set_cookie(COOKIE, cookie, max_age=members.SESSION_HOURS * 3600, httponly=True, samesite="lax", secure=secure)
        return out

    async def join(req: Request) -> Response:
        secret = req.path_params["secret"]
        name = await run_in_threadpool(members.invited, store, secret)
        if not name:
            return show("message.html", status=410, text="초대 링크가 이미 쓰였거나 24시간이 지났습니다. 관리자에게 새 링크를 받으세요.")
        if req.method == "GET":
            return show("join.html", name=name)
        if not same_origin(req):
            return PlainTextResponse("이 화면에서 보낸 요청이 아닙니다.", 403)
        form = await req.form()
        try:
            if form.get("password") != form.get("again"):
                raise Refused("두 비밀번호가 서로 다릅니다.")
            await run_in_threadpool(members.join, store, secret, str(form.get("password", "")))
        except Refused as e:
            return show("join.html", status=400, name=name, error=str(e))
        return RedirectResponse("/login?next=/me", 303)

    def logout(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        members.logout(store, req.cookies.get(COOKIE, ""))
        out = RedirectResponse("/login", 303)
        out.delete_cookie(COOKIE)
        return out

    def _off(req: Request) -> int:
        off = req.query_params.get("offset", "0")
        return int(off) if off.isdigit() and len(off) < 9 else 0

    # ---- 첫 화면: 프로젝트마다 무엇이 쌓였나
    def home(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        return show("home.html", me, at="/", items=timeline.overview(store, web(me)), problem=api.alone_only(store, base_url) or (azure.problem() or usage.reached(store) if api.summaries() else ""))

    def more(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        t = tasks.home(store, web(me))["count"]
        return show("more.html", me, at="/more", count=decisions.waiting(store, web(me)), wait=t["know"] + t["task"] + t["claim"] + t["stuck"] + len(works.waiting(store, web(me))))

    def open_(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        """공개하기와 거두기. 세션이면 거기서 정한 것과 안 된 것까지 함께."""
        kind, on = form.get("kind", ""), form.get("on", "")
        if kind not in ("record", "note", "decision") or on not in ("0", "1"):
            raise Refused("무엇을 공개할지 알 수 없습니다.")
        decisions.share(store, web(me), kind, [_num(form, "id")], on == "1", whole=True)
        back = form.get("back", "")
        return RedirectResponse(back if back.startswith("/") and not back.startswith(("//", "/\\")) else "/", 303)

    # ---- 오늘과 확인할 것
    def today(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        return show("today.html", me, t=tasks.home(store, web(me)), hands=handover.listing(store, web(me)), memos=tasks.memos(store, web(me)), count=decisions.waiting(store, web(me)),
                    problem=api.alone_only(store, base_url) or (azure.problem() or usage.reached(store) if api.summaries() else ""), used=usage.today(store), most=usage.limit())

    def ai(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        return show("usage.html", me, u=usage.page(store, web(me)))

    def review(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        return show("review.html", me, works=works.waiting(store, web(me)), items=knowledge.waiting(store, web(me)), tasks=tasks.waiting(store, web(me)), handovers=handover.listing(store, web(me))["items"], alerts=handover.alerts(store, web(me)), count=decisions.waiting(store, web(me)))

    def memo(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        if "id" not in req.path_params:
            tasks.memo_add(store, web(me), form.get("text", ""))
            return RedirectResponse("/today#memo", 303)
        made = tasks.memo_do(store, web(me), req.path_params["id"], form.get("do", ""))
        return RedirectResponse(f"/w/{made}" if made else "/today#memo", 303)

    # ---- 할 일
    def _num(form: dict[str, str], key: str) -> int:
        v = form.get(key, "")
        return int(v) if v.isascii() and v.isdigit() and len(v) < 12 else 0

    def w_list(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        if req.method == "POST":
            tasks.add(store, web(me), form.get("title", ""), form.get("body", ""), form.get("project", ""), _num(form, "priority") or 2, form.get("due", ""), _num(form, "owner") or None)
            return RedirectResponse("/w", 303)
        ask = {k: req.query_params.get(k, "")[:300] for k in ("q", "state", "owner", "project")}
        got = tasks.board(store, web(me), ask["q"], ask["state"] or "open", ask["owner"], ask["project"], _off(req))
        return show("tasks.html", me, ask=ask, got=got, people=tasks.people(store), projects=tasks.projects(store, web(me)))

    def w_month(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        owner = req.query_params.get("owner", "")[:20]
        return show("month.html", me, m=tasks.month(store, web(me), req.query_params.get("month", "")[:20], owner), owner=owner, people=tasks.people(store))

    def w_page(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        tid = req.path_params["id"]
        return show("task.html", me, t=tasks.page(store, web(me), tid), people=tasks.people(store), projects=tasks.projects(store, web(me)), log=st.changes(store, web(me), "task", tid))

    def w_do(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        tid, do, who, seen = req.path_params["id"], form.get("do", ""), web(me), _num(form, "seen")
        if do == "edit":
            tasks.edit(store, who, tid, seen, form.get("title", ""), form.get("body", ""), form.get("project", ""), _num(form, "priority"), form.get("due", ""))
        elif do == "assign":
            tasks.assign(store, who, tid, seen, _num(form, "owner") or None)
        elif do in ("yes", "no"):
            tasks.answer(store, who, tid, seen, do == "yes", _num(form, "owner") or None, form.get("due", ""), form.get("reason", ""))
        elif do in ("accept", "give_back"):
            tasks.respond(store, who, tid, do == "accept", form.get("reason", ""))
        elif do in ("say", "more"):
            tasks.comment(store, who, tid, form.get("text", ""), do == "more")
        elif do in ("hide", "unhide"):
            tasks.page(store, who, tid)                        # 거둔 것은 없는 것으로 답한다
            knowledge.hide(store, who, "task", tid, do == "hide")
        else:
            tasks.set_state(store, who, tid, seen, do, form.get("reason", ""))
        return RedirectResponse("/today" if form.get("back") == "today" else f"/w/{tid}", 303)

    # ---- 지식

    def k_list(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        q, off = req.query_params.get("q", "")[:300], req.query_params.get("offset", "0")
        got = knowledge.search(store, web(me), q, include_proposals=True, limit=50, offset=int(off) if off.isdigit() and len(off) < 9 else 0)
        return show("knowledge.html", me, q=q, got=got, facts=decisions.facts(store, web(me), q) if off == "0" else [])

    def k_page(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        p = knowledge.page(store, web(me), req.path_params["id"])
        changed = diff(p["confirmed"], p["proposed"]) if p["confirmed"] and p["proposed"] else None
        return show("entry.html", me, p=p, diff=changed, log=st.changes(store, web(me), "entry", p["id"]))

    def k_decide(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        eid, do = req.path_params["id"], form.get("do", "")
        if do in ("hide", "unhide"):
            knowledge.hide(store, web(me), "entry", eid, do == "hide")
            return RedirectResponse(f"/k/{eid}", 303)
        if do not in ("approve", "reject", "merge") or not form.get("revision", "").isdigit():
            raise Refused("승인인지 거절인지 알 수 없습니다.")
        if do == "merge":
            return RedirectResponse(f"/k/{knowledge.merge(store, web(me), eid, int(form['revision']))}", 303)
        knowledge.decide(store, web(me), eid, int(form["revision"]), do == "approve", form.get("reason", ""))
        return RedirectResponse(f"/k/{eid}", 303)

    # ---- 결정과 내 기록
    def d_list(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        ask = {k: req.query_params.get(k, "")[:300] for k in ("query", "project", "field", "file")}
        old, only = req.query_params.get("changed") == "1", req.query_params.get("tried") == "1"
        find = lambda **kw: decisions.search(store, web(me), **ask, **kw)  # noqa: E731
        if only:
            return show("decisions.html", me, ask=ask, changed=old, only=True, got=find(limit=50, offset=_off(req), kind="tried"))
        return show("decisions.html", me, ask=ask, changed=old, only=False, got=find(include_changed=old, limit=50, offset=_off(req)), tried=None if _off(req) else find(limit=5, kind="tried"))

    def d_page(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        did = req.path_params["id"]
        return show("decision.html", me, d=decisions.page(store, web(me), did), log=st.changes(store, web(me), "decision", did))

    def d_do(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        did, do = req.path_params["id"], form.get("do", "")
        if do in ("share", "unshare"):
            decisions.share(store, web(me), "decision", [did], do == "share")
        elif do in ("lift", "lift_common"):
            return RedirectResponse(f"/k/{decisions.lift(store, web(me), did, do == 'lift_common')}", 303)
        elif do == "why":
            decisions.set_why(store, web(me), did, form.get("why", ""))
        elif do == "discard":
            decisions.discard(store, web(me), "decision", did)
            return RedirectResponse("/r", 303)
        else:
            decisions.decide(store, web(me), did, do)
        return RedirectResponse(f"/d/{did}", 303)

    def pairs(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        if req.method == "POST":
            a, b, do = form.get("a", ""), form.get("b", ""), form.get("do", "")
            if not (a.isdigit() and b.isdigit()):
                raise Refused("어느 결정인지 알 수 없습니다.")
            decisions.judge(store, web(me), int(a), int(b), do)
            back = form.get("back", "")
            return RedirectResponse(f"/d/{back}" if back.isdigit() else "/pairs", 303)
        return show("pairs.html", me, pairs=decisions.candidates(store, web(me)))

    def r_list(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        b = req.query_params.get("before", "0")
        mine = req.query_params.get("team") != "1"
        return show("records.html", me, mine=mine, projects=decisions.projects(store, web(me)), items=decisions.records(store, web(me), mine, before=int(b) if b.isdigit() and len(b) < 12 else 0))

    def r_do(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        do, picked = form.get("do", ""), form["picked"].split(",")
        if do == "auto" and form.get("project", "").isdigit():
            decisions.set_auto(store, web(me), int(form["project"]), form.get("decisions") == "1", form.get("records") == "1", form.get("tried") == "1")
        elif do == "field" and form.get("project", "").isdigit():
            decisions.set_field(store, web(me), int(form["project"]), form.get("field", ""))
        elif do in ("share", "unshare", "discard"):
            for kind, letter in (("decision", "d"), ("record", "r")):
                ids = [int(x[1:]) for x in picked if x[:1] == letter and x[1:].isdigit()]
                if do == "discard":
                    for i in ids:
                        decisions.discard(store, web(me), kind, i)
                elif ids:
                    decisions.share(store, web(me), kind, ids, do == "share")
        else:
            raise Refused("무엇을 할지 알 수 없습니다.")
        return RedirectResponse("/r", 303)

    # ---- 인계
    def h_list(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        return show("handovers.html", me, items=handover.listing(store, web(me), "all", limit=50)["items"], alerts=handover.alerts(store, web(me)))

    def h_page(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        hid = req.path_params["id"]
        return show("handover.html", me, h=handover.read(store, web(me), hid), own=handover.owned(store, web(me), hid), hid=hid, mentions=handover.alerts(store, web(me)).get(hid, []), log=st.changes(store, web(me), "handover", hid))

    def h_mark(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        hid = req.path_params["id"]
        do = form.get("do", "")
        if do == "task":
            return RedirectResponse(f"/w/{tasks.from_handover(store, web(me), hid)}", 303)
        if do == "discard":
            handover.discard(store, web(me), hid)
            return RedirectResponse("/h", 303)
        if do == "link":
            tasks.link(store, web(me), hid, knowledge.ref(form["task"], "W") if form.get("task", "").strip() else None)
        else:
            knowledge.hide(store, web(me), "handover", hid, do == "hide")
        return RedirectResponse(f"/h/{hid}", 303)

    # ---- 문서 가져오기
    def bring(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        if req.method == "GET":
            return show("import.html", me, past=importer.past(store, web(me)))
        key, plan = importer.preview(store, web(me), form.get("scope", ""), form.get("name", ""), req.state.files)
        return show("preview.html", me, key=key, plan=plan, GO=importer.GO)

    def bring_go(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        picked = {int(x) for x in form["picked"].split(",") if x.isdigit()}
        return RedirectResponse(f"/import/{importer.apply(store, web(me), form.get('key', ''), picked)}", 303)

    def bring_one(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        said = ""
        if req.method == "POST":
            done, left = importer.undo(store, web(me), req.path_params["id"])
            said = f"{done}건을 되돌렸습니다." + (f" 이미 처리했거나 그 뒤에 바뀐 {left}건은 그대로 두었습니다. 필요하면 글마다 되돌려 주세요." if left else "")
        return show("imported.html", me, i=importer.one(store, web(me), req.path_params["id"]), said=said)

    # ---- 프로젝트와 구성원
    def p_list(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        if req.method == "POST":
            return RedirectResponse(f"/p/{access.add(store, web(me), form.get('name', ''))}", 303)
        q = req.query_params.get("q", "")[:300]
        return show("projects.html", me, q=q, items=access.listing(store, web(me), q))

    def p_page(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        pid, q = req.path_params["id"], req.query_params.get("q", "")[:300]
        p = access.page(store, web(me), pid)                   # 볼 수 없으면 여기서 멈춘다
        tab = next((k for k, _ in TABS if k == req.query_params.get("show")), "")
        got = timeline.find(store, web(me), q, f"P-{pid}", "" if tab == "left" else tab, "left" if tab == "left" else "", offset=_off(req))
        return show("project.html", me, at=f"/p/{pid}", back=_here(req), p=p, sum=timeline.project(store, web(me), pid), got=got, ask={"q": q, "show": tab}, works=works.listing(store, web(me), pid), auto=decisions.auto(store, web(me), pid))

    def _here(req: Request) -> str:
        return req.url.path + (f"?{req.url.query}" if req.url.query else "")

    def p_look(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        timeline.look(store, web(me), req.path_params["id"])
        return RedirectResponse(f"/p/{req.path_params['id']}", 303)

    def p_set(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        pid = req.path_params["id"]
        return show("project_set.html", me, at=f"/p/{pid}", p=access.page(store, web(me), pid), summaries=api.summaries(), auto=decisions.auto(store, web(me), pid), log=st.changes(store, web(me), "project", pid))

    def p_do(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        pid, do = req.path_params["id"], form.get("do", "")
        if do == "role":
            access.set_role(store, web(me), pid, _num(form, "member"), form.get("role", ""))
        elif do == "shut":
            access.shut(store, web(me), pid)
        elif do in ("auto_on", "auto_off"):
            decisions.set_auto(store, web(me), pid, *(do == "auto_on",) * 3)
        elif do in ("summary_on", "summary_off"):
            access.set_summary(store, web(me), pid, do == "summary_on")
        elif do == "name":
            access.rename(store, web(me), pid, form.get("name", ""))
        else:
            raise Refused("무엇을 할지 알 수 없습니다.")
        return RedirectResponse(f"/p/{pid}/set", 303)

    # ---- 공통 작업과 기록
    def c_page(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        cid = req.path_params["id"]
        return show("work.html", me, w=works.page(store, web(me), cid), log=st.changes(store, web(me), "work", cid))

    def c_do(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        cid, do = req.path_params["id"], form.get("do", "")
        if do == "say":
            works.write(store, web(me), cid, form.get("kind", ""), form.get("text", ""), form.get("why", ""))
        else:
            works.set_state(store, web(me), cid, do)
        return RedirectResponse(f"/c/{cid}", 303)

    def n_do(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        rid, do = req.path_params["id"], form.get("do", "")
        cid, pid = works.erase(store, web(me), rid) if do == "discard" else works.judge(store, web(me), rid, do)
        return RedirectResponse(f"/c/{cid}" if cid else f"/p/{pid}" if do == "discard" else f"/n/{rid}", 303)

    def n_page(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        rid = req.path_params["id"]
        return show("note.html", me, n=works.note_page(store, web(me), rid), log=st.changes(store, web(me), "note", rid))

    # ---- 업무 이력과 세션 요약
    def t_list(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        ask = {k: req.query_params.get(k, "")[:300] for k in ("q", "project", "kind", "only", "mine")}
        got = timeline.find(store, web(me), ask["q"], ask["project"], ask["kind"], ask["only"], ask["mine"] == "1", offset=_off(req))
        return show("timeline.html", me, at="/t", back=_here(req), ask=ask, got=got, projects=access.names(store, web(me)))

    def s_page(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        rid = req.path_params["id"]
        return show("session.html", me, r=decisions.session(store, web(me), rid), log=st.changes(store, web(me), "record", rid))

    def s_do(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        rid, do = req.path_params["id"], form.get("do", "")
        if do in ("share", "unshare"):
            decisions.share(store, web(me), "record", [rid], do == "share", whole=True)
        elif do == "discard":
            decisions.discard(store, web(me), "record", rid)
            return RedirectResponse("/t", 303)
        else:
            decisions.judge_record(store, web(me), rid, do)
        return RedirectResponse(f"/s/{rid}", 303)

    # ---- 변경 기록 · 도구 연결
    def changes(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        b = req.query_params.get("before", "0")
        return show("changes.html", me, log=st.changes(store, web(me), before=int(b) if b.isdigit() and len(b) < 12 else 0))

    def undo(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        st.undo(store, web(me), req.path_params["seq"])
        return RedirectResponse("/changes", 303)

    def mine(req: Request, me: members.Session, form: dict[str, str]) -> Response:
        new, label = "", ""
        if req.method == "POST":
            if form.get("revoke", "").isdigit():
                members.revoke(store, me.member, int(form["revoke"]))
                return RedirectResponse("/me", 303)
            label = form.get("label", "")
            new = members.issue(store, me.member, label, int(form["days"]) if form.get("days", "").isdigit() else 90, form.get("scope", "write"),
                                [int(x) for x in form["picked"].split(",") if x.isdigit()] if form.get("limit") == "1" else None)
        return show("me.html", me, at="/me", new=new, projects=access.listing(store, web(me)), tokens=members.tokens(store, me.member))

    def health(req: Request) -> Response:
        with store.read() as db:
            db.execute("SELECT 1 FROM members LIMIT 1").fetchone()
        return PlainTextResponse("ok")

    return [
        Route("/healthz", health), Route("/login", login, methods=["GET", "POST"]), Route("/join/{secret}", join, methods=["GET", "POST"]),
        Route("/logout", person(logout), methods=["POST"]), Route("/", person(home)), Route("/more", person(more)), Route("/today", person(today)), Route("/open", person(open_), methods=["POST"]), Route("/review", person(review)), Route("/memo", person(memo), methods=["POST"]), Route("/memo/{id:int}", person(memo), methods=["POST"]),
        Route("/w", person(w_list), methods=["GET", "POST"]), Route("/w/month", person(w_month)), Route("/w/{id:int}", person(w_page)), Route("/w/{id:int}/do", person(w_do), methods=["POST"]), Route("/k", person(k_list)), Route("/k/{id:int}", person(k_page)),
        Route("/k/{id:int}/decide", person(k_decide), methods=["POST"]), Route("/h", person(h_list)), Route("/h/{id:int}", person(h_page)),
        Route("/h/{id:int}/mark", person(h_mark), methods=["POST"]),
        Route("/import", person(bring), methods=["GET", "POST"]), Route("/import/go", person(bring_go), methods=["POST"]), Route("/import/{id:int}", person(bring_one), methods=["GET", "POST"]),
        Route("/d", person(d_list)), Route("/d/{id:int}", person(d_page)), Route("/d/{id:int}/do", person(d_do), methods=["POST"]), Route("/pairs", person(pairs), methods=["GET", "POST"]),
        Route("/r", person(r_list)), Route("/r/do", person(r_do), methods=["POST"]),
        Route("/p", person(p_list), methods=["GET", "POST"]), Route("/p/{id:int}", person(p_page)), Route("/p/{id:int}/set", person(p_set)), Route("/p/{id:int}/look", person(p_look), methods=["POST"]), Route("/p/{id:int}/do", person(p_do), methods=["POST"]),
        Route("/c/{id:int}", person(c_page)), Route("/c/{id:int}/do", person(c_do), methods=["POST"]), Route("/n/{id:int}", person(n_page)), Route("/n/{id:int}/do", person(n_do), methods=["POST"]),
        Route("/t", person(t_list)), Route("/s/{id:int}", person(s_page)), Route("/s/{id:int}/do", person(s_do), methods=["POST"]),
        Route("/usage", person(ai)), Route("/changes", person(changes)), Route("/changes/{seq:int}/undo", person(undo), methods=["POST"]), Route("/me", person(mine), methods=["GET", "POST"]),
    ]

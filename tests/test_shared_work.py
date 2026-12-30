"""여러 컴퓨터와 여러 AI 가 공통 작업을 이어받는다. 진짜 팀 서버(대화 요약은 처음 상태 그대로 꺼짐), 컴퓨터마다 다른 홈과 다른 복제본, 사이에 끊을 수 있는 통로. 글은 모두 FAKE.

    TEAM_SERVER=1 python -m pytest -q tests/test_shared_work.py                       (uv 가 있어야 한다)
    TEAM_SERVER=1 SHARE_INFO_REAL=1 COPILOT_BIN=… PI_BIN=… 를 더하면 진짜 Claude Code · Copilot CLI · pi 로도 (모델은 가짜)
"""
import json
import os
import re
import threading
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from conftest import make_repo
from test_real_tools import CLAUDE, COPILOT, call, env, go, llm, requests, text  # noqa: F401
from test_two_people import Person, Server, invite, pytestmark  # noqa: F401

real = pytest.mark.skipif(not (os.environ.get("SHARE_INFO_REAL") and CLAUDE and COPILOT), reason="SHARE_INFO_REAL=1 과 claude·copilot 이 필요")
OPEN = urllib.request.build_opener(urllib.request.ProxyHandler({}))


@pytest.fixture(autouse=True)
def opened(pcs):
    """이 파일의 시험은 함께 보는 모양을 본다. 두 사람 모두 웹에서 '앞으로 저절로 공개' 를 켜 둔다. 처음에 본인만 보는 것은 test_auto_server.py 와 team-server/tests/test_open.py."""
    for who in (pcs[0], pcs[2]):
        who.post(f"/p/{pcs[0].pid}/do", do="auto_on")


class Line:
    """컴퓨터와 서버 사이의 통로. down: 가기 전에 끊김. lose: 서버는 받았는데 답이 끊김. word 가 든 요청에만."""

    def __init__(self, url):
        self.mode, self.word, self.cut, self.bodies = "ok", "", 0, []
        me = self

        class H(BaseHTTPRequestHandler):
            def do(self):
                body = self.rfile.read(int(self.headers.get("content-length") or 0))
                me.bodies.append(body)
                hit = me.mode != "ok" and me.word.encode() in body + self.path.encode()
                if hit:
                    me.cut += 1
                if hit and me.mode == "down":
                    return self.drop()
                head = {k: v for k, v in self.headers.items() if k.lower() not in ("host", "connection", "content-length", "accept-encoding")}
                try:
                    r = OPEN.open(urllib.request.Request(url + self.path, body or None, head, method=self.command), timeout=60)
                except urllib.error.HTTPError as ex:
                    r = ex
                got = r.read()
                if hit:
                    return self.drop()
                self.send_response(r.status)
                for k, v in r.headers.items():
                    if k.lower() not in ("connection", "transfer-encoding", "content-length", "date", "server"):
                        self.send_header(k, v)
                self.send_header("content-length", str(len(got)))
                self.end_headers()
                self.wfile.write(got)
            do_GET = do_POST = do_DELETE = do

            def drop(self):
                self.close_connection = True
                self.connection.close()

            def log_message(self, *a):
                pass

            def handle_one_request(self):
                try:
                    super().handle_one_request()
                except (ValueError, OSError):                   # 끊은 뒤에 답을 비우려다 나는 것
                    self.close_connection = True
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()


@pytest.fixture(scope="module")
def server():
    s = Server("off")
    s.line = Line(s.url)
    yield s
    got = s.has("x")
    assert not got["outside"] and not got["azure"]               # 요약이 꺼진 서버는 AI 를 한 번도 부르지 않았다
    s.p.stdin.close()
    s.p.wait(30)


class Pc(Person):
    def __init__(self, server, link, name, tmp, origin, project):
        tmp.mkdir(exist_ok=True)
        super().__init__(server, link, name, tmp, origin, project)
        self.code(f"from share_info import team; from share_info.store import Project; team.connect({server.line.url!r}, {self.token!r}); team.turn_on(Project.open())")

    def mcp(self, tool, bad=False, **args):
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}}).encode()
        r = json.load(OPEN.open(urllib.request.Request(self.s.url + "/mcp", body, {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json", "Accept": "application/json, text/event-stream"}), timeout=60))["result"]
        d = json.loads(r["content"][0]["text"])
        assert bool(r.get("isError")) is bad, d
        return d["error"] if bad else d["data"]

    def waiting(self, held=0):
        return self.project().one("SELECT count(*) FROM outbox WHERE held=?", held)[0]


@pytest.fixture
def pcs(server, tmp_path, request):
    """A 의 컴퓨터 둘과 B 의 컴퓨터 하나."""
    server.line.mode = "ok"
    project = re.sub(r"\W+", "-", request.node.name).strip("-")[-30:]                # 뒤쪽에 다른 점이 있다
    origin = make_repo(tmp_path / "origin")
    first, server.links = server.links, ["", ""]
    a = Pc(server, first[0], "FAKE-A", tmp_path / "a", origin, project)
    a.pid = invite(a, "FAKE-B")
    a.name_of = project
    all_ = a, Pc(server, "", "FAKE-A", tmp_path / "a2", origin, project), Pc(server, first[1], "FAKE-B", tmp_path / "b", origin, project)
    yield all_
    for who in all_:                                             # 한 사람이 쓸 수 있는 토큰은 열 개까지다. 다 쓴 컴퓨터의 것은 끊는다
        for n in re.findall(r'name="revoke" value="(\d+)"', who.web("/me")):
            who.post("/me", revoke=n)


def test_local_works_are_continued_on_other_computers(server, pcs):
    a, a2, b = pcs
    a.hook("SessionStart", source="startup")
    a.hook("UserPromptSubmit", prompt="FAKE요청원문 합계를 고쳐 줘")
    a.hook("PostToolUse", tool_name="Bash", tool_input={"command": "share-info start x"}, tool_response={"stdout": a.cli("start", "FAKE 합계 고치기", "--goal", "FAKE 1원도 안 틀리게")})
    a.edit("app.py")
    a.cli("note", "T-1", "--failed", "FAKE 반올림", "--decision", "FAKE 정수로 센다", "--next", "FAKE 큰 파일 보기", "--file", "app.py")
    a.hook("Stop", last_assistant_message="FAKE답변원문", stop_hook_active=True)
    a.hook("SessionEnd", reason="other")
    a.wait(lambda: a.waiting() == 0 and a.mcp("record_find", project=f"P-{a.pid}")["total"] == 4)            # 적은 셋과, 세션이 끝나며 저절로 간 요약 하나
    for who in (a2, b):
        who.cli("sync")
        got = who.hook("SessionStart", source="startup")
        assert "FAKE 합계 고치기" in got and "[확인 전]" in got and "FAKE 큰 파일 보기" in got and "FAKE-A" in got
        w = who.mcp("project_open", project=f"P-{a.pid}")
        assert w["works"][0]["goal"] == "FAKE 1원도 안 틀리게" and w["notes"]["did_not_work"][0]["text"] == "FAKE 반올림" and w["notes"]["did_not_work"][0]["files"] == ["app.py"] and w["confirmed"]["decisions"] == [] == w["checked"]["results"]
    for word in ("FAKE요청원문", "FAKE답변원문"):
        assert server.has(word) == {"stored": False, "azure": False, "outside": False} and not any(word.encode() in x for x in server.line.bodies)


def test_work_from_before_stays_here(server, pcs):
    a, *_ = pcs
    a.code("from share_info import team; from share_info.store import Project; team.turn_off(Project.open())")
    a.cli("start", "FAKE옛작업")
    a.cli("note", "T-1", "--next", "FAKE옛기록")
    a.code("from share_info import team; from share_info.store import Project; team.turn_on(Project.open())")
    a.cli("note", "T-1", "--next", "FAKE옛작업에 새로")
    a.cli("sync")
    assert a.mcp("record_find", project=f"P-{a.pid}")["total"] == 0 and not server.has("FAKE옛")["stored"]


def test_removed_while_offline_with_items_waiting(server, pcs):
    a, _, b = pcs
    b.cli("start", "FAKE B 의 일")
    b.cli("note", "T-1", "--next", "FAKE 전에 보낸 것")
    b.wait(lambda: b.waiting() == 0)
    server.line.mode, server.line.word = "down", ""
    b.cli("note", "T-1", "--next", "FAKE빠진뒤의글")
    b.wait(lambda: b.waiting() == 1)
    invite(a, "FAKE-B", "none")
    server.line.mode = "ok"
    said = b.cli("sync")
    assert "멈춰 두었습니다" in said and "구성원" in said and b.waiting(1) == 1 and "FAKE-A" not in said
    assert not server.has("FAKE빠진뒤의글")["stored"] and "없습니다" in b.mcp("project_open", bad=True, project=f"P-{a.pid}")
    assert "FAKE 전에 보낸 것" not in b.hook("SessionStart", "after", source="startup") + b.web("/changes")       # 받아 둔 것도 지운다
    assert "FAKE빠진뒤의글" in b.cli("status", "T-1")                       # 이 컴퓨터의 기록은 그대로다
    invite(a, "FAKE-B", "write")
    b.cli("sync")
    assert a.mcp("record_find", project=f"P-{a.pid}", query="빠진뒤의글")["total"] == 1


def test_many_computers_send_at_once(server, pcs):
    a, a2, b = pcs
    server.line.mode, server.line.word = "down", ""
    for n, who in enumerate(pcs):
        who.cli("start", f"FAKE 일 {n}")
        who.cli("note", "T-1", *[x for i in range(6) for x in ("--decision", f"FAKE 결정 {n}-{i}")])
        assert who.waiting() == 6
    server.line.mode = "lose"                                   # 서버는 받았는데 답은 끊긴다
    with ThreadPoolExecutor(6) as ex:
        list(ex.map(lambda w: w.cli("sync"), pcs * 2))
    server.line.mode = "ok"
    for _ in range(2):                                          # 둘이 함께 보내면 하나는 '다른 share-info 가 보내는 중' 이라며 그냥 끝난다
        with ThreadPoolExecutor(6) as ex:
            list(ex.map(lambda w: w.cli("sync"), pcs * 2))
    for who in pcs:
        who.wait(lambda who=who: (who.cli("sync"), who.waiting())[1] == 0)
    got = b.mcp("record_find", project=f"P-{a.pid}", kind="decision", limit=50)
    assert got["total"] == 18 and sorted(x["text"] for x in got["items"]) == sorted(f"FAKE 결정 {n}-{i}" for n in range(3) for i in range(6)) and server.line.cut >= 3
    assert len(b.mcp("project_open", project=f"P-{a.pid}")["works"]) == 3


def test_what_the_computer_checked_is_apart_from_what_the_ai_says(server, pcs):
    a, _, b = pcs
    a.code("from share_info import checks; from share_info.store import Project; checks.propose(Project.open(), 'tests', 'python -c \"print(1)\"', 'person')")
    a.cli("start", "FAKE 확인할 일", "--check", "tests")
    a.cli("note", "T-1", "--progress", "FAKE 시험 다 통과했다고 함")
    w = lambda: b.mcp("project_open", project=f"P-{a.pid}")  # noqa: E731
    a.wait(lambda: a.waiting() == 0)
    assert w()["checked"]["results"] == [] and w()["notes"]["did"][0]["who_said"] == "AI가 적음"
    a.cli("verify", "T-1", "--quiet", "-m", "FAKE 끝")
    a.wait(lambda: a.waiting() == 0 and w()["checked"]["results"])
    r = w()["checked"]["results"][0]
    assert r["checks"] and "tests" in r["checks"][0] and "share-info 가 직접 돌림" in r["checks"][0] and "print(1)" not in json.dumps(w())


# ---- 진짜 도구
def hooked(who, tmp, server, port):
    """이 컴퓨터의 세 도구에 공통 서버를 넣는다. 안내 문서에 적은 그대로."""
    e = {**env(tmp, who, port), "SHARE_INFO_HOME": str(who.home)}
    auth, url = f"Authorization: Bearer {who.token}", server.line.url + "/mcp"
    go([CLAUDE, "mcp", "add", "--transport", "http", "--scope", "user", "team-knowledge", url, "--header", auth], who, e)
    go([COPILOT, "mcp", "add", "--transport", "http", "--header", auth, "team-knowledge", url], who, e)
    return e


def say(which, who, e, prompt):
    go([CLAUDE, "-p", prompt, "--permission-mode", "acceptEdits", "--allowedTools", "Bash mcp__team-knowledge"] if which == "claude" else [COPILOT, "-p", prompt, "--allow-all-tools"], who, e)


TOOL = {"claude": "mcp__team-knowledge__", "copilot": "team-knowledge-", "pi": "mcp__team_knowledge__"}


@real
def test_claude_then_copilot_then_pi(server, pcs, tmp_path, llm):  # noqa: F811
    from test_pi import PI, Pi
    a, a2, b = pcs
    port, log = llm
    P = f"P-{a.pid}"
    say("claude", a, hooked(a, tmp_path / "a", server, port), "FAKE요청원문. FAKE 표준만 쓴다. " + call(TOOL["claude"] + "project_open", project=P) + call(TOOL["claude"] + "work_open", project=P, title="FAKE 함께 할 일", goal="FAKE 목표")
        + call(TOOL["claude"] + "record_save", project=P, items=[{"kind": "decision", "text": "FAKE 표준만 쓴다", "by": "user"}, {"kind": "next", "text": "FAKE 둘째가 할 일", "basis": "FAKE 코드를 봄"}], release=True))
    a.cli("sync")
    n = len(requests(log))
    say("copilot", b, hooked(b, tmp_path / "b", server, port), "FAKE 이어서 " + call(TOOL["copilot"] + "project_list") + call(TOOL["copilot"] + "project_open", project=P)
        + call(TOOL["copilot"] + "record_save", project=P, items=[{"kind": "tried", "text": "FAKE 첫 방법은 안 됨"}, {"kind": "next", "text": "FAKE 셋째가 할 일"}]))
    got = requests(log)[n:]
    assert "FAKE 둘째가 할 일" in text(got[2]) and "claude-code" in text(got[2]) and "FAKE-A" in text(got[2]) and "확인 전" in text(got[2])
    seen = {x["text"]: x for x in a.mcp("record_find", project=P)["items"]}
    assert seen["FAKE 표준만 쓴다"]["who_said"] == "사람이 말함" and "claude-code" in seen["FAKE 표준만 쓴다"]["ai"] and "copilot" in seen["FAKE 첫 방법은 안 됨"]["ai"].lower() and seen["FAKE 첫 방법은 안 됨"]["why"] == "확인 필요"
    if not PI:
        pytest.skip("Claude Code 와 Copilot 까지 봤고, pi 가 없음")
    pi = Pi(tmp_path / "a2", port, a2.root)
    (pi.agent / "mcp.json").write_text(json.dumps({"mcpServers": {"team-knowledge": {"url": server.line.url + "/mcp", "headers": {"Authorization": f"Bearer {a2.token}", "X-AI-Client": "pi"},
                                                       "exposure": "deferred", "toolExposure": {"project_*": "direct", "work_open": "direct", "record_*": "direct"}}}}), encoding="utf-8")
    pi.env = {**pi.env, "SHARE_INFO_HOME": str(a2.home)}
    n = len(requests(log))
    pi("-p", "FAKE 셋째 " + call(TOOL["pi"] + "project_open", project=P) + call(TOOL["pi"] + "record_save", project=P, items=[{"kind": "progress", "text": "FAKE pi 가 마침"}]))
    assert "FAKE 셋째가 할 일" in text(requests(log)[n:][-1]) and a.mcp("record_find", project=P, query="마침")["items"][0]["ai"].startswith("pi ·")


@real
@pytest.mark.parametrize("mode", ["down", "lose"])
@pytest.mark.parametrize("which", ["claude", "copilot"])
def test_a_save_cut_in_the_middle_arrives_once(server, pcs, tmp_path, llm, which, mode):  # noqa: F811
    """진짜 도구가 저장하는 순간 끊긴다. 가기 전에 끊겨도, 저장되고 답만 끊겨도 하나만 남는다."""
    a, _, b = pcs
    me = a if which == "claude" else b
    port, log = llm
    e = hooked(me, tmp_path / ("a" if me is a else "b"), server, port)
    server.line.mode, server.line.word, server.line.cut = mode, "FAKE 끊길 때 적은 것", 0
    say(which, me, e, "FAKE 해 줘 " + call(TOOL[which] + "record_save", project=f"P-{a.pid}", items=[{"kind": "next", "text": "FAKE 끊길 때 적은 것"}]))
    assert server.line.cut and me.wait(lambda: me.waiting() == 1) and "이 컴퓨터에 두었습니다" in text(requests(log)[-1])
    assert a.mcp("record_find", project=f"P-{a.pid}")["total"] == (mode == "lose")
    server.line.mode = "ok"
    said = me.cli("sync")
    got = a.mcp("record_find", project=f"P-{a.pid}")
    assert got["total"] == 1 and me.waiting() == 0 and got["items"][0]["by"] == me.name, said

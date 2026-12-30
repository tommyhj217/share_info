"""PC 의 이력이 위키 서버에 저절로 모이고 다음 세션으로 돌아오는가. 진짜 서버, 가짜 Azure, 끊을 수 있는 통로. 글은 모두 FAKE.

    SHARE_INFO_SERVER=1 python -m pytest -q tests/test_server.py                       (uv 가 있어야 한다)
    SHARE_INFO_SERVER=1 SHARE_INFO_REAL=1 COPILOT_BIN=… PI_BIN=… 를 더하면 진짜 Claude Code · Copilot CLI · pi 로도 (모델은 가짜)
"""
import http.client
import http.cookiejar
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from conftest import Client, claude, ctx, git, make_repo
from test_real_tools import call, llm, requests, save, text  # noqa: F401

from share_info import install, link, recall
from share_info.store import Project, ago

SERVER = Path(__file__).parents[2] / "server"
pytestmark = pytest.mark.skipif(not (os.environ.get("SHARE_INFO_SERVER") and shutil.which("uv")), reason="SHARE_INFO_SERVER=1 과 uv 가 필요")
SECRET = "sk-FAKEfakeFAKEfake1234567890"
PW = "FAKE-password-123456"
UV = ["uv", "run", "--project", str(SERVER), "--frozen", "--no-dev", "python"]


def free():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Line:
    """PC 와 서버 사이. 지나간 글을 적어 두고, 끊거나(down) 서버가 받은 뒤의 답만 버린다(lose)."""

    def __init__(self, to):
        me = self
        self.bodies, self.mode, self.cut = [], "ok", 0

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = self.rfile.read(int(self.headers["content-length"]))
                if me.mode == "down":
                    me.cut += 1
                    return self.connection.close()
                me.bodies.append(body)
                c = http.client.HTTPConnection("127.0.0.1", to, timeout=30)
                c.request("POST", self.path, body, {k: v for k, v in self.headers.items() if k.lower() != "host"})
                r = c.getresponse()
                got = r.read()
                if me.mode == "lose" and self.path.endswith("/session"):
                    me.cut += 1
                    return self.connection.close()
                self.send_response(r.status)
                self.send_header("content-length", str(len(got)))
                self.end_headers()
                self.wfile.write(got)
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.http.server_port}"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()


class Wiki:
    def __init__(self, folder):
        self.port, ai, self.data = free(), free(), folder / "data"
        self.url = f"http://127.0.0.1:{self.port}"
        self.env = {**{k: v for k, v in os.environ.items() if not k.startswith(("AZURE", "PYTHONPATH"))}, "TK_DATA": str(self.data), "TK_PORT": str(self.port), "TK_BASE_URL": self.url, "PYTHONPATH": str(SERVER),
                    "AZURE_OPENAI_ENDPOINT": f"http://127.0.0.1:{ai}", "AZURE_OPENAI_HOST": "127.0.0.1", "AZURE_OPENAI_API_KEY": "FAKE-azure-key", "AZURE_OPENAI_DEPLOYMENT": "fake-deploy", "TK_WIKI_QUIET": "1", "TK_WIKI_REST": "1"}
        self.log = (folder / "log").open("ab")
        self.ps = [subprocess.Popen([sys.executable, str(SERVER / "tests/fake_azure.py"), str(ai)], stdout=self.log, stderr=self.log), subprocess.Popen([*UV, "-m", "history_server", "serve"], env=self.env, stdout=self.log, stderr=self.log)]
        for _ in range(300):
            try:
                urllib.request.urlopen(self.url + "/healthz").close()
                break
            except OSError:
                time.sleep(0.1)
        self.line = Line(self.port)

    def stored(self):
        return b"".join(p.read_bytes() for p in self.data.rglob("*") if p.is_file())

    def stop(self):
        for p in self.ps:
            p.terminate()
            p.wait(15)


class Person:
    def __init__(self, wiki, name):
        self.wiki = wiki
        out = subprocess.run([*UV, "-m", "history_server", "add", name], env=wiki.env, capture_output=True, text=True, check=True).stdout
        self.web = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()), urllib.request.ProxyHandler({}))
        self.post(re.search(r"/join/\S+", out)[0], csrf=False, password=PW, again=PW)
        self.post("/login", csrf=False, name=name, password=PW)
        self.token = re.search(r"tkmcp_[\w\-]+", self.post("/me", label="fake-pc", days=90))[0]

    def page(self, path, status=200):
        with self.web.open(self.wiki.url + path) as r:
            return r.read().decode()

    def post(self, path, csrf=True, **d):
        if csrf:
            d["csrf"] = re.search(r'name="csrf" value="([^"]+)"', self.page("/me"))[1]
        with self.web.open(urllib.request.Request(self.wiki.url + path, urllib.parse.urlencode(d).encode(), {"Origin": self.wiki.url})) as r:
            return r.read().decode()

    def seen(self, path):
        return re.sub(r"\s+", " ", re.sub(r"<style.*?</style>|<[^>]+>", " ", self.page(path), flags=re.S))


class PC:
    """컴퓨터 하나: 제 홈과 제 복제본."""

    def __init__(self, folder, person, name="r"):
        self.home, self.person = folder / "home", person
        with self:
            root = make_repo(folder / "FAKE-proj")
            git(root, "remote", "add", "origin", f"https://git.example.invalid/fake/{name}.git")
            link.connect(person.wiki.line.url, person.token)
            self.prj = Project.register(root)
            link.turn_on(self.prj, "FAKE 프로젝트")
        self.pid = self.prj.info["send"]["id"]

    def __enter__(self):
        self.old = os.environ.get("SHARE_INFO_HOME")
        os.environ["SHARE_INFO_HOME"] = str(self.home)
        return self

    def __exit__(self, *a):
        os.environ["SHARE_INFO_HOME"] = self.old

    def start(self, sid="new"):
        with self:
            link.sync(True)
            return ctx(claude(self.prj, "SessionStart", sid))

    def session(self, sid, answer, prompt="FAKE요청원문", end=True):
        with self:
            got = ctx(claude(self.prj, "SessionStart", sid))
            claude(self.prj, "UserPromptSubmit", sid, prompt=prompt)
            claude(self.prj, "PostToolUse", sid, tool_name="Edit", tool_input={"file_path": str(self.prj.root / "app.py")}, tool_response={})
            claude(self.prj, "PostToolUse", sid, tool_name="Bash", tool_input={"command": "pytest -q FAKE명령원문"}, tool_response={"stdout": "FAKE출력원문"})
            claude(self.prj, "Stop", sid, last_assistant_message=answer, stop_hook_active=True)
            if end:
                claude(self.prj, "SessionEnd", sid, reason="other")
            return got

    def left(self):
        with self:
            return [s for s in link.waiting(self.prj, True) if not s["sent"] or s["problem"]]


def until(ok, what="", seconds=20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if got := ok():
            return got
        time.sleep(0.2)
    raise AssertionError((what() if callable(what) else what) or "기다려도 되지 않음")


@pytest.fixture
def wiki(tmp_path_factory):
    w = Wiki(tmp_path_factory.mktemp("wiki"))
    yield w
    w.stop()


def pc(wiki, tmp_path, who, n):
    return PC(tmp_path / n, who)


def test_it_piles_up_becomes_a_wiki_and_comes_back(wiki, tmp_path):
    """아무것도 시키지 않아도 세션이 끝나면 서버로 가고, 위키가 되고, 내 다른 컴퓨터의 다음 세션이 받는다."""
    me, you = Person(wiki, "FAKE-가"), Person(wiki, "FAKE-나")
    a, a2 = pc(wiki, tmp_path, me, "a"), pc(wiki, tmp_path, me, "a2")
    a.session("s1", f"FAKE답변원문\n한 일: FAKE 재시도 간격을 늘림 {SECRET}\n정한 것: FAKE 재시도 = 세 번\n이유: FAKE 중복이 나서\n안 된 것: FAKE app.py 의 무한 재시도 (이유: FAKE 멈춤)\n남은 일: FAKE 환불 화면", prompt="FAKE요청원문 재시도 = 세 번")
    until(lambda: not a.left(), "저절로 보내지 않음")
    got = until(lambda: (t := me.seen(f"/p/{a.pid}")) and "AI 가 요점으로 썼습니다" in t and t, lambda: "위키가 써지지 않음: " + me.seen(f"/p/{a.pid}") + (wiki.data.parent / "log").read_text())
    assert all(w in got for w in ("FAKE 재시도 = 세 번", "FAKE 중복이 나서", "FAKE 환불 화면", "무한 재시도", "FAKE 개요"))
    sent, kept = b"".join(wiki.line.bodies), wiki.stored()
    for w in ("FAKE요청원문", "FAKE답변원문", "FAKE명령원문", "FAKE출력원문", SECRET, str(a.prj.root), "git.example.invalid"):
        assert w.encode() not in sent and w.encode() not in kept, w
    now = a2.start()
    assert "FAKE 개요" in now and "확인 전] FAKE 재시도 = 세 번" in now and "FAKE 환불 화면" in now
    with a2:
        assert "FAKE 재시도 = 세 번" in Client(a2.prj).call("record_find", query="재시도") and "FAKE요청원문" not in recall.why(a2.prj, "재시도 세")      # 원문은 그 컴퓨터에만
    with pytest.raises(urllib.error.HTTPError):
        you.page(f"/p/{a.pid}")


def test_what_colleagues_get(wiki, tmp_path):
    me, you, far = (Person(wiki, n) for n in ("FAKE-가", "FAKE-나", "FAKE-다"))
    a = pc(wiki, tmp_path, me, "a")
    a.session("s1", "정한 것: FAKE 보일 것\n사실: FAKE 숨긴 것\n사실: FAKE 모두에게 쓸모 있는 것")
    until(lambda: not a.left())
    me.post(f"/p/{a.pid}/set", do="add", person=2)
    ids = {t: re.search(rf'href="/i/(\d+)"[^>]*>[^<]*{t}', me.page(f"/p/{a.pid}?show=all"))[1] for t in ("FAKE 보일 것", "FAKE 모두에게")}
    me.post(f"/i/{ids['FAKE 보일 것']}/do", do="open")
    me.post(f"/i/{ids['FAKE 모두에게']}/do", do="team")
    b = pc(wiki, tmp_path, you, "b")
    got = b.start()
    assert "FAKE 보일 것" in got and "FAKE-가" in got and "FAKE 숨긴" not in got
    c = PC(tmp_path / "c", far, "other")                              # 다른 프로젝트의 사람
    got = c.start()
    assert "다른 프로젝트에서 팀 전체에 공개한 것" in got and "FAKE 모두에게" in got and "FAKE 보일" not in got
    me.post(f"/i/{ids['FAKE 보일 것']}/do", do="close")
    me.post(f"/i/{ids['FAKE 모두에게']}/do", do="close")
    assert "FAKE 보일" not in b.start("n2") and "FAKE 모두에게" not in c.start("n3")
    me.post(f"/p/{a.pid}/set", do="remove", person=2)
    with b:
        assert "볼 수 없어" in link.sync(True) and link.brief(b.prj) == {}


@pytest.mark.parametrize("mode", ["down", "lose"])
def test_cut_lines_neither_lose_nor_double(wiki, tmp_path, mode):
    me = Person(wiki, "FAKE-가")
    a = pc(wiki, tmp_path, me, "a")
    wiki.line.mode = mode
    a.session("s1", "한 일: FAKE 하나")
    until(lambda: wiki.line.cut and a.left() and a.left()[0]["problem"])
    with a:
        assert "FAKE 하나" in ctx(claude(a.prj, "SessionStart", "x"))      # 아직 못 보낸 것도 다음 세션은 안다
        assert "못" in "".join(t for _, t in link.status(a.prj))
    a.session("s2", "한 일: FAKE 둘")
    wiki.line.mode = "ok"
    with a:
        link.sync(True)
        link.sync(True)
    got = me.seen(f"/p/{a.pid}?show=log")
    assert not a.left() and len(re.findall(r'href="/s/\d+"', me.page(f"/p/{a.pid}?show=log"))) == 2 and "FAKE 하나" in got and "FAKE 둘" in got


def test_session_that_goes_on_is_updated_in_place(wiki, tmp_path):
    me = Person(wiki, "FAKE-가")
    a = pc(wiki, tmp_path, me, "a")
    a.session("s1", "한 일: FAKE 처음\n남은 일: FAKE 옛 남은 일", end=False)
    until(lambda: not a.left())
    a.session("s1", "한 일: FAKE 나중\n남은 일: FAKE 새 남은 일")
    until(lambda: "FAKE 나중" in me.seen(f"/p/{a.pid}?show=log"))
    got = a.start("s2")
    assert "FAKE 새 남은 일" in got and "FAKE 옛 남은 일" not in got
    sid = re.search(r'href="/s/(\d+)"', me.page(f"/p/{a.pid}?show=log"))[1]
    me.post(f"/s/{sid}/do", do="delete")
    a.session("s1", "한 일: FAKE 지운 뒤에 더한 것")
    with a:
        link.sync(True)
    assert "FAKE 지운 뒤" not in me.seen(f"/p/{a.pid}?show=log") and b"FAKE \xec\xb2\x98\xec\x9d\x8c" not in wiki.stored()      # 지우면 다시 살아나지 않는다


def test_what_does_not_go(wiki, tmp_path):
    """켜기 전에 연 세션, 기록을 멈춘 세션, 끈 프로젝트. 토큰이 끊기면 받아 둔 것도 지운다."""
    me = Person(wiki, "FAKE-가")
    a = pc(wiki, tmp_path, me, "a")
    with a:
        a.prj.add("sessions", id="claude-code:old", tool="claude-code", started=ago(days=1), last=ago(days=1))
        a.prj.log("item", {"kind": "fact", "text": "FAKE 켜기 전"}, session="claude-code:old")
        claude(a.prj, "UserPromptSubmit", "p", prompt="지식: FAKE 멈춘 것")
        claude(a.prj, "UserPromptSubmit", "p", prompt="기록 중지")
        Client(a.prj, "claude-code").call("record_save", items=[{"kind": "fact", "text": "FAKE 보낸 것"}])
        a.prj.db.execute("UPDATE sessions SET ended=1 WHERE id LIKE 'mcp:%'")
        assert "FAKE 보낸 것" in link.preview(a.prj) and "FAKE 멈춘" not in link.preview(a.prj)
        link.sync(True)
        assert [x["text"] for x in link.known(a.prj)] == ["FAKE 보낸 것"]
        link.turn_off(a.prj)
        claude(a.prj, "UserPromptSubmit", "q", prompt="지식: FAKE 끈 뒤")
        link.sync(True)
        link.turn_on(a.prj)
        link.sync(True)
    everything = b"".join(wiki.line.bodies).decode()
    assert not [w for w in ("켜기 전", "멈춘 것", "끈 뒤") if w in everything]
    me.post("/me", revoke=1) if 'name="revoke"' in me.page("/me") else subprocess.run([*UV, "-m", "history_server", "off", "FAKE-가"], env=wiki.env, check=True, capture_output=True)
    with a, pytest.raises(link.Denied):
        link.sync(True)
    with a:
        assert link.brief(a.prj) == {}


@pytest.mark.skipif(not os.environ.get("SHARE_INFO_REAL"), reason="SHARE_INFO_REAL=1 이 필요")
@pytest.mark.parametrize("which", ["claude", "copilot", "pi"])
@pytest.mark.parametrize("hooks", [True, False], ids=["hooks", "no-hooks"])
def test_real_tools_fill_the_wiki(wiki, tmp_path, llm, monkeypatch, which, hooks):  # noqa: F811
    """진짜 도구를 한 번 돌리기만 하면 웹의 위키에 보인다. 훅이 막힌 곳에서도 에이전트가 도구로 적으면 간다."""
    import test_pi
    import test_real_tools as real
    if which == "pi" and not hooks:
        pytest.skip("pi 는 확장 하나가 둘 다 한다")
    me, port = Person(wiki, "FAKE-가"), llm[0]
    a = pc(wiki, tmp_path, me, "a")
    monkeypatch.setenv("SHARE_INFO_HOME", str(a.home))
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(tmp_path / "pi-agent"))
    install.init(a.prj, pi=which == "pi")
    monkeypatch.setenv("SHARE_INFO_ALONE", "4")
    if not hooks:
        (a.prj.root / ".claude/settings.local.json").unlink()
    say = "FAKE요청원문 " + (save(which, ("done", "FAKE 진짜로 한 일"), ("decision", "FAKE 단위 = mm")) if not hooks else "[[say FAKE답변원문\n한 일: FAKE 진짜로 한 일\n정한 것: FAKE 단위 = mm]]")
    test_pi.Pi(tmp_path, port, a.prj.root)("-p", say) if which == "pi" else getattr(real, which)(tmp_path, a.prj, port, say)
    got = until(lambda: (t := me.seen(f"/p/{a.pid}")) and "FAKE 단위 = mm" in t and "FAKE 진짜로 한 일" in me.seen(f"/p/{a.pid}?show=log") and t, "웹에 보이지 않음", 30)
    assert "확인 전" in got and not [w for w in ("FAKE요청원문", "FAKE답변원문") if w.encode() in b"".join(wiki.line.bodies)]
    assert {"claude": "Claude Code", "copilot": "Copilot CLI", "pi": "pi"}[which] in me.seen(f"/p/{a.pid}?show=log")

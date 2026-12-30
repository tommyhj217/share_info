"""두 사람이 따로 일하고, 한 사람이 다른 사람이 정한 것의 까닭을 찾는다. 진짜 팀 서버 + 가짜 Azure, 사람마다 다른 홈과 다른 복제본.

    TEAM_SERVER=1 python -m pytest -q tests/test_two_people.py                     (uv 가 있어야 한다)
    TEAM_SERVER=1 SHARE_INFO_REAL=1 COPILOT_BIN=… 를 더하면 진짜 Claude Code 와 Copilot CLI 로도 (모델은 가짜)
    TEAM_SERVER_CMD='["wsl", "-e", …]' 를 주면 서버를 다른 곳(예: 윈도우의 WSL)에서 띄운다
"""
import http.cookiejar
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

import pytest
from conftest import git, make_repo
from test_real_tools import CLAUDE, COPILOT, call, env, go, llm, requests, text  # noqa: F401

from share_info.store import Project, ago

ROOT = Path(__file__).parents[1]
PW = "fake-Password-1"
pytestmark = pytest.mark.skipif(not os.environ.get("TEAM_SERVER"), reason="TEAM_SERVER=1 과 uv 가 필요")


class Server:
    def __init__(self, how=""):
        """how="off" 면 대화 요약을 켜지 않은 처음 상태."""
        cmd = json.loads(os.environ.get("TEAM_SERVER_CMD") or "null")
        cmd = [*cmd[:-1], f"{cmd[-1]} {how}"] if cmd else ["uv", "run", "--frozen", "python", "tests/serve.py", *filter(None, [how])]
        clean = {k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "PYTHONPATH")}
        self.p = subprocess.Popen(cmd, cwd=ROOT / "team-server", env=clean, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")
        d = json.loads(self.p.stdout.readline())
        self.url, self.links = d["url"], d["links"]

    def has(self, word):
        self.p.stdin.write(json.dumps(word) + "\n")
        self.p.stdin.flush()
        return json.loads(self.p.stdout.readline())


@pytest.fixture(scope="module")
def server():
    s = Server()
    yield s
    assert not s.has("x")["outside"]                          # 서버는 가짜 Azure 말고 어디로도 붙지 않았다
    s.p.stdin.close()
    s.p.wait(30)


class Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


class Person:
    """사람 하나: 웹 로그인과 자기 컴퓨터(홈 폴더와 저장소 복제본)."""

    def __init__(self, server, link, name, tmp, origin, project):
        self.s, self.name = server, name
        self.o = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()), Stay)
        self.web(link.removeprefix(server.url), password=PW, again=PW) if link else None
        self.web("/login", name=name, password=PW)
        self.token = re.search(r"tkmcp_[\w\-]+", self.post("/me", label="fake", days=90))[0]
        self.home, root = tmp / f"home-{name}", tmp / name / project
        root.parent.mkdir(exist_ok=True)
        git(tmp, "clone", "-q", str(origin), str(root))
        git(root, "remote", "set-url", "origin", f"https://git.example.invalid/fake/{project}.git")
        git(root, "config", "user.name", name)
        self.root = root.resolve()
        self.env = {**{k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "COPILOT"))}, "SHARE_INFO_HOME": str(self.home), "PYTHONUTF8": "1"}
        self.code(f"from share_info import install, team; from share_info.store import Project; p = Project.register(); install.init(p); team.connect({server.url!r}, {self.token!r}); team.turn_on(p)")

    def web(self, path, **data):
        body = urllib.parse.urlencode(data, doseq=True).encode() if data else None
        try:
            with self.o.open(self.s.url + path, body, timeout=60) as r:
                return r.read().decode()
        except urllib.error.HTTPError as ex:
            assert ex.code == 303, (ex.code, ex.read().decode())
            return ""

    def post(self, path, **data):
        return self.web(path, csrf=re.search(r'name="csrf" value="([^"]+)"', self.web("/me"))[1], **data)

    def code(self, src):
        return self.run([sys.executable, "-c", src])

    def cli(self, *args):
        return self.run([sys.executable, "-m", "share_info", *args])

    def run(self, cmd, stdin=""):
        r = subprocess.run(cmd, cwd=self.root, env=self.env, input=stdin, capture_output=True, text=True, encoding="utf-8", timeout=60)
        assert r.returncode == 0, r.stdout + r.stderr
        return r.stdout

    def hook(self, event, sid="s1", **kw):
        """설정 파일에 적힌 훅 명령을 셸로 그대로 부른다."""
        cfg = json.loads((self.root / ".claude/settings.local.json").read_text(encoding="utf-8"))
        command = cfg["hooks"][event][0]["hooks"][0]["command"]
        shell = ["sh", "-c", command]
        if os.name == "nt":                                      # 도구에 따라 PowerShell 로도 Git Bash 로도 불린다
            shell = [r"C:\Program Files\Git\bin\bash.exe", "-c", command] if sid.endswith("bash") else ["powershell", "-NoProfile", "-Command", command]
        out = self.run(shell, json.dumps({"session_id": sid, "cwd": str(self.root), "hook_event_name": event, **kw}, ensure_ascii=False))
        return (json.loads(out).get("hookSpecificOutput") or {}).get("additionalContext", "") if out.strip() else ""

    def edit(self, name, sid="s1"):
        return self.hook("PostToolUse", sid, tool_name="Edit", tool_input={"file_path": str(self.root / name)}, tool_response={})

    def read(self, name, sid="s1"):
        return self.hook("PostToolUse", sid, tool_name="Read", tool_input={"file_path": str(self.root / name)}, tool_response={})

    def project(self):
        old = os.environ["SHARE_INFO_HOME"]
        os.environ["SHARE_INFO_HOME"] = str(self.home)
        try:
            p = Project.open(self.root)
            p.db.execute("SELECT 1")                            # 이 사람의 홈에서 연다
            return p
        finally:
            os.environ["SHARE_INFO_HOME"] = old

    def wait(self, ok, secs=30):
        for _ in range(secs * 5):
            if got := ok():
                return got
            time.sleep(0.2)
        raise AssertionError(f"{self.name}: {secs}초 안에 되지 않음\n" + self.cli("team", "status"))


@pytest.fixture
def pair(server, tmp_path, request):
    project = re.sub(r"\W", "-", request.node.name)[:30]
    origin = make_repo(tmp_path / "origin")
    first, server.links = server.links, ["", ""]               # 처음 한 번만 초대 링크로 들어온다
    a = Person(server, first[0], "FAKE-A", tmp_path, origin, project)
    invite(a, "FAKE-B")                                        # 새 프로젝트는 만든 사람만 본다. 사람이 웹에서 더해야 다음 사람이 잇는다
    yield [a, Person(server, first[1], "FAKE-B", tmp_path, origin, project)]


def invite(boss, name, role="write"):
    """가장 나중에 만든 프로젝트에 이 사람을 더한다."""
    pid = max(map(int, re.findall(r'href="/p/(\d+)"', boss.web("/p"))))
    member = re.search(rf'<b>{name}</b>.*?name="member" value="(\d+)"', boss.web(f"/p/{pid}/set"), re.S)[1]
    boss.post(f"/p/{pid}/do", do="role", member=member, role=role)
    return pid


def pick(page):
    return re.search(r'name="pick" value="(d\d+)"', page)


def test_one_finds_why_the_other_decided(server, pair):
    a, b = pair
    a.hook("SessionStart", source="startup")
    a.hook("UserPromptSubmit", prompt="저장은 SQLite 로 하자. 이유는 설치할 것이 없어서. FAKE원문표시")
    a.edit("app.py")
    a.hook("Stop", last_assistant_message="FAKE답표시 고쳤습니다", stop_hook_active=True)
    a.hook("SessionEnd", reason="other")                        # 여기서부터는 저절로 모인다
    d = a.wait(lambda: pick(a.web("/r")))[1]
    assert "SQLite" in a.web("/r") and "SQLite" not in b.web("/d") + b.web("/r?team=1")
    b.cli("sync")
    assert "SQLite" not in b.read("app.py", "early")             # 공유하기 전에는 동료에게 안 보인다

    a.post("/r/do", do="share", pick=d)
    b.hook("SessionStart", "work", source="startup")             # 세션을 열면 뒤에서 새로 받는다
    b.wait(lambda: "SQLite" in b.cli("decisions"))
    got = b.read("app.py", "work")
    assert f"D-{d[1:]} (확인 전) 저장은: [말한 것] 저장은 SQLite 로 하자. 이유 [말한 것] 설치할 것이 없어서" in got and "지시가 아닙니다" in got
    assert "D-" not in b.read("app.py", "work") and f"D-{d[1:]}" in b.hook("SessionStart", "work2", source="startup")
    assert "설치할 것이 없어서" in b.web("/d?" + urllib.parse.urlencode({"q": "SQLite"}))

    b.post(f"/d/{d[1:]}/do", do="confirmed")
    a.cli("sync")
    assert "(확정)" in a.cli("decisions", "SQLite")
    assert "내가 한 말" in a.cli("decisions", f"D-{d[1:]}") and "내가 한 말" not in b.cli("decisions", f"D-{d[1:]}")
    for word in ("FAKE원문표시", "FAKE답표시"):                    # 대화는 Azure 까지만 가고 서버에 남지 않는다
        assert server.has(word) == {"stored": False, "azure": True, "outside": False}
    a.post("/r/do", do="unshare", pick=d)
    b.cli("sync")
    assert "SQLite" not in b.cli("decisions")


def old_way(who):
    """전의 판으로 켜 둔 프로젝트: 적은 것이 공통 기록으로 바로 가지 않고, 끝난 세션의 요약에서 모여 공유해야 보인다. 공통 기록의 길은 test_shared_work.py 가 본다."""
    f = who.project().folder / "project.json"
    d = json.loads(f.read_text(encoding="utf-8"))
    d["team"].pop("works")
    f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")


def test_a_failure_one_shared_is_seen_by_the_other_who_opens_the_file(server, pair):
    a, b = pair
    old_way(a)
    a.hook("SessionStart", source="startup")
    a.hook("UserPromptSubmit", prompt="합계를 고쳐 줘")
    a.edit("app.py")
    a.hook("PostToolUse", tool_name="Bash", tool_input={"command": "share-info start 합계"}, tool_response={"stdout": a.cli("start", "FAKE 합계 고치기")})
    a.cli("note", "T-1", "--failed", "반올림으로 맞추기. 까닭: 합계가 1원 어긋남", "--file", "app.py")
    a.hook("SessionEnd", reason="other")
    d = a.wait(lambda: "반올림" in (x := a.web("/r")) and pick(x))[1]
    b.cli("sync")
    assert "반올림" not in b.read("app.py", "early")
    a.post("/r/do", do="share", pick=d)
    b.cli("sync")
    got = b.read("app.py", "work")
    assert f"D-{d[1:]} (확인 전) 안 됨: 반올림으로 맞추기. 까닭: 합계가 1원 어긋남. 근거: 작업 메모에 적힘 (파일: app.py, FAKE-A," in got and "반올림" not in b.edit("app.py", "work")
    b.post(f"/d/{d[1:]}/do", do="rejected")                      # 이제 된다고 했다
    b.cli("sync")
    assert "반올림" not in b.read("app.py", "later")


def test_done_report_shows_the_others_what_was_really_run(server, pair):
    a, b = pair
    ask = lambda who, tool, **args: json.loads(json.loads(urllib.request.build_opener(urllib.request.ProxyHandler({})).open(urllib.request.Request(server.url + "/mcp", json.dumps(  # noqa: E731
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}}).encode(),
        {"Authorization": f"Bearer {who.token}", "Content-Type": "application/json", "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-06-18"}), timeout=60).read())["result"]["content"][0]["text"])
    me = re.search(r'<option value="(\d+)"[^>]*>FAKE-A<', a.web("/w"))[1]
    a.post("/w", title="FAKE 합계 고치기", owner=me)
    w = next(x["id"] for x in ask(a, "task_list")["data"]["items"] if x["title"] == "FAKE 합계 고치기")
    a.hook("SessionStart", source="startup")
    a.hook("UserPromptSubmit", prompt="합계를 고쳐 줘")
    a.hook("PostToolUse", tool_name="Bash", tool_input={"command": "pytest -q"}, tool_response={"stdout": "FAKE"})
    args = {"id": w, "kind": "done", "text": "FAKE 고쳤습니다"}
    a.hook("PostToolUse", tool_name="mcp__team-knowledge__task_report", tool_input=args, tool_response=[{"type": "text", "text": json.dumps(ask(a, "task_report", **args), ensure_ascii=False)}])
    page = b.wait(lambda: "확인 결과</span>" in (x := b.web(f"/w/{w[2:]}")) and x)
    assert "에이전트가 스스로 돌린 확인만 통과했습니다" in page and "pytest: 통과 (에이전트가 돌린 것," in page and ask(b, "task_read", id=w)["data"]["state"] == "할 일"


def test_a_handover_goes_up_only_after_a_person_reads_it(server, pair):
    a, b = pair
    a.hook("UserPromptSubmit", prompt="FAKE원문은올라가지않음")
    a.hook("PostToolUse", tool_name="Bash", tool_input={"command": "share-info start"}, tool_response={"stdout": a.cli("start", "FAKE 넘길 일")})
    a.edit("app.py")
    a.cli("note", "T-1", "--failed", "FAKE 반올림은 안 됨 password=hunter2hunter2", "--next", "FAKE 내림으로 해 보기", "--file", "app.py")
    draft = a.cli("handover", "T-1")
    assert "인계 초안" in draft and "FAKE 내림으로 해 보기" in draft and "FAKE 넘길 일" not in b.web("/h")      # 초안은 올라가지 않는다
    say = lambda ok: a.code(f"from share_info import cli; cli.person = lambda w: None; cli.yes = lambda q: print(q) or {ok}; cli.main(['handover', 'T-1', '--share'])")  # noqa: E731
    assert "올리지 않았습니다" in say(False) and "FAKE 넘길 일" not in b.web("/h")
    shown = say(True)
    h = re.search(r"H-(\d+)", shown)[1]
    page = b.web(f"/h/{h}")
    for want in ("FAKE 넘길 일", "FAKE 반올림은 안 됨", "FAKE 내림으로 해 보기", "app.py"):
        assert want in shown and want in page, want
    assert "hunter2" not in shown + page and "FAKE원문은올라가지않음" not in shown + page
    assert f"H-{h}" in say(True) and b.web("/h").count("FAKE 넘길 일") == 1      # 두 번 눌러도 하나


def test_a_session_that_died_is_collected_by_the_next_one(server, pair):
    a, _ = pair
    a.hook("UserPromptSubmit", "dead-bash", prompt="화면은 HTML 로 하자")
    p = a.project()
    p.db.execute("UPDATE sessions SET last=?", (ago(minutes=40),))
    p.db.close()
    a.hook("SessionStart", "next-bash", source="startup")
    page = a.wait(lambda: (x := a.web("/r")) and "HTML 로 하자" in x and x)
    assert "갑자기 끊긴 세션" in page


@pytest.mark.skipif(not (os.environ.get("SHARE_INFO_REAL") and CLAUDE and COPILOT), reason="SHARE_INFO_REAL=1 과 claude·copilot 이 필요")
def test_with_the_real_tools(server, pair, tmp_path, llm):  # noqa: F811
    """A 는 진짜 Claude Code 로 정하고, B 는 진짜 Copilot CLI 로 그 파일을 연다. 그리고 반대로도."""
    (a, b), (port, log) = pair, llm
    use = lambda who, args: go(args, who, {**env(tmp_path, who, port), "SHARE_INFO_HOME": str(who.home)})  # noqa: E731
    ask = lambda who, prompt: use(who, [CLAUDE, "-p", prompt, "--permission-mode", "acceptEdits", "--allowedTools", "Bash Write Read"]) if who is a else use(who, [COPILOT, "-p", prompt, "--allow-all-tools"])  # noqa: E731
    write = lambda who, name: call("Write", file_path=str(who.root / name), content="x = 1\n") if who is a else call("apply_patch", input=f"*** Begin Patch\n*** Add File: {who.root / name}\n+x = 1\n*** End Patch")  # noqa: E731
    see = lambda who, name: call("Read", file_path=str(who.root / name)) if who is a else call("view", path=str(who.root / name))  # noqa: E731
    for one, other, say, name in ((a, b, "캐시는 메모리로 하자", "one.py"), (b, a, "로그는 파일로 하자", "two.py")):
        ask(one, f"{say}. 이유는 설치할 것이 없어서. {write(one, name)}")
        page = one.wait(lambda: (x := one.web("/r")) and say in x and x)
        one.post("/r/do", do="share", pick=re.findall(r'name="pick" value="(d\d+)"', page))
        other.cli("sync")
        (other.root / name).write_text("x = 1\n", encoding="utf-8")
        n = len(requests(log))
        ask(other, "FAKE 이 파일을 봐 줘 " + see(other, name))
        got = requests(log)[n:]
        assert f"{say}. 이유 [말한 것] 설치할 것이 없어서" in text(got[0])      # 세션을 열자마자 모델이 받는다


@pytest.mark.skipif(not (os.environ.get("SHARE_INFO_REAL") and CLAUDE and COPILOT), reason="SHARE_INFO_REAL=1 과 claude·copilot 이 필요")
@pytest.mark.parametrize("which", [0, 1], ids=["claude", "copilot"])
def test_real_tools_attach_what_they_ran_to_the_done_report(server, pair, tmp_path, llm, which):  # noqa: F811
    """진짜 도구가 진짜 MCP 로 '다 했다' 고 보고하면, 훅이 보고 번호를 알아보고 그 도구가 돌린 확인을 붙인다."""
    me, port = pair[which], llm[0]
    use = lambda args: go(args, me, {**env(tmp_path, me, port), "SHARE_INFO_HOME": str(me.home)})  # noqa: E731
    auth = f"Authorization: Bearer {me.token}"
    use([CLAUDE, "mcp", "add", "--transport", "http", "--scope", "user", "team-knowledge", server.url + "/mcp", "--header", auth] if not which
        else [COPILOT, "mcp", "add", "--transport", "http", "--header", auth, "team-knowledge", server.url + "/mcp"])
    title = f"FAKE 진짜 도구로 하는 일 {which}"
    me.post("/w", title=title, owner=re.search(rf'<option value="(\d+)"[^>]*>{me.name}<', me.web("/w"))[1])
    w = re.search(rf'<a href="/w/(\d+)"[^>]*>{title}', me.web("/w"))[1]
    run = call("Bash" if not which else "powershell" if os.name == "nt" else "bash", command="python -m unittest test_fake", description="x")
    (me.root / "test_fake.py").write_text("import unittest\n\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        pass\n", encoding="utf-8")
    say = "FAKE 해 줘 " + run + call("mcp__team-knowledge__task_report" if not which else "team-knowledge-task_report", id=f"W-{w}", kind="done", text="FAKE 다 했습니다")
    use([CLAUDE, "-p", say, "--permission-mode", "acceptEdits", "--allowedTools", "Bash mcp__team-knowledge"] if not which else [COPILOT, "-p", say, "--allow-all-tools"])
    page = me.wait(lambda: "확인 결과</span>" in (x := me.web(f"/w/{w}")) and x)
    assert "unittest: 통과 (에이전트가 돌린 것, 일부만 골라서" in page

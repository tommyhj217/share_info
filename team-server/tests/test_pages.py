"""웹 화면이 휴대폰 폭(390px)과 넓은 화면에서 옆으로 넘치지 않는지. 크롬이 있을 때만 (CI 의 리눅스에는 있다). TK_SHOTS 를 주면 그 폴더에 그림을 남긴다."""
import html
import json
import os
import re
import shutil
import subprocess
from datetime import timedelta
from pathlib import Path

import httpx2 as httpx
import pytest
from test_decisions import Pc
from test_tasks import TODAY, do, ids, new

CHROME = shutil.which("google-chrome") or shutil.which("chromium")
LONG = "FAKE아주긴이름" * 12


def fit(a, tmp_path, *pages):
    out = Path(os.environ.get("TK_SHOTS") or tmp_path)
    out.mkdir(parents=True, exist_ok=True)
    for name, path, word in pages:
        page = a.web.get(path)
        assert page.status_code == 200 and word in page.text, path
        for wide in (390, 1100) if CHROME else ():
            f = tmp_path / f"{name}-{wide}.html"
            f.write_text(f'<!doctype html><meta charset="utf-8"><body style="margin:0"><iframe style="border:0;width:{wide}px;height:1400px" srcdoc="{html.escape(page.text.replace('<details>', '<details open>'))}"></iframe><pre></pre>'
                         "<script>onload=()=>{const d=document.querySelector('iframe').contentDocument.documentElement;document.querySelector('pre').textContent=JSON.stringify([d.scrollWidth,d.clientWidth])}</script>", encoding="utf-8")
            chrome = [CHROME, "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars", f"--user-data-dir={tmp_path / 'chrome'}", f"--window-size={max(wide, 500)},1400"]
            dom = subprocess.run([*chrome, "--dump-dom", f.as_uri()], capture_output=True, text=True, timeout=60).stdout
            got = json.loads(re.search(r"<pre>(\[[^<]+\])</pre>", dom)[1])
            assert got[0] <= got[1] == wide, (name, got)
            if os.environ.get("TK_SHOTS"):
                subprocess.run([*chrome, f"--screenshot={out / f'{name}-{wide}.png'}", f.as_uri()], capture_output=True, timeout=60)
    if not CHROME:
        pytest.skip("화면은 열어 봤고, 폭은 크롬이 있어야 잰다")


@pytest.mark.together
def test_decision_pages_fit(team, tmp_path):
    _, a, b = team
    pa, pb = Pc(a), Pc(b)
    pa.send(("U", "저장은 SQLite 로 하자. 이유는 설치할 것이 없어서"), ("E", f"고침: src/{LONG}.py"), files=[f"src/{LONG}.py"])
    pa.send(("A", "화면은 HTML 로 할까요? 이유는 틀이 필요 없어서"), ("U", "응"), cut=True)
    pb.send(("U", "저장은 파일로 하자"))
    pb.send(("U", "저장은 SQLite 로 하자"))
    pa.send(("U", "합계를 고쳐 줘"), ("N", f"해 봤지만 안 됨: {LONG}. 까닭: {LONG} (파일: src/{LONG}.py)"), files=[f"src/{LONG}.py"])
    a.post("/r/do", do="share", pick=["d1", "d2", "d5"])
    b.post("/r/do", do="share", pick=["d3", "d4"])
    a.post("/d/1/do", do="confirmed")
    fit(a, tmp_path, ("decisions", "/d", "SQLite"), ("decision", "/d/1", "SQLite"), ("tried", "/d/5", "지금도 안 됨"), ("pairs", "/pairs", "SQLite"), ("records", "/r", "SQLite"))


def fill(a, b):
    """오늘과 할 일 화면을 채울 FAKE 자료."""
    me, you = ids(a)[a.name], ids(a)[b.name]
    at = lambda n: (TODAY + timedelta(days=n)).isoformat()  # noqa: E731
    new(a, "FAKE 가져오기 오류 고치기", body="FAKE 표가 둘인 파일에서도 줄 수가 맞으면 끝", project="FAKE 도구", priority=1, due=at(-2))
    new(a, f"FAKE 안내 글 다듬기 {LONG}"[:120], body=LONG, project=LONG[:40], due=at(0))
    new(a, "FAKE 시험 자료 만들기", owner=you, due=at(3))
    new(b, "FAKE 화면 글자 크기 맞추기", owner=me, due=at(5))
    new(a, "FAKE 백업 확인하기", due=at(0))
    new(a, "FAKE 누가 할지 정하기", owner="")
    do(a, 1, "doing")
    a.call("task_report", id="W-1", kind="progress", text="FAKE 원인은 빈 줄이었음")
    a.call("task_report", id="W-1", kind="done", text="FAKE 고치고 시험 12개를 돌려 모두 통과")
    a.call("task_report", id="W-5", kind="blocked", text="FAKE 권한이 없어 멈춤")
    b.call("task_propose", title="FAKE 느린 시험 나누기", body="FAKE 1분이 넘는 시험이 셋 있음", source=f"src/{LONG}.py", due=at(9))
    b.hand("FAKE 문서 정리 이어서 하기", project="FAKE 도구")
    a.hand("FAKE 가져오기 고치던 것", task="W-1")
    a.post("/memo", text=f"FAKE 다음 모임에서 물어볼 것\n{LONG}")
    a.know("FAKE 새 항목")
    return ("home", "/", "FAKE"), ("today", "/today", "FAKE"), ("more", "/more", "그 밖"), ("search", "/t", "FAKE"), ("review", "/review", "FAKE"), ("usage", "/usage", "AI 사용량"), ("tasks", "/w", "FAKE"), ("task", "/w/1", "FAKE"), ("proposal", "/w/7", "FAKE"), ("month", "/w/month", "FAKE"), ("handover", "/h/2", "완전히 지우기")


@pytest.mark.together
@pytest.mark.parametrize("part", [0, 1, 2, 3])
def test_task_pages_fit(two, tmp_path, part):
    fit(two[0], tmp_path, *fill(*two)[part * 2:part * 2 + 2])


@pytest.mark.together
def test_work_pages_fit(two, tmp_path):
    a, b = two
    a.post("/p", name=f"FAKE {LONG}"[:40])
    a.post("/p/1/do", do="auto_on")
    c = a.call("work_open", project="P-1", title=f"FAKE {LONG}"[:120], goal=LONG)["id"]
    a.call("record_save", project="P-1", work=c, items=[{"kind": k, "text": f"FAKE {k} {LONG}", "why": LONG, "basis": LONG, "files": [f"src/{LONG}.py"]} for k in ("progress", "next", "blocked", "check", "done", "decision", "tried")])
    b.call("record_save", project="P-1", work=c, items=[{"kind": "next", "text": "FAKE 남은 일"}])
    a.post("/d/1/do", do="confirmed")
    a.post("/n/1/do", do="rejected")
    fit(a, tmp_path, ("projects", "/p", "FAKE"), ("project", "/p/1", "공통 작업"), ("work", f"/c/{c[2:]}", "확정된 결정"), ("waiting", "/review", "다 했다고 한 공통 작업"))


@pytest.mark.together
def test_story_pages_fit(two, tmp_path):
    a, _ = two
    a.post("/p", name="FAKE 과제")
    a.call("record_save", project="P-1", items=[{"kind": "next", "text": f"FAKE 남은 일 {LONG}", "why": LONG, "basis": LONG, "files": [f"src/{LONG}.py"]}])
    auto = lambda path, **b: httpx.post(a.server.url + path, json=b, headers={"Authorization": f"Bearer {a.token}"}, timeout=30)  # noqa: E731
    auto("/api/project", key="e" * 64, name="FAKE 과제 둘")
    assert auto("/api/auto", project="e" * 64, session="ab" * 32, after=0, upto=9, tool="claude-code", started="2026-12-29T00:00:00+00:00", ended="2026-12-29T01:00:00+00:00", title=f"FAKE 가져오기를 고침 {LONG}",
                done=["FAKE 표가 둘인 파일도 읽게 함", LONG], remaining=["FAKE 큰 파일로 재 보기"], blocked=["FAKE 시험 자료를 받지 못함"], tried=[{"what": f"FAKE 통째로 읽기 {LONG}", "why": "FAKE 메모리가 모자람", "files": ["src/a.py"]}],
                decisions=[{"topic": "FAKE 저장", "what": "FAKE 저장은 SQLite 로 한다", "why": "FAKE 설치할 것이 없어서", "said": True}], commits=[{"id": "a1b2c3d4e5", "title": f"FAKE {LONG}"}],
                checks=[{"name": "pytest", "result": "pass"}, {"name": "ruff", "result": "fail"}], files=[f"src/{LONG}.py", "src/a.py"]).status_code == 200
    fit(a, tmp_path, ("history", "/t", "FAKE 가져오기"), ("session", "/s/1", "FAKE 가져오기"), ("note", "/n/1", "작업에 잇지 않음"), ("project-history", "/p/2", "FAKE 가져오기"))

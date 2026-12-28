"""웹 화면이 휴대폰 폭(390px)과 넓은 화면에서 옆으로 넘치지 않는지. 크롬이 있을 때만 (CI 의 리눅스에는 있다). TK_SHOTS 를 주면 그 폴더에 그림을 남긴다."""
import html
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from test_decisions import Pc

CHROME = shutil.which("google-chrome") or shutil.which("chromium")
LONG = "FAKE아주긴이름" * 12


@pytest.mark.skipif(not CHROME, reason="크롬이 필요")
def test_new_pages_fit(team, tmp_path):
    _, a, b = team
    pa, pb = Pc(a), Pc(b)
    pa.send(("U", "저장은 SQLite 로 하자. 이유는 설치할 것이 없어서"), ("E", f"고침: src/{LONG}.py"), files=[f"src/{LONG}.py"])
    pa.send(("A", "화면은 HTML 로 할까요? 이유는 틀이 필요 없어서"), ("U", "응"), cut=True)
    pb.send(("U", "저장은 파일로 하자"))
    pb.send(("U", "저장은 SQLite 로 하자"))
    a.post("/r/do", do="share", pick=["d1", "d2"])
    b.post("/r/do", do="share", pick=["d3", "d4"])
    a.post("/d/1/do", do="confirmed")
    out = Path(os.environ.get("TK_SHOTS") or tmp_path)
    out.mkdir(parents=True, exist_ok=True)
    for name, path in (("home", "/"), ("decisions", "/d"), ("decision", "/d/1"), ("pairs", "/pairs"), ("records", "/r")):
        page = a.web.get(path)
        assert page.status_code == 200 and (name == "home" or "SQLite" in page.text), path
        for wide in (390, 1100):
            f = tmp_path / f"{name}-{wide}.html"
            f.write_text(f'<!doctype html><meta charset="utf-8"><body style="margin:0"><iframe style="border:0;width:{wide}px;height:1400px" srcdoc="{html.escape(page.text)}"></iframe><pre></pre>'
                         "<script>onload=()=>{const d=document.querySelector('iframe').contentDocument.documentElement;document.querySelector('pre').textContent=JSON.stringify([d.scrollWidth,d.clientWidth])}</script>", encoding="utf-8")
            chrome = [CHROME, "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars", f"--user-data-dir={tmp_path / 'chrome'}", f"--window-size={max(wide, 500)},1400"]
            dom = subprocess.run([*chrome, "--dump-dom", f.as_uri()], capture_output=True, text=True, timeout=60).stdout
            got = json.loads(re.search(r"<pre>(\[[^<]+\])</pre>", dom)[1])
            assert got[0] <= got[1] == wide, (name, got)
            if os.environ.get("TK_SHOTS"):
                subprocess.run([*chrome, f"--screenshot={out / f'{name}-{wide}.png'}", f.as_uri()], capture_output=True, timeout=60)

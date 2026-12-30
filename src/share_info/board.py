"""작업판: 이 컴퓨터의 모든 프로젝트를 사람이 한눈에. 채팅 이력에서 어떻게 정했는지도 찾는다. 읽기만 하고 이 컴퓨터에서만 열린다."""
from __future__ import annotations

import html
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

from . import brief, recall
from .today import MINE, sheet
from .store import Refused, projects, short_time
from .work import ORDER, Desk, View


def page(refresh: int = 0) -> str:
    esc = lambda s: html.escape(" ".join(str(s).split()))  # noqa: E731
    body, total, mine = [], dict.fromkeys(ORDER, 0), 0
    got, gone = projects()
    for prj in got:
        vs, s = Desk(prj).views(), sheet(prj)
        mine += s.count
        body.append(f"<h2>{esc(prj.name)}</h2>")
        note = [f"내가 정할 것 {s.count}개 (share-info review)" if s.count else "", f"맡길 수 있는 것 {len(s.ready)}개" if s.ready else "",
                f"지식 제안 {s.facts}개" if s.facts else "", *(f"허락할 확인 {n}: {c}" for n, c in s.commands)]
        if any(note):
            body.append("<p class='sum'>" + esc(" · ".join(filter(None, note))) + "</p>")
        for v in vs:
            total[v.state] += 1
            body.append(_card(v, esc))
        if not vs:
            body.append("<p class='sum'>아직 적힌 작업이 없음</p>")
        if past := brief.loose_sessions(prj, most=5):
            body.append("<details><summary>작업에 잇지 않은 최근 세션</summary><ul>" + "".join(f"<li>{esc(x[2:])}</li>" for x in past) + "</ul></details>")
    body += [f"<h2>{esc(n)}</h2><p class='sum'>저장소 폴더를 찾을 수 없음</p>" for n in gone]
    top = f"""<h1>{f'내가 정할 것 {mine}개' if mine else '지금 내가 정할 것은 없습니다'}</h1><p class="sum">{' · '.join(f'{k} {n}' for k, n in total.items() if n) or '적힌 작업이 없습니다.'}</p>"""
    return _frame("작업판", top + _search([p.name for p in got], esc) + "".join(body), refresh)


def _search(names: list[str], esc, name: str = "", q: str = "") -> str:
    return ("<form action='/why'><select name='project' aria-label='프로젝트'>" + "".join(f"<option value='{i}'{' selected' if n == name else ''}>{esc(n)}</option>" for i, n in enumerate(names))
            + f"</select><input name='q' value='{esc(q)}' placeholder='어떻게 정했었나: 낱말이나 D-번호' aria-label='찾을 낱말' required><button>채팅에서 찾기</button></form>") if names else ""


def history(project: str, q: str, every: bool = False) -> str:
    esc = lambda s: html.escape(" ".join(str(s).split()))  # noqa: E731
    got, _ = projects()
    prj = got[int(project)] if project.isascii() and project.isdigit() and int(project) < len(got) else None
    if not prj:
        return _frame("찾기", "<p><a href='/'>작업판</a></p><p>그런 프로젝트가 없습니다.</p>")
    try:
        text = re.sub(r" 더 보려면 `--all`.*", "", recall.why(prj, q[:300], 100 if every else 20, every=every))
    except Refused as ex:
        text = str(ex)
    blocks = "".join(f"<article>{html.escape(x)}</article>" if x.startswith("[") else f"<p class='pre'>{html.escape(x)}</p>" for x in re.split(r"\n(?=\[\d+\] )|\n\n", text) if x.strip())
    return _frame(f"{esc(q)} 찾기", f"<p><a href='/'>작업판</a></p><h1>{esc(prj.name)}: 어떻게 정했었나</h1>" + _search([p.name for p in got], esc, prj.name, q) + f"<div class='found'>{blocks}</div>" + ("" if every else f"<p><a href='/why?{urlencode({'project': project, 'q': q[:300], 'all': 1}).replace('&', '&amp;')}'>이 낱말이 나온 대목 모두 보기</a></p>"))


def _frame(title: str, body: str, refresh: int = 0) -> str:
    meta = f"<meta http-equiv='refresh' content='{refresh}'>" if refresh else ""
    return f"""<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">{meta}
<title>{title}</title><style>
:root{{color-scheme:light dark;--line:light-dark(#d9dde3,#3a3f47);--sub:light-dark(#59616c,#a5adb8);--card:light-dark(#fff,#1d2126)}}
body{{font:16px/1.5 system-ui,"Malgun Gothic",sans-serif;margin:0 auto;padding:20px 16px;max-width:900px;background:light-dark(#f5f6f8,#14171b)}}
h1{{font-size:22px;margin:0}}h2{{font-size:18px;margin:24px 0 8px}}.sum{{color:var(--sub);margin:4px 0 12px;overflow-wrap:anywhere}}
article{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px;margin:0 0 10px;overflow-wrap:anywhere}}
header{{display:flex;flex-wrap:wrap;gap:4px 10px;align-items:baseline}}header b{{border-radius:6px;padding:1px 8px;background:light-dark(#e8eaee,#2d333b)}}
.you header b{{background:#a94700;color:#fff}}.ok header b{{background:#1b6e3c;color:#fff}}small{{color:var(--sub);font-size:14px}}
ul{{margin:6px 0 0;padding-left:20px}}li.warn{{color:light-dark(#a02020,#ff9a8f)}}
form{{display:flex;flex-wrap:wrap;gap:8px;margin:12px 0}}form input{{flex:1 1 220px;min-width:0}}form select{{max-width:100%}}form *{{font:inherit;padding:6px 10px;border:1px solid var(--line);border-radius:8px;background:var(--card);color:inherit}}
.found article,.pre{{white-space:pre-wrap;overflow-wrap:anywhere}}a{{color:inherit}}summary{{cursor:pointer;color:var(--sub)}}
</style>{body}</html>"""


def _card(v: View, esc) -> str:
    cls = "you" if v.state in MINE else "ok" if v.state == "완료" else ""
    items = ([f"<li>나온 곳: {esc(v.origin)}</li>"] if v.origin else []) + [f"<li>{esc(w)}</li>" for w in v.why] + [f"<li class='warn'>{esc(c)}</li>" for c in v.cautions]
    if v.state != "완료":
        items += [f"<li>기준 {esc(t)}: {esc(w)}</li>" for t, w in v.criteria] + ([f"<li>남은 일 [에이전트]: {esc(v.next[:300])}</li>"] if v.next else [])
    foot = " · ".join(filter(None, [v.who, short_time(v.active) if v.active else "", f"기준 {v.passed}/{len(v.criteria)}" if v.criteria else "완료 기준 없음"]))
    return f"<article class='{cls}'><header><b>{esc(v.state)}</b><span>{v.key} {esc(v.title)}</span><small>{esc(foot)}</small></header><ul>{''.join(items)}</ul></article>"


def handler(port: int) -> type[BaseHTTPRequestHandler]:
    class H(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            # 다른 사이트가 이름만 바꿔 이 주소를 읽는 것을 막는다 (DNS rebinding)
            if self.headers.get("Host") not in (f"127.0.0.1:{port}", f"localhost:{port}"):
                self.send_error(403)
                return
            u = urlsplit(self.path)
            if u.path not in ("/", "/why") or u.path == "/" and u.query:
                self.send_error(404)
                return
            q = parse_qs(u.query)
            b = (page(refresh=20) if u.path == "/" else history(q.get("project", [""])[0], q.get("q", [""])[0], "all" in q)).encode("utf-8")
            self.send_response(200)
            for k, v in (("Content-Type", "text/html; charset=utf-8"), ("Content-Length", str(len(b))), ("Cache-Control", "no-store"),
                         ("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'")):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(b)

        def log_message(self, *a: object) -> None:
            pass
    return H


def serve(port: int) -> None:
    ThreadingHTTPServer(("127.0.0.1", port), handler(port)).serve_forever()

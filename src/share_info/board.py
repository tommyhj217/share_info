"""작업판: 이 컴퓨터의 모든 프로젝트를 사람이 한눈에. 읽기만 하고 이 컴퓨터에서만 열린다."""
from __future__ import annotations

import html
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .store import Project, registry, short_time
from .work import ORDER, Desk, View

YOURS = ("기준 실패", "막힘", "사람 확인 필요", "허락 필요", "확인 필요", "커밋 전", "멈춤")


def projects() -> list[Project]:
    return [Project(d, i, Path(i["root"])) for d, i in registry() if i.get("root")]


def page(refresh: int = 0) -> str:
    esc = lambda s: html.escape(" ".join(str(s).split()))  # noqa: E731
    body, total = [], dict.fromkeys(ORDER, 0)
    for prj in projects():
        if not prj.root.is_dir():
            body.append(f"<h2>{esc(prj.name)}</h2><p class='sum'>저장소 폴더를 찾을 수 없음</p>")
            continue
        vs = Desk(prj).views()
        prop = prj.one("SELECT count(*) FROM knowledge WHERE state='proposed'")[0]       # type: ignore[index]
        wait = prj.all("SELECT name, command FROM checks WHERE state='proposed'")
        body.append(f"<h2>{esc(prj.name)}</h2>")
        if prop or wait:
            body.append("<p class='sum'>" + esc(" · ".join(filter(None, [f"확인할 지식 제안 {prop}개 (share-info knowledge)" if prop else "",
                        *(f"허락할 확인 {w['name']}: {w['command']}" for w in wait)]))) + "</p>")
        for v in vs:
            total[v.state] += 1
            body.append(_card(v, esc))
        if not vs:
            body.append("<p class='sum'>아직 적힌 작업이 없음</p>")
    meta = f"<meta http-equiv='refresh' content='{refresh}'>" if refresh else ""
    return f"""<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">{meta}
<title>작업판</title><style>
:root{{color-scheme:light dark;--line:light-dark(#d9dde3,#3a3f47);--sub:light-dark(#59616c,#a5adb8);--card:light-dark(#fff,#1d2126)}}
body{{font:16px/1.5 system-ui,"Malgun Gothic",sans-serif;margin:0 auto;padding:20px 16px;max-width:900px;background:light-dark(#f5f6f8,#14171b)}}
h1{{font-size:22px;margin:0}}h2{{font-size:18px;margin:24px 0 8px}}.sum{{color:var(--sub);margin:4px 0 12px;overflow-wrap:anywhere}}
article{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px;margin:0 0 10px;overflow-wrap:anywhere}}
header{{display:flex;flex-wrap:wrap;gap:4px 10px;align-items:baseline}}header b{{border-radius:6px;padding:1px 8px;background:light-dark(#e8eaee,#2d333b)}}
.you header b{{background:#a94700;color:#fff}}.ok header b{{background:#1b6e3c;color:#fff}}small{{color:var(--sub);font-size:14px}}
ul{{margin:6px 0 0;padding-left:20px}}li.warn{{color:light-dark(#a02020,#ff9a8f)}}
</style><h1>작업판</h1><p class="sum">{' · '.join(f'{k} {n}' for k, n in total.items() if n) or '적힌 작업이 없습니다.'}</p>{''.join(body)}</html>"""


def _card(v: View, esc) -> str:
    cls = "you" if v.state in YOURS else "ok" if v.state == "완료" else ""
    items = [f"<li>{esc(w)}</li>" for w in v.why] + [f"<li class='warn'>{esc(c)}</li>" for c in v.cautions]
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
            if self.path != "/":
                self.send_error(404)
                return
            b = page(refresh=20).encode("utf-8")
            self.send_response(200)
            for k, v in (("Content-Type", "text/html; charset=utf-8"), ("Content-Length", str(len(b))), ("Cache-Control", "no-store"),
                         ("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'")):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(b)

        def log_message(self, *a: object) -> None:
            pass
    return H


def serve(port: int) -> None:
    ThreadingHTTPServer(("127.0.0.1", port), handler(port)).serve_forever()

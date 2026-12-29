"""인계 초안. 이미 있는 기록에서 코드로만 만들고, AI 가 새로 쓰지 않는다. 저장하지 않으므로 부를 때마다 지금 기록이 나온다.

여기까지는 이 컴퓨터를 떠나지 않는다. 팀에 올리는 것은 사람이 터미널에서 초안을 보고 정한 때뿐이다 (`share-info handover T-3 --share`).
사용자가 친 요청 글은 넣지 않는다. 원래 문장은 이 컴퓨터에만 두기로 정했다.
"""
from __future__ import annotations

import json
import re

from .redact import clip
from .store import Project, short_time
from .work import Desk, files_of, tool_ko

PARTS = {"goal": "목표", "done": "한 일", "failed": "실패한 것", "decided": "정한 것", "remaining": "남은 일"}      # 팀 서버의 인계와 같은 다섯 칸
MOST = 9000                      # 서버는 칸마다 10,000자까지


def draft(prj: Project, tid: int) -> dict[str, str]:
    desk = Desk(prj)
    v, r = desk.view(tid), desk.row(tid)
    notes = prj.all("SELECT * FROM live_notes WHERE task=? AND text<>'' ORDER BY id", tid)

    def said(kind: str, n: int = 12) -> list[str]:
        out = []
        for x in [x for x in notes if x["kind"] == kind][-n:]:
            files = list(json.loads(x["files"]))
            who = "사람" if x["by"] == "person" else f"에이전트 {tool_ko(x['tool'])}" if x["tool"] else "에이전트"
            out.append(f"- [{who}] {x['text']}" + (f" (파일: {', '.join(files[:5])})" if files else ""))
        return out
    files = files_of(prj, "task=?", tid)
    done = [*said("progress"), *([f"- [코드] 고친 파일 {len(files)}개: {', '.join(files[:30])}" + (" 외" if len(files) > 30 else "")] if files else []),
            *(f"- [코드] 확인 '{t}': {w}" for t, w in v.criteria)]
    failed = [*said("failed"), *(f"- [코드] '{x['chk']}' 가 마지막에 {'실패함' if x['result'] == 'fail' else '모름으로 끝남'} ({short_time(x['t'])}): {x['why'] or '까닭 모름'}" for x in prj.all(
        "SELECT * FROM runs WHERE result<>'pass' AND chk IN (SELECT chk FROM criteria WHERE task=?) AND id IN (SELECT max(id) FROM runs GROUP BY chk)", tid))]
    typed = []                                                   # 이 작업을 하던 세션에서 사용자가 '결정: …' 으로 직접 적은 것
    for e in prj.all("SELECT data FROM events WHERE kind='decided' AND session IN (SELECT DISTINCT session FROM events WHERE task=?) ORDER BY n", tid):
        d = json.loads(e["data"])
        typed.append(f"- [사람이 적음] {d['topic']}: {d['what']}. 이유: {d.get('why') or '이유 미확인'}")
    nx = said("next", 1)
    left = [*nx, *([f"- [에이전트] 막힌 것: {r['blocked']}"] if r["blocked"] else []), *(f"- 주의 {c}" for c in v.cautions)]
    if not nx and v.state != "완료":
        left.append("- 남은 일을 적은 기록이 없음. 넘기기 전에 적어 주세요")
    return {"summary": clip(f"{v.title} ({v.state})", 160), "goal": _fit([v.goal or "- 적힌 목표가 없음", *(f"- 완료 기준: {t}" for t, _ in v.criteria)]), "done": _fit(done), "failed": _fit(failed), "decided": _fit([*typed, *said("decision")]),
            "remaining": _fit([*left, *_code(prj)]), "task": m[0].upper() if (m := re.search(r"\bW-\d+\b", v.origin, re.I)) else ""}


def _code(prj: Project) -> list[str]:
    """인계에는 코드가 들어 있지 않다. 받는 사람이 어디서 이어야 하는지."""
    out = [f"- [코드] 브랜치 {prj.branch() or '없음'}, 커밋 {prj.head() or '없음'}"]
    st, ahead = prj.git("status", "--porcelain"), prj.git("rev-list", "--count", "@{upstream}..HEAD")
    if st is None:
        out.append("- [코드] 커밋하지 않은 변경이 있는지 확인하지 못함")
    elif st:
        out.append(f"- [코드] 커밋하지 않은 파일 {len(st.splitlines())}개는 받는 사람에게 없음")
    out.append("- [코드] 이 브랜치를 원격에 올린 적이 있는지 모름" if ahead is None else f"- [코드] 원격에 올리지 않은 커밋 {ahead}개는 받는 사람에게 없음" if ahead != "0" else "- [코드] 커밋은 모두 원격에 있음")
    return out


def _fit(lines: list[str]) -> str:
    text = "\n".join(lines) or "없음 (적힌 기록이 없음)"
    return text if len(text) <= MOST else text[:MOST].rsplit("\n", 1)[0] + "\n- (길어서 뒤를 줄임)"


def text(d: dict[str, str], shared: bool = False) -> str:
    out = [f"# {'인계' if shared else '인계 초안'}: {d['summary']}"]
    if not shared:
        out.append("이 컴퓨터의 기록에서 만든 초안입니다. 아직 아무 데도 올리지 않았습니다. [에이전트] 줄은 틀릴 수 있습니다.")
    out += [f"\n## {ko}\n{d[k]}" for k, ko in PARTS.items()]
    if not shared:
        out.append("\n고칠 것은 `share-info note` 로 더 적거나 `share-info undo N-번호` 로 거둔 뒤 다시 만드세요. 공유는 사람이 정합니다: 팀 서버에는 `share-info handover T-번호 --share`, 파일로는 `share-info export T-번호 -o 파일`.")
    return "\n".join(out)

"""정해 둔 FAKE 대화를 실제 모델에 보내, 나온 결정과 지식이 기대와 같은지 견준다.

    docker compose exec team-knowledge python -m team_knowledge samples            모두
    docker compose exec team-knowledge python -m team_knowledge samples 바꾸기      이름에 그 낱말이 든 것만

세션을 받는 진짜 길(api.take)을 그대로 지난다. 다만 저장은 임시 폴더의 새 파일에 하고 끝나면 지운다. 쓰고 있는 자료는 읽지도 고치지도 않는다.
대화는 samples.json 에 있다. sessions 는 하루 간격이고, "same": true 는 앞 세션의 이어진 부분이다. expect 는 마지막에 남아야 하는 결정과 지식 전부다. tried 가 있으면 안 된 것만 견준다.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

from . import api, azure, decisions, members, usage
from .store import Actor, Store

FILE = Path(__file__).with_name("samples.json")


def load() -> list[dict[str, Any]]:
    return list(json.loads(FILE.read_text(encoding="utf-8"))["cases"])


def _flat(s: str) -> str:
    return re.sub(r"\s+", "", s).casefold()


def _has(text: str, words: list[str]) -> bool:
    return all(_flat(w) in _flat(text) for w in words)


def compare(got: list[dict[str, Any]], facts: list[dict[str, Any]], lost: int, tried: list[dict[str, Any]], want: dict[str, Any]) -> str:
    """기대와 다른 점 하나. 같으면 빈 글. '안 된 것' 의 대화는 그것만 본다 (거기서 나올 수 있는 결정은 정해 두지 않았다)."""
    if "tried" in want:
        if len(tried) != len(want["tried"]):
            return f"안 된 것이 {len(want['tried'])}개여야 하는데 {len(tried)}개"
        for w in want["tried"]:
            if not any(_has(x["what"], w["what"]) and _has(x["why"], w["why"]) and x["files"] == w["files"] for x in tried):
                return f"'{' '.join(w['what'])}' 가 없거나, 까닭이나 파일이 다름"
        return ""
    if len(got) != len(want["decisions"]):
        return f"결정이 {len(want['decisions'])}개여야 하는데 {len(got)}개"
    for w in want["decisions"]:
        d = next((x for x in got if _has(x["what"], w["what"])), None)
        name = " ".join(w["what"])
        if not d:
            return f"'{name}' 결정이 없음"
        if d["what_by"] != w["by"]:
            return f"'{name}' 결정이 [{w['by']}] 이어야 하는데 [{d['what_by']}]"
        if d["why_by"] != w["why_by"] or not _has(d["why"], w["why"]):
            return f"'{name}' 의 이유가 다름"
        past = " ".join(f"{p['what']} {p['why']}" for p in d["past"])
        if len(d["past"]) != w.get("changed", 0) or not _has(past, w.get("before", [])):
            return f"'{name}' 의 이력이 다름"
    known = want.get("knowledge", [])
    if len(facts) != len(known):
        return f"지식이 {len(known)}개여야 하는데 {len(facts)}개"
    for w in known:
        d = next((x for x in facts if _has(x["what"], w["text"])), None)
        if not d:
            return f"'{' '.join(w['text'])}' 지식이 없음"
        if len(d["past"]) != w.get("changed", 0) or not _has(" ".join(p["what"] for p in d["past"]), w.get("before", [])):
            return f"'{' '.join(w['text'])}' 의 이력이 다름"
    return "" if lost == want.get("unplaced", 0) else f"붙일 결정을 못 찾은 이유가 {want.get('unplaced', 0)}개여야 하는데 {lost}개"


def play(store: Store, who: Actor, n: int, case: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int, list[dict[str, Any]]]:
    key = f"{n:064x}"
    decisions.register(store, who, key, f"FAKE 과제 {n}")
    session, after = 0, 0
    for day, s in enumerate(case["sessions"], 1):
        session, after = (session, after + 100) if s.get("same") else (day, 0)
        t = f"2026-01-{day:02d}T00:00:00+00:00"
        lines = [api.LineIn(who=w, text=text, t=t, k=sum(x[0] in "UP" for x in s["lines"][:i])) for i, (w, text) in enumerate(s["lines"], 1)]
        api.take(store, who, api.SessionIn(project=key, session=f"{n * 100 + session:016x}", after=after, upto=after + 100, tool="FAKE", started=t, ended=t, lines=lines, files=s.get("files", [])))
    with store.read() as db:
        space = decisions.space_of(db, who, key)
    got, facts, tried = ([decisions.page(store, who, v["did"]) for v in decisions.rows(store, who, space, kind=k)[0]] for k in ("decision", "fact", "tried"))
    return got, facts, sum(len(r["unplaced"]) for r in decisions.records(store, who, limit=1000) if r["project"] == f"FAKE 과제 {n}"), tried


def main(words: list[str]) -> int:
    if p := azure.problem():
        print(p)
        return 1
    cases = [c for c in load() if all(w in c["name"] for w in words)]
    print(f"배포 {os.environ['AZURE_OPENAI_DEPLOYMENT_SUMMARY']} 에 FAKE 대화 {len(cases)}개를 보냅니다 (모델 호출 {sum(len(c['sessions']) for c in cases)}번).")
    bad = 0
    with tempfile.TemporaryDirectory() as tmp:
        store = Store(Path(tmp) / "data")
        members.add(store, "FAKE")
        who = Actor(1, "mcp", "samples")
        for n, case in enumerate(cases, 1):
            try:
                got, facts, lost, tried = play(store, who, n, case)
            except azure.NotNow as e:
                print(f"멈춤  {case['name']}: {e}\n{usage.text(store)}")
                return 1
            no = compare(got, facts, lost, tried, case["expect"])
            bad += bool(no)
            print(f"{'다름' if no else '맞음'}  {case['name']}" + (f": {no}" if no else ""), flush=True)
            for d in got if no else []:
                print(f"      나온 것: [{d['what_by']}] {d['what']} / 이유 [{d['why_by']}] {d['why']}" + "".join(f" / 전에는 {p['what']} ({p['why'] or '이유 미확인'})" for p in d["past"]))
            for d in facts if no else []:
                print(f"      나온 지식: {d['what']}" + "".join(f" / 전에는 {p['what']}" for p in d["past"]))
            for d in tried if no else []:
                print(f"      나온 안 된 것: {d['what']} / 까닭 {d['why']} / 파일 {', '.join(d['files'])}")
        print("쓴 토큰 (팀의 사용량에는 넣지 않음): " + usage.total(store))
    print(f"{len(cases)}개 가운데 {len(cases) - bad}개 맞음")
    return int(bool(bad))

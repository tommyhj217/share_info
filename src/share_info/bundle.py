"""동료에게 건네기·받기. 사람이 미리보기를 보고 파일로 만들고, 보내는 것도 사람이 한다.

대화 원문·명령·파일 내용은 넣지 않는다. 받은 것은 확정이 아니라 '제안' 으로 들어온다.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import brief, knowledge
from .redact import clip, personal
from .store import Project, Refused, now
from .work import KINDS, Desk

FORMAT = "share-info/1"


def compose(prj: Project, tids: list[int]) -> dict[str, Any]:
    desk, tasks = Desk(prj), []
    for t in tids:
        v, r = desk.view(t), desk.row(t)
        notes = prj.all("SELECT kind, text, by, t FROM live_notes WHERE task=? AND text<>'' ORDER BY id", t)
        tasks.append({"title": v.title, "goal": v.goal, "state": v.state, "evidence": v.why, "cautions": v.cautions,
                      "criteria": [{"text": a, "result": b} for a, b in v.criteria], "commit": r["base_commit"] or "",
                      "files": brief.files_of(prj, "task=?", t)[:50], "notes": [dict(n) for n in notes[-40:]]})
    know = [{"topic": r["topic"], "text": r["text"], "kind": r["kind"]} for r in knowledge.confirmed(prj) if not r["source"]]
    return _clean({"format": FORMAT, "project": prj.name, "made": now(), "tasks": tasks, "knowledge": know})


def _clean(x: Any) -> Any:
    if isinstance(x, str):
        return personal(x)
    if isinstance(x, list):
        return [_clean(i) for i in x]
    return {k: _clean(v) for k, v in x.items()} if isinstance(x, dict) else x


def preview(b: dict[str, Any]) -> str:
    out = [f"프로젝트 {b['project']} · 작업 {len(b['tasks'])}개 · 확정된 지식 {len(b['knowledge'])}개"]
    for t in b["tasks"]:
        out += [f"\n[{t['state']}] {t['title']}", f"  목표: {t['goal'] or '-'}", *(f"  근거: {w}" for w in t["evidence"]), *(f"  기준 {c['text']}: {c['result']}" for c in t["criteria"]),
                f"  고친 파일: {', '.join(t['files']) or '-'}", *(f"  {KINDS.get(n['kind'], n['kind'])}: {n['text']}" for n in t["notes"])]
    return "\n".join(out + ["\n지식:"] + [f"  {k['topic']}: {k['text']}" for k in b["knowledge"]])


def take(prj: Project, path: Path, who: str) -> str:
    if path.stat().st_size > 5_000_000:
        raise Refused("파일이 너무 큽니다 (5MB 까지).")
    try:
        b = json.loads(path.read_text(encoding="utf-8"))
        if b["format"] != FORMAT:
            raise Refused(f"읽을 수 없는 형식입니다: {b['format']}")
        tasks = [(str(t["title"]), str(t["goal"]), str(t["state"]), [(str(n["kind"]), str(n["text"])) for n in t["notes"]], [str(f) for f in t["files"]]) for t in b["tasks"]]
        know = [(str(k["topic"]), str(k["text"]), str(k["kind"])) for k in b["knowledge"]]
    except (KeyError, TypeError, ValueError) as ex:
        raise Refused(f"share-info 가 만든 파일이 아닙니다 ({type(ex).__name__}).") from ex
    origin, made = f"{clip(who, 40)} 에게 받음", []
    for title, goal, state, notes, files in tasks:
        tid = Desk(prj).create(f"[받음] {title}", goal, by="agent", origin=origin)
        Desk(prj).note(tid, "progress", f"{origin}. 보낸 쪽의 상태는 '{clip(state, 20)}' 였고 여기서 확인한 것은 아님. 고친 파일: {', '.join(files[:20]) or '-'}", tool=origin)
        for kind, text in notes[-40:]:
            if kind in KINDS and kind not in ("done", "blocked"):
                Desk(prj).note(tid, kind, text, tool=origin)
        made.append(f"T-{tid}")
    for topic, text, kind in know:
        knowledge.add(prj, text, by="agent", topic=topic, kind="decision" if kind == "decision" else "knowledge", tool=origin, origin=origin)
    return f"작업 {', '.join(made) or '없음'}, 지식 제안 {len(know)}개를 받았습니다. 지식은 확정하기 전까지 다음 에이전트에게 사실로 주지 않습니다."

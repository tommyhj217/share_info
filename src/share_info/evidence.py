"""에이전트가 팀 서버의 할 일을 '다 했다' 고 보고한 그때, 이 컴퓨터가 본 확인 결과를 모은다.

에이전트의 말이 아니라 기록에서만 가져온다. 돌린 명령의 글자와 출력은 넣지 않는다 (이름, 결과, 시험 수, 시각, 커밋 번호뿐).
    run    허락된 확인을 share-info 가 직접 돌린 것. 그때의 코드 지문이 있어 지금 코드와 같은지 안다
    seen   에이전트가 셸에서 돌리는 것을 훅이 본 것. 그 뒤에 파일을 고친 기록이 있는지만 안다
"""
from __future__ import annotations

import json
import re
from typing import Any, Callable

from .store import Project, now
from .work import Desk

MOST = 20


def _runs(desk: Desk, tid: int) -> list[dict[str, Any]]:
    prj, out = desk.prj, []
    for c in prj.all("SELECT DISTINCT chk FROM criteria WHERE task=? AND chk IS NOT NULL ORDER BY id", tid):
        k = prj.one("SELECT * FROM checks WHERE name=?", c["chk"])
        r = prj.one("SELECT * FROM runs WHERE chk=? AND command=? ORDER BY id DESC", c["chk"], k["command"]) if k and k["state"] == "approved" else None
        if r:
            out.append({"name": c["chk"], "how": "run", "result": r["result"], "tests": r["passed"], "at": r["t"], "commit": r["commit_id"] or "", "same": r["code"] == desk.code if r["code"] and desk.code else None})
        else:
            out.append({"name": c["chk"], "how": "run", "result": "none"})
    return out


def _seen(prj: Project, sid: str) -> list[dict[str, Any]]:
    got: dict[tuple[str, bool], dict[str, Any]] = {}
    for e in prj.all("SELECT t, kind, data FROM events WHERE session=? AND kind IN ('cmd','edit') ORDER BY n", sid):
        d = json.loads(e["data"])
        if e["kind"] == "edit":
            if d.get("ok") is not False and any(not f.startswith("(") for f in d.get("files") or []):      # 저장소 밖의 파일은 상관없다
                for x in got.values():
                    x["same"] = False
        for name, part in d.get("ran") or []:                        # 정말 돌린 것만. 전의 판이 적은 것은 결과를 믿을 수 있는지 몰라 넣지 않는다
            got.pop((name, True), None)                              # 마지막에 돌린 것만. 전부 돌렸으면 앞서 골라 돌린 것도 덮는다
            if not part:
                got.pop((name, False), None)
            got[name, part] = {"name": name, "how": "seen", "part": part, "result": d["result"], "at": e["t"], "same": True}
    return list(got.values())


def gather(prj: Project, sid: str, tid: int | None, hide: Callable[[str], str]) -> dict[str, Any]:
    desk = Desk(prj)
    items = [*(_runs(desk, tid) if tid else []), *_seen(prj, sid)]
    crit = prj.all("SELECT * FROM criteria WHERE task=? ORDER BY id", tid) if tid else []
    cautions = desk._cautions(desk.row(tid), crit) if tid else []
    return {"at": now(), "commit": prj.head(), "dirty": desk.code != desk.committed if desk.code and desk.committed else None,
            "items": [{**x, "name": hide(x["name"])[:60]} for x in items[-MOST:]], "cautions": [hide(re.sub(r"^\[코드\] ", "", c))[:300] for c in cautions[:5]]}

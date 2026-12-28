"""서버 관리 명령: python -m team_knowledge serve | add | invite | disable | enable | people | backup | scrub"""
from __future__ import annotations

import argparse
import getpass
import logging
import os
import sqlite3
import sys
from pathlib import Path

from . import members
from .store import TRIGGERS, Refused, Store, log, name_key


def backup(store: Store, to: Path) -> None:
    """서버가 도는 동안에도 안전한 복사본을 만든다. 파일을 그냥 복사하면 최근 변경이 빠질 수 있다."""
    fd = os.open(to, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    src, dst = store.open(), sqlite3.connect(to)
    try:
        src.backup(dst)
        dst.execute("PRAGMA journal_mode=DELETE")
        if dst.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise Refused("백업을 확인하지 못했습니다. 이 파일을 쓰지 마세요.")
    finally:
        src.close()
        dst.close()


def scrub(store: Store, value: str) -> int:
    """가리지 못하고 저장된 값을 지난 판과 기록까지 모두 지운다. 더하기만 하는 기록의 단 하나뿐인 예외."""
    if len(value.strip()) < 4:
        raise Refused("4자 이상 적어 주세요.")
    n = 0
    with store.write() as db:
        for t in TRIGGERS:
            db.execute(f"DROP TRIGGER {t}")
        for table in ("spaces", "entries", "revisions", "handovers", "changes", "tokens"):
            for c in db.execute(f"PRAGMA table_info({table})").fetchall():
                if c["type"] != "TEXT" or c["name"] in ("hash", "kind", "status", "before", "after"):
                    continue
                for v, to in ((value, "[가림:지움]"), (name_key(value), "[가림:지움]")):
                    n += db.execute(f"UPDATE {table} SET {c['name']}=replace({c['name']},?,?) WHERE instr({c['name']},?)", (v, to, v)).rowcount
        for sql in TRIGGERS.values():
            db.execute(sql)
        if n:
            log(db, members.SERVER, "scrub", "server", 0, note=f"{n}칸")
    db = store.open()
    try:
        db.execute("VACUUM")
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        db.close()
    return n


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="team_knowledge", description="팀 지식 공유 MCP 서버")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("serve", help="서버 켜기")
    for c, h in (("add", "사람을 넣고 초대 링크 만들기"), ("invite", "초대 링크 다시 만들기 (비밀번호를 잊었을 때)"), ("disable", "그 사람의 토큰과 로그인을 바로 막기"), ("enable", "다시 켜기")):
        sub.add_parser(c, help=h).add_argument("name")
    sub.add_parser("people", help="사람 목록")
    sub.add_parser("backup", help="백업 파일 만들기").add_argument("file", type=Path)
    sub.add_parser("scrub", help="가리지 못하고 저장된 값을 기록까지 모두 지우기 (값은 물어봄)")
    a = p.parse_args(argv)
    if sys.version_info[:2] != (3, 13):
        print("파이썬 3.13 으로 실행해 주세요.", file=sys.stderr)
        return 1
    host, port = os.environ.get("TK_HOST", "127.0.0.1"), int(os.environ.get("TK_PORT", "8080"))
    base = os.environ.get("TK_BASE_URL", f"http://127.0.0.1:{port}").rstrip("/")
    store = Store(Path(os.environ.get("TK_DATA", "data")))
    try:
        if a.cmd == "serve":
            import uvicorn

            from .app import create
            logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
            logging.getLogger("mcp").setLevel(logging.ERROR)
            # 주소에 초대 값과 찾은 낱말이 들어가므로 접속 기록은 남기지 않는다
            uvicorn.run(create(store, base, port), host=host, port=port, workers=1, access_log=False, server_header=False)
        elif a.cmd in ("add", "invite"):
            secret = members.add(store, a.name) if a.cmd == "add" else members.invite(store, a.name)
            print(f"{a.name} 님에게만 전해 주세요. 한 번만 쓸 수 있고 24시간 뒤에 끝납니다.\n{base}/join/{secret}")
        elif a.cmd in ("disable", "enable"):
            members.switch(store, a.name, a.cmd == "enable")
            print("켰습니다." if a.cmd == "enable" else "껐습니다. 토큰과 로그인이 바로 막힙니다.")
        elif a.cmd == "people":
            for m in members.people(store):
                print(f"{m['name']}\t{'켜짐' if m['active'] else '꺼짐'}\t{'비밀번호 있음' if m['joined'] else '초대 중'}\t토큰 {m['tokens']}개")
        elif a.cmd == "backup":
            backup(store, a.file)
            print(f"백업했습니다: {a.file}")
        elif a.cmd == "scrub":
            value = getpass.getpass("지울 값(화면에 보이지 않음): ") if sys.stdin.isatty() else sys.stdin.readline().rstrip("\n")
            n = scrub(store, value)
            print(f"{n}칸에서 지웠습니다. 전에 만든 백업 파일에는 남아 있으니 따로 지우세요." if n else "저장된 글에서 찾지 못했습니다.")
    except (Refused, FileExistsError) as e:
        print(str(e) if isinstance(e, Refused) else "같은 이름의 파일이 이미 있습니다.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

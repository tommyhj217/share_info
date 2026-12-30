"""서버 관리 명령: python -m history_server serve | add | invite | disable | enable | people | manage | backup | backups | scrub | wiki | usage | trail"""
from __future__ import annotations

import argparse
import getpass
import logging
import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from . import azure, people, usage, wiki
from .backup import KST, Daily, copy, ours
from .store import Refused, Store, log, name_key

TEXTS = {"people": ("name", "name_key"), "tokens": ("label",), "projects": ("name",), "sessions": ("title", "commits", "files", "checks"), "items": ("topic", "text", "why", "files"), "past": ("text", "why"), "wikis": ("body",)}


def _scrub(db: sqlite3.Connection, value: str) -> int:
    return sum(db.execute(f"UPDATE {t} SET {c}=replace({c},?,'[가림:지움]') WHERE instr({c},?)", (v, v)).rowcount for t, cols in TEXTS.items() for c in cols for v in dict.fromkeys((value, name_key(value))))


def scrub(store: Store, value: str) -> tuple[int, int]:
    """가리지 못하고 저장된 값을 자동 백업까지 모두 지운다."""
    if len(value.strip()) < 4:
        raise Refused("4자 이상 적어 주세요.")
    with store.write() as db:
        if n := _scrub(db, value):
            log(db, None, "남은 값 가림", f"{n}칸")
    db = store.open()
    try:
        db.execute("VACUUM")
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        db.close()
    files = 0
    for p in ours(store):                                      # 백업은 복사본에서 지우고 확인한 뒤 바꿔 넣는다
        db = sqlite3.connect(":memory:", isolation_level=None)
        try:
            src = sqlite3.connect(p)
            src.backup(db)
            src.close()
            if _scrub(db, value):
                db.execute("VACUUM")
                was = p.stat()
                copy(db, p.parent, p.name)
                os.utime(p, (was.st_atime, was.st_mtime))
                files += 1
        finally:
            db.close()
    return n, files


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="history_server", description="코딩 에이전트와 한 일을 모으고 나누는 서버")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("serve", help="서버 켜기")
    sub.add_parser("health", help="이 컴퓨터의 서버가 살아 있는지 (도커가 부름)")
    for c, h in (("add", "사람을 넣고 초대 링크 만들기"), ("invite", "초대 링크 다시 만들기 (비밀번호를 잊었을 때)"), ("disable", "그 사람의 토큰과 로그인을 바로 막기"), ("enable", "다시 켜기")):
        sub.add_parser(c, help=h).add_argument("name")
    sub.add_parser("people", help="사람 목록")
    m = sub.add_parser("manage", help="프로젝트를 관리할 사람 정하기 (관리하던 사람이 나갔을 때)")
    m.add_argument("name")
    m.add_argument("project", help="P-번호 (프로젝트 화면의 주소에 있음)")
    sub.add_parser("backup", help="백업 파일 만들기").add_argument("file", type=Path)
    sub.add_parser("backups", help="자동 백업 목록")
    sub.add_parser("scrub", help="가리지 못하고 저장된 값을 자동 백업까지 모두 지우기 (값은 물어봄)")
    sub.add_parser("wiki", help="Azure 설정이 맞는지 지어낸 요점으로 한 번 불러 보기 (저장하지 않음)")
    sub.add_parser("usage", help="AI 토큰을 얼마나 썼는지")
    tr = sub.add_parser("trail", help="누가 언제 무엇을 했는지 (번호만, 글은 없음)")
    tr.add_argument("--days", type=int, default=30, help="며칠 전부터 (기본 30)")
    a = p.parse_args(argv)
    host, port = os.environ.get("TK_HOST", "127.0.0.1"), int(os.environ.get("TK_PORT", "8080"))
    base = os.environ.get("TK_BASE_URL", f"http://127.0.0.1:{port}").rstrip("/")
    keep = os.environ.get("TK_BACKUP_KEEP", "7")
    cert, key = os.environ.get("TK_TLS_CERT", ""), os.environ.get("TK_TLS_KEY", "")
    if a.cmd == "health":
        import ssl
        import urllib.request
        here = ssl._create_unverified_context()                # 바로 이 컴퓨터에 묻는 것이라 인증서의 이름은 보지 않는다
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=here))
        try:
            return 0 if opener.open(f"{'https' if cert else 'http'}://127.0.0.1:{port}/healthz", timeout=4).status == 200 else 1
        except OSError:
            return 1
    try:
        if not keep.isdigit() or not 1 <= int(keep) <= 90:
            raise Refused("TK_BACKUP_KEEP 은 1부터 90 사이의 수로 적어 주세요.")
        if bool(cert) != bool(key) or cert and not base.startswith("https://"):
            raise Refused("HTTPS 로 켜려면 TK_TLS_CERT 와 TK_TLS_KEY 를 함께 적고, TK_BASE_URL 도 https:// 로 바꿔 주세요.")
        store = Store(Path(os.environ.get("TK_DATA", "data")), Path(d) if (d := os.environ.get("TK_BACKUP_DIR")) else None)
        if a.cmd == "serve":
            import uvicorn

            from .app import create
            logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
            if note := people.alone_only(store, base):
                logging.getLogger("history_server").warning(note)
            if note := azure.problem():
                logging.getLogger("history_server").warning(note)
            usage.number("TK_AI_DAILY_TOKENS", 0)
            # 주소에 초대 값과 찾은 낱말이 들어가므로 접속 기록은 남기지 않는다
            uvicorn.run(create(store, base, port, Daily(store, int(keep)), wiki.Writer(store)), host=host, port=port, workers=1, access_log=False, server_header=False,
                        ssl_certfile=cert or None, ssl_keyfile=key or None, timeout_graceful_shutdown=8)       # 도커가 끊기(10초) 전에 스스로 닫는다
        elif a.cmd in ("add", "invite"):
            secret = people.add(store, a.name) if a.cmd == "add" else people.invite(store, a.name)
            print(f"{a.name} 님에게만 전해 주세요. 한 번만 쓸 수 있고 24시간 뒤에 끝납니다.\n{base}/join/{secret}")
        elif a.cmd in ("disable", "enable"):
            people.switch(store, a.name, a.cmd == "enable")
            print("켰습니다." if a.cmd == "enable" else "껐습니다. 토큰과 로그인이 바로 막힙니다.")
        elif a.cmd == "people":
            for m in people.listing(store):
                print(f"{m['name']}\t{'켜짐' if m['active'] else '꺼짐'}\t{'비밀번호 있음' if m['joined'] else '초대 중'}\t토큰 {m['tokens']}개")
        elif a.cmd == "manage":
            n = a.project.upper().removeprefix("P-")
            people.appoint(store, a.name, int(n) if n.isdigit() else 0)
            print("정했습니다.")
        elif a.cmd == "backup":                                # 서버가 도는 동안에도 안전한 복사본
            if a.file.exists():
                raise Refused("같은 이름의 파일이 이미 있습니다.")
            src = store.open()
            try:
                copy(src, a.file.parent, a.file.name)
            finally:
                src.close()
            print(f"백업했습니다: {a.file}")
        elif a.cmd == "backups":
            for f in ours(store):
                print(f"{f}\t{datetime.fromtimestamp(f.stat().st_mtime, KST):%Y-%m-%d %H:%M}\t{f.stat().st_size // 1024}KB")
            if not ours(store):
                raise Refused("자동 백업이 아직 없습니다. 서버가 켜져 있는지, 웹 화면에 실패 알림이 있는지 보세요.")
        elif a.cmd in ("wiki", "usage"):
            print(wiki.try_once(store) if a.cmd == "wiki" else usage.text(store))
        elif a.cmd == "trail":
            if not 1 <= a.days <= 3650:
                raise Refused("--days 는 1부터 3650 사이의 수로 적어 주세요.")
            for when, who, what, ref in people.trail(store, a.days):
                print(f"{datetime.fromisoformat(when).astimezone(KST):%Y-%m-%d %H:%M}\t{who}\t{what}\t{ref}")
        elif a.cmd == "scrub":
            value = getpass.getpass("지울 값(화면에 보이지 않음): ") if sys.stdin.isatty() else sys.stdin.readline().rstrip("\n")
            n, files = scrub(store, value)
            print(f"{n}칸에서 지웠습니다. 자동 백업 {files}개에서도 지웠습니다. 다른 곳에 복사해 둔 백업에는 남아 있으니 직접 지우세요." if n or files else "저장된 글에서 찾지 못했습니다.")
    except Refused as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

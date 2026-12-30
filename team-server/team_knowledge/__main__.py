"""서버 관리 명령: python -m team_knowledge serve | add | invite | disable | enable | people | manage | backup | usage | scrub | samples"""
from __future__ import annotations

import argparse
import getpass
import logging
import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from . import access, knowledge, members, usage
from .backup import AUTO, KST, Daily, copy, ours
from .store import Refused, Store, log, name_key


def backup(store: Store, to: Path) -> None:
    """서버가 도는 동안에도 안전한 복사본을 만든다."""
    if to.exists():
        raise FileExistsError
    src = store.open()
    try:
        copy(src, to.parent, to.name)
    finally:
        src.close()


def _scrub(db: sqlite3.Connection, value: str) -> int:
    n = 0
    triggers = db.execute("SELECT name, sql FROM sqlite_master WHERE type='trigger'").fetchall()
    for name, _ in triggers:
        db.execute(f"DROP TRIGGER {name}")
    for table in ("spaces", "entries", "revisions", "handovers", "changes", "tokens", "imports", "records", "decisions", "wordings", "reasons", "task_texts", "reports", "memos", "evidence", "works", "notes", "proofs", "sends"):
        for _, c, kind, *_ in db.execute(f"PRAGMA table_info({table})").fetchall():
            if kind != "TEXT" or c in ("hash", "kind", "status", "scope", "before", "after", "session", "what_by", "why_by", "state", "origin", "via", "key"):
                continue
            for v in dict.fromkeys((value, name_key(value))):
                n += db.execute(f"UPDATE {table} SET {c}=replace({c},?,'[가림:지움]') WHERE instr({c},?)", (v, v)).rowcount
    for _, sql in triggers:
        db.execute(sql)
    return n


def scrub(store: Store, value: str) -> tuple[int, int]:
    """가리지 못하고 저장된 값을 지난 판과 기록, 자동 백업까지 모두 지운다. 더하기만 하는 기록의 단 하나뿐인 예외."""
    if len(value.strip()) < 4:
        raise Refused("4자 이상 적어 주세요.")
    with store.write() as db:
        if n := _scrub(db, value):
            log(db, members.SERVER, "scrub", "server", 0, note=f"{n}칸")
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
                when = p.stat()
                copy(db, p.parent, p.name)
                os.utime(p, (when.st_atime, when.st_mtime))
                files += 1
        finally:
            db.close()
    return n, files


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="team_knowledge", description="팀 지식 공유 MCP 서버")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("serve", help="서버 켜기")
    sub.add_parser("health", help="이 컴퓨터의 서버가 살아 있는지 (도커가 부름)")
    for c, h in (("add", "사람을 넣고 초대 링크 만들기"), ("invite", "초대 링크 다시 만들기 (비밀번호를 잊었을 때)"), ("disable", "그 사람의 토큰과 로그인을 바로 막기"), ("enable", "다시 켜기")):
        sub.add_parser(c, help=h).add_argument("name")
    sub.add_parser("people", help="사람 목록")
    m = sub.add_parser("manage", help="프로젝트를 관리할 사람 정하기 (관리하던 사람이 없을 때)")
    m.add_argument("name")
    m.add_argument("project", help="P-번호. 비우면 관리하는 사람이 없는 프로젝트를 보여 줌", nargs="?", default="")
    sub.add_parser("backup", help="백업 파일 만들기").add_argument("file", type=Path)
    sub.add_parser("backups", help="자동 백업 목록과 마지막으로 만든 때")
    sub.add_parser("usage", help="날마다 쓴 AI 토큰과 하루 한도")
    sub.add_parser("scrub", help="가리지 못하고 저장된 값을 기록과 자동 백업까지 모두 지우기 (값은 물어봄)")
    sub.add_parser("samples", help="정해 둔 FAKE 대화를 실제 모델에 보내 기대한 결정이 나오는지 보기 (저장하지 않음)").add_argument("words", nargs="*", help="이름에 이 낱말이 든 것만")
    a = p.parse_args(argv)
    if sys.version_info[:2] != (3, 13):
        print("파이썬 3.13 으로 실행해 주세요.", file=sys.stderr)
        return 1
    if why := usage.setting_problem():
        print(why, file=sys.stderr)
        return 1
    if a.cmd == "samples":
        from . import samples
        return samples.main(a.words)
    host, port = os.environ.get("TK_HOST", "127.0.0.1"), int(os.environ.get("TK_PORT", "8080"))
    base = os.environ.get("TK_BASE_URL", f"http://127.0.0.1:{port}").rstrip("/")
    keep = os.environ.get("TK_BACKUP_KEEP", "7")
    if not keep.isdigit() or not 1 <= int(keep) <= 90:
        print("TK_BACKUP_KEEP 은 1부터 90 사이의 수로 적어 주세요.", file=sys.stderr)
        return 1
    cert, tls_key = os.environ.get("TK_TLS_CERT", ""), os.environ.get("TK_TLS_KEY", "")
    if a.cmd == "health":
        import ssl
        import urllib.request
        here = ssl._create_unverified_context()                # 바로 이 컴퓨터에 묻는 것이라 인증서의 이름은 보지 않는다
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=here))
        try:
            return 0 if opener.open(f"{'https' if cert else 'http'}://127.0.0.1:{port}/healthz", timeout=4).status == 200 else 1
        except OSError:
            return 1
    if bool(cert) != bool(tls_key) or cert and not base.startswith("https://"):
        print("HTTPS 로 켜려면 TK_TLS_CERT 와 TK_TLS_KEY 를 함께 적고, TK_BASE_URL 도 https:// 로 바꿔 주세요.", file=sys.stderr)
        return 1
    store = Store(Path(os.environ.get("TK_DATA", "data")), Path(d) if (d := os.environ.get("TK_BACKUP_DIR")) else None)
    try:
        if a.cmd == "serve":
            import uvicorn

            from . import api, azure
            from .app import create
            logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
            logging.getLogger("mcp").setLevel(logging.ERROR)
            for note in (azure.problem() if usage.summaries() else "대화 요약은 꺼져 있습니다 (TK_AI_SUMMARY). 에이전트가 MCP 로 적은 것만 모입니다.", api.alone_only(store, base), "" if usage.limit() or not usage.summaries() else "AI 하루 한도가 꺼져 있습니다 (TK_AI_DAILY_TOKENS=0)."):
                if note:
                    logging.getLogger("team_knowledge").warning(note)
            # 주소에 초대 값과 찾은 낱말이 들어가므로 접속 기록은 남기지 않는다
            uvicorn.run(create(store, base, port, Daily(store, int(keep))), host=host, port=port, workers=1, access_log=False, server_header=False,
                        ssl_certfile=cert or None, ssl_keyfile=tls_key or None, timeout_graceful_shutdown=8)       # 브라우저가 연결을 붙들고 있어도 도커가 끊기(10초) 전에 스스로 닫는다
        elif a.cmd in ("add", "invite"):
            secret = members.add(store, a.name) if a.cmd == "add" else members.invite(store, a.name)
            print(f"{a.name} 님에게만 전해 주세요. 한 번만 쓸 수 있고 24시간 뒤에 끝납니다.\n{base}/join/{secret}")
        elif a.cmd in ("disable", "enable"):
            members.switch(store, a.name, a.cmd == "enable")
            print("켰습니다." if a.cmd == "enable" else "껐습니다. 토큰과 로그인이 바로 막힙니다.")
        elif a.cmd == "people":
            for m in members.people(store):
                print(f"{m['name']}\t{'켜짐' if m['active'] else '꺼짐'}\t{'비밀번호 있음' if m['joined'] else '초대 중'}\t토큰 {m['tokens']}개")
        elif a.cmd == "manage":
            if not a.project:
                with store.read() as db:
                    lost = [f"P-{r['id']}\t{r['name']}" for r in db.execute("SELECT s.id, s.name FROM spaces s WHERE s.kind='project' AND NOT EXISTS(SELECT 1 FROM access x JOIN members m ON m.id=x.member WHERE x.space=s.id AND x.role='manage' AND m.active=1) ORDER BY s.id")]
                print("\n".join(["관리하는 사람이 없는 프로젝트:", *lost, f"정하려면: manage {a.name} P-번호"]) if lost else "관리하는 사람이 없는 프로젝트는 없습니다.")
            else:
                print(access.appoint(store, a.name, knowledge.ref(a.project, "P")))
        elif a.cmd == "backup":
            backup(store, a.file)
            print(f"백업했습니다: {a.file}")
        elif a.cmd == "backups":
            for f in ours(store):
                print(f"{f}\t{datetime.fromtimestamp(f.stat().st_mtime, KST):%Y-%m-%d %H:%M}\t{f.stat().st_size // 1024}KB")
            if not ours(store, AUTO):
                print("자동 백업이 아직 없습니다. 서버가 켜져 있는지, 웹 화면에 실패 알림이 있는지 보세요.", file=sys.stderr)
                return 1
        elif a.cmd == "usage":
            print(usage.text(store))
        elif a.cmd == "scrub":
            value = getpass.getpass("지울 값(화면에 보이지 않음): ") if sys.stdin.isatty() else sys.stdin.readline().rstrip("\n")
            n, files = scrub(store, value)
            print(f"{n}칸에서 지웠습니다. 자동 백업 {files}개에서도 지웠습니다. 다른 곳에 따로 복사해 둔 백업에는 남아 있으니 직접 지우세요." if n or files else "저장된 글에서 찾지 못했습니다.")
    except (Refused, FileExistsError) as e:
        print(str(e) if isinstance(e, Refused) else "같은 이름의 파일이 이미 있습니다.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

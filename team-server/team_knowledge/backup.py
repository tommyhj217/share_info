"""백업. 서버가 하루 한 번 스스로 만들고, 정한 수만 남긴다.

파일을 그냥 복사하면 최근 변경이 빠질 수 있어 SQLite 의 백업 기능을 쓴다. 다 쓴 뒤 열어서 확인하고 이름을 바꾸므로,
제 이름(auto-날짜.sqlite)으로 있는 파일은 언제나 끝까지 확인한 것이다.
"""
from __future__ import annotations

import logging
import os
import re
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .store import Refused, Store

KST = timezone(timedelta(hours=9))
AUTO = re.compile(r"auto-\d{4}-\d{2}-\d{2}\.sqlite")
OURS = re.compile(r"(?:auto-\d{4}-\d{2}-\d{2}|before-v\d+-\d{8}-\d{6})\.sqlite")
log = logging.getLogger("team_knowledge")


def copy(src: sqlite3.Connection, folder: Path, name: str) -> Path:
    """folder/name 으로 확인까지 마친 복사본을 만든다. 실패하면 그 이름의 파일은 생기지 않고, 있던 파일은 그대로다."""
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    part = folder / f".{name}.{os.getpid()}.part"
    try:
        os.close(os.open(part, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600))
        dst = sqlite3.connect(part)
        try:
            src.backup(dst)
            dst.execute("PRAGMA journal_mode=DELETE")
            check(dst)
        finally:
            dst.close()
        with part.open("rb+") as f:
            os.fsync(f.fileno())
        os.replace(part, folder / name)
    finally:
        part.unlink(missing_ok=True)
    return folder / name


def check(db: sqlite3.Connection) -> None:
    if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or db.execute("PRAGMA foreign_key_check").fetchone():
        raise Refused("백업을 확인하지 못했습니다. 저장 파일이 상했을 수 있습니다.")
    db.execute("SELECT count(*) FROM changes").fetchone()


def ours(store: Store, only: re.Pattern[str] = OURS) -> list[Path]:
    return sorted(p for p in store.backups.glob("*.sqlite") if only.fullmatch(p.name)) if store.backups.is_dir() else []


class Daily:
    """날짜(한국 시각)가 바뀌면 그날 것을 하나 만든다. 서버가 꺼져 있었으면 켜질 때 만든다. 실패하면 10분마다 다시 한다."""

    def __init__(self, store: Store, keep: int, every: float = 600) -> None:
        self.store, self.keep, self.every = store, keep, every
        self.error, self.stop = "", threading.Event()

    def once(self) -> None:
        name = f"auto-{datetime.now(KST):%Y-%m-%d}.sqlite"
        try:
            if not (self.store.backups / name).exists():
                db = self.store.open()
                try:
                    copy(db, self.store.backups, name)
                finally:
                    db.close()
                log.info("daily backup done: %s", name)
            for old in ours(self.store, AUTO)[:-self.keep]:
                old.unlink()
            self.error = ""
        except (OSError, sqlite3.Error, Refused) as e:
            self.error = str(e) if isinstance(e, Refused) else "백업 폴더에 쓸 수 없습니다" if isinstance(e, PermissionError) else f"{type(e).__name__}: {getattr(e, 'strerror', None) or '저장 파일을 읽거나 쓰지 못함'}"
            log.error("daily backup failed: %s", self.error)

    def run(self) -> None:
        while True:
            self.once()
            if self.stop.wait(self.every):
                return

    def status(self) -> dict[str, Any]:
        """화면에 보일 것. 마지막 성공은 실제로 남아 있는 파일로 말한다."""
        files = ours(self.store, AUTO)
        last = files[-1].stat().st_mtime if files else 0.0
        late = time.time() - last > 36 * 3600
        problem = self.error or ("하루 넘게 새 백업이 없습니다" if late else "")
        return {"last": datetime.fromtimestamp(last, KST).isoformat() if files else "", "count": len(files), "problem": problem}

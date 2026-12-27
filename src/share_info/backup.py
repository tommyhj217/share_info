"""기록을 파일 하나로 옮기기. 이 컴퓨터 밖으로 보내는 것은 사람이 한다.

작업·이력·지식만 넣는다. Azure 키가 든 .env 는 넣지 않는다. 받을 때는 이미 있는 프로젝트를 덮어쓰지 않는다.
"""
from __future__ import annotations

import json
import re
import shutil
import sqlite3
import tempfile
import zipfile
from pathlib import Path

from .store import SCHEMA_VERSION, Refused, home, prepare_home

_NAME = re.compile(r"(projects/[\w가-힣.\-]{1,80}|shared)/(store\.sqlite|project\.json)")
_MAX = 2_000_000_000


def save(out: Path) -> str:
    if out.exists():
        raise Refused(f"{out} 이 이미 있습니다. 다른 이름을 적어 주세요.")
    found = sorted(p for p in [*home().glob("projects/*/project.json"), *home().glob("projects/*/store.sqlite"), home() / "shared" / "store.sqlite"] if p.is_file())
    if not found:
        raise Refused("백업할 기록이 없습니다.")
    with tempfile.TemporaryDirectory(prefix="share-info-") as tmp:
        with zipfile.ZipFile(Path(tmp) / "b.zip", "w", zipfile.ZIP_DEFLATED) as z:
            for p in found:
                name = p.relative_to(home()).as_posix()
                if p.suffix == ".sqlite":                        # 다른 도구가 쓰는 중이어도 온전한 한 시점을 뜬다
                    src, dst = sqlite3.connect(p, timeout=10), sqlite3.connect(Path(tmp) / "one.sqlite")
                    with dst:
                        src.backup(dst)
                    dst.close()
                    src.close()
                    z.write(Path(tmp) / "one.sqlite", name)
                    (Path(tmp) / "one.sqlite").unlink()
                else:
                    z.write(p, name)
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(Path(tmp) / "b.zip", out)
    out.chmod(0o600)
    n = sum(p.name == "project.json" for p in found)
    return f"프로젝트 {n}개의 기록을 {out} 에 담았습니다. 받은 요청과 작업 글이 들어 있으니 두는 곳을 가려 주세요. 되살리기: share-info restore {out.name}"


def _sound(db: Path) -> None:
    c = sqlite3.connect(db)
    try:
        ok, v = c.execute("PRAGMA integrity_check").fetchone()[0], c.execute("PRAGMA user_version").fetchone()[0]
    except sqlite3.DatabaseError as ex:
        raise Refused(f"백업 속 기록이 깨져 있습니다 ({ex}). 아무것도 바꾸지 않았습니다.") from ex
    finally:
        c.close()                                            # 윈도우는 열어 둔 파일을 지우지 못한다
    if ok != "ok" or not 1 <= v <= SCHEMA_VERSION:
        raise Refused(f"백업 속 기록을 읽을 수 없습니다 (상태 {ok}, 형식 {v}). 아무것도 바꾸지 않았습니다.")


def load(src: Path) -> str:
    """모두 확인한 뒤에 옮긴다. 이미 있는 것은 그대로 둔다."""
    with tempfile.TemporaryDirectory(prefix="share-info-") as t:
        tmp = Path(t)
        try:
            with zipfile.ZipFile(src) as z:
                infos = z.infolist()
                if not infos or any(not _NAME.fullmatch(i.filename) or ".." in i.filename for i in infos) or sum(i.file_size for i in infos) > _MAX:
                    raise Refused("share-info 가 만든 백업이 아닙니다.")
                for i in infos:
                    p = tmp / i.filename
                    p.parent.mkdir(parents=True, exist_ok=True)
                    with z.open(i) as a, open(p, "wb") as b:
                        shutil.copyfileobj(a, b)
        except (OSError, zipfile.BadZipFile) as ex:
            raise Refused(f"백업을 읽지 못했습니다 ({type(ex).__name__}).") from ex
        for p in tmp.rglob("store.sqlite"):
            _sound(p)
        for p in tmp.rglob("project.json"):
            try:
                assert isinstance(json.loads(p.read_text(encoding="utf-8")), dict)
            except (ValueError, AssertionError) as ex:
                raise Refused("백업 속 프로젝트 정보를 읽을 수 없습니다. 아무것도 바꾸지 않았습니다.") from ex
        h, new, kept = prepare_home(), [], []
        for d in sorted([*tmp.glob("projects/*"), *tmp.glob("shared")]):
            to = h / d.relative_to(tmp)
            if to.exists():
                kept.append(d.name)
                continue
            shutil.copytree(d, to)
            new.append(d.name)
    return (f"되살린 것 {len(new)}개: {', '.join(new) or '없음'}." + (f"\n이미 있어 그대로 둔 것 {len(kept)}개: {', '.join(kept)}." if kept else "")
            + "\n다른 컴퓨터라면 각 저장소에서 `share-info init` 을 한 번 실행해 주세요.")

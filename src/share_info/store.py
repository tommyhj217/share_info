"""어디에 무엇을 두는가.

    ~/.share-info/                       (SHARE_INFO_HOME 으로 바꿀 수 있다. 코드 저장소 밖)
      projects/<이름-지문>/project.json   어느 저장소인지
      projects/<이름-지문>/store.sqlite   그 프로젝트의 작업·이력·지식
      shared/store.sqlite                사람이 '나누기' 로 정한 지식만
      bin/share-info                     SSH 로 접속해 명령만 돌릴 때 찾는 실행 파일 (pi 가 PC 에서 서버의 기록을 쓸 때)
      pi.json, pi-waiting/               PC 쪽: 어느 폴더가 어느 서버의 것인지, 아직 보내지 못한 기록
      server.json                        팀 서버 주소와 토큰 (연결했을 때만. 백업에 넣지 않는다)

프로젝트마다 파일을 따로 둔다. 조건 하나를 빠뜨려 다른 프로젝트의 글이 섞이는 일이 생기지 않게 하려는 것이다.
`share-info init` 을 한 저장소에서만 기록하고, 등록하지 않은 폴더에서는 아무것도 하지 않는다.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import secrets as _rand
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

SCHEMA_VERSION = 6
DEFAULTS = {"nudge": True, "nudge_edits": 3, "retention_days": 90, "guard": []}      # guard: 바뀌면 사람이 볼 파일로 사람이 더 정한 것
SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, tool TEXT, branch TEXT, started TEXT, last TEXT, last_kind TEXT,
  ended INTEGER DEFAULT 0, private INTEGER DEFAULT 0, error INTEGER DEFAULT 0, transcript TEXT, task INTEGER,
  sent INTEGER DEFAULT 0, tries INTEGER DEFAULT 0, due TEXT, problem TEXT, stuck INTEGER DEFAULT 0, stuck_at INTEGER DEFAULT 0, stuck_since TEXT, gave_up INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS events(n INTEGER PRIMARY KEY, t TEXT NOT NULL, session TEXT, task INTEGER, kind TEXT NOT NULL, data TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ev_session ON events(session, n);
CREATE INDEX IF NOT EXISTS ev_task ON events(task, n);
CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY, title TEXT NOT NULL, goal TEXT, by TEXT, created TEXT, after TEXT DEFAULT '',
  holder TEXT, session TEXT, tool TEXT, active TEXT, base_commit TEXT, base_tests TEXT,
  claimed_done TEXT, blocked TEXT, closed TEXT, closed_by TEXT, closed_note TEXT, dropped INTEGER DEFAULT 0, origin TEXT,
  draft INTEGER DEFAULT 0, priority INTEGER DEFAULT 2, area TEXT DEFAULT '', common INTEGER, common_open TEXT, share INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS criteria(id INTEGER PRIMARY KEY, task INTEGER NOT NULL, text TEXT NOT NULL, chk TEXT, by TEXT, person_ok TEXT);
CREATE TABLE IF NOT EXISTS checks(name TEXT PRIMARY KEY, command TEXT NOT NULL, state TEXT NOT NULL, by TEXT, t TEXT, timeout INTEGER DEFAULT 900);
CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY, t TEXT, chk TEXT, command TEXT, result TEXT, why TEXT, exit INTEGER, secs REAL,
  passed INTEGER, code TEXT, commit_id TEXT, tail TEXT);
CREATE TABLE IF NOT EXISTS notes(id INTEGER PRIMARY KEY, t TEXT, task INTEGER, session TEXT, tool TEXT, by TEXT, kind TEXT, text TEXT, files TEXT DEFAULT '{}');
CREATE TABLE IF NOT EXISTS knowledge(id INTEGER PRIMARY KEY, t TEXT, topic TEXT, text TEXT, kind TEXT, source TEXT, files TEXT DEFAULT '{}',
  by TEXT, tool TEXT, state TEXT, replaces INTEGER, targets TEXT DEFAULT '', origin TEXT DEFAULT '', decided TEXT);
CREATE TABLE IF NOT EXISTS team(id TEXT PRIMARY KEY, pos INTEGER, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS quotes(decision TEXT NOT NULL, part TEXT NOT NULL, t TEXT, text TEXT NOT NULL, PRIMARY KEY(decision, part));
CREATE TABLE IF NOT EXISTS outbox(id INTEGER PRIMARY KEY, t TEXT NOT NULL, url TEXT NOT NULL, path TEXT NOT NULL, body TEXT NOT NULL, tries INTEGER DEFAULT 0, due TEXT, problem TEXT,
  kind TEXT DEFAULT 'evidence', task INTEGER, session TEXT, note INTEGER, held INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS undone(note INTEGER PRIMARY KEY, t TEXT NOT NULL);
CREATE VIEW IF NOT EXISTS live_notes AS SELECT * FROM notes WHERE id NOT IN (SELECT note FROM undone);
CREATE TRIGGER IF NOT EXISTS runs_keep BEFORE UPDATE ON runs BEGIN SELECT RAISE(ABORT, '확인 기록은 고칠 수 없습니다'); END;
CREATE TRIGGER IF NOT EXISTS runs_keep2 BEFORE DELETE ON runs BEGIN SELECT RAISE(ABORT, '확인 기록은 지울 수 없습니다'); END;
CREATE TRIGGER IF NOT EXISTS notes_keep BEFORE UPDATE ON notes BEGIN SELECT RAISE(ABORT, '작업 기록은 고칠 수 없습니다'); END;
CREATE TRIGGER IF NOT EXISTS notes_keep2 BEFORE DELETE ON notes BEGIN SELECT RAISE(ABORT, '작업 기록은 지울 수 없습니다'); END;
CREATE TRIGGER IF NOT EXISTS events_keep BEFORE UPDATE ON events WHEN OLD.task IS NOT NULL OR NEW.data<>OLD.data OR NEW.t<>OLD.t OR NEW.kind<>OLD.kind OR NEW.session IS NOT OLD.session
  BEGIN SELECT RAISE(ABORT, '이력은 고칠 수 없습니다'); END;
"""
# 옛 형식의 표에 없던 칸
ADDED = {"tasks": {"draft": "INTEGER DEFAULT 0", "priority": "INTEGER DEFAULT 2", "area": "TEXT DEFAULT ''", "common": "INTEGER", "common_open": "TEXT", "share": "INTEGER DEFAULT 0"},
         "outbox": {"kind": "TEXT DEFAULT 'evidence'", "task": "INTEGER", "session": "TEXT", "note": "INTEGER", "held": "INTEGER DEFAULT 0"},
         "sessions": {"sent": "INTEGER DEFAULT 0", "tries": "INTEGER DEFAULT 0", "due": "TEXT", "problem": "TEXT", "stuck": "INTEGER DEFAULT 0", "stuck_at": "INTEGER DEFAULT 0", "stuck_since": "TEXT", "gave_up": "INTEGER DEFAULT 0"}}


class Refused(Exception):
    """사용자·에이전트에게 그대로 보여 줄 이유."""


# ---- 시각
def now() -> str:
    """늘 UTC. 글자 그대로 앞뒤를 견줄 수 있다."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def ago(**kw: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(**kw)).isoformat(timespec="milliseconds")


def short_time(s: str | None) -> str:
    try:
        return datetime.fromisoformat(str(s)).astimezone().strftime("%m-%d %H:%M")
    except ValueError:
        return "시각 모름"


# ---- 파일
def home() -> Path:
    return Path(os.environ.get("SHARE_INFO_HOME") or Path.home() / ".share-info")


def slug(text: str, n: int = 40) -> str:
    return re.sub(r"[^\w가-힣]+", "-", text.strip().lower()).strip("-")[:n].strip("-") or "project"


def write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{_rand.token_hex(4)}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def file_hash(path: Path) -> str:
    """줄바꿈만 다른 파일은 같은 것으로 본다."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def prepare_home() -> Path:
    h = home()
    h.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        os.chmod(h, 0o700)
    # 실수로 저장소 안에 두더라도 커밋되지 않게 한다
    if not (h / ".gitignore").exists():
        write_atomic(h / ".gitignore", "*\n")
    return h


def cli_name() -> str:
    """에이전트에게 알려 줄 명령. PATH 에 없으면 지금 파이썬으로 부른다."""
    if shutil.which("share-info"):
        return "share-info"
    exe = Path(sys.executable).as_posix()
    return (f'"{exe}"' if " " in exe else exe) + " -m share_info"


# ---- 저장소 파일 하나
class Space:
    def __init__(self, folder: Path):
        self.folder = folder
        self._db: sqlite3.Connection | None = None

    @property
    def db(self) -> sqlite3.Connection:
        if self._db is None:
            prepare_home()
            self.folder.mkdir(parents=True, exist_ok=True)
            p = self.folder / "store.sqlite"
            db = sqlite3.connect(p, timeout=10, isolation_level=None, check_same_thread=False)
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA journal_mode=WAL")
            v = db.execute("PRAGMA user_version").fetchone()[0]
            if v > SCHEMA_VERSION:
                db.close()
                raise Refused(f"이 기록은 더 새로운 share-info 가 만든 것입니다 (형식 {v}). 도구를 새 판으로 올려 주세요.")
            if v < SCHEMA_VERSION:
                db.executescript(SCHEMA)
                db.execute("BEGIN IMMEDIATE")                        # 두 도구가 함께 올려도 한 번만
                for table, cols in ADDED.items():
                    have = {r["name"] for r in db.execute(f"PRAGMA table_info({table})")}
                    for name, kind in cols.items():
                        if name not in have:
                            db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
                db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
                db.execute("COMMIT")
            if os.name != "nt":
                os.chmod(p, 0o600)
            self._db = db
        return self._db

    @contextlib.contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        """여러 도구가 함께 쓰므로 먼저 쓰기 잠금을 잡고 읽고 고친다. 이미 잡은 안에서 부르면 바깥과 함께 되거나 함께 물린다."""
        if self.db.in_transaction:
            yield self.db
            return
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield self.db
            self.db.execute("COMMIT")
        except BaseException:
            if self.db.in_transaction:                                   # 디스크가 차면 스스로 물리기도 한다
                self.db.execute("ROLLBACK")
            raise

    def all(self, sql: str, *a: Any) -> list[sqlite3.Row]:
        return self.db.execute(sql, a).fetchall()

    def one(self, sql: str, *a: Any) -> sqlite3.Row | None:
        return self.db.execute(sql, a).fetchone()

    def add(self, table: str, **v: Any) -> int:
        cur = self.db.execute(f"INSERT INTO {table}({','.join(v)}) VALUES({','.join('?' * len(v))})", tuple(v.values()))
        return int(cur.lastrowid or 0)

    def log(self, kind: str, data: dict[str, Any], session: str | None = None, task: int | None = None, t: str | None = None) -> None:
        self.add("events", t=t or now(), session=session, task=task, kind=kind, data=json.dumps(data, ensure_ascii=False))


def shared() -> Space:
    return Space(home() / "shared")


# ---- 프로젝트
class Project(Space):
    def __init__(self, folder: Path, info: dict[str, Any], root: Path):
        super().__init__(folder)
        self.id, self.info, self.root = folder.name, info, root
        self.name = info.get("name") or folder.name

    # 찾기
    @classmethod
    def open(cls, cwd: str | Path | None = None) -> "Project | None":
        """등록한 프로젝트만 연다. 어느 것인지 모르면 짐작하지 않고 None."""
        root = repo_root(cwd)
        if root is None:
            return None
        base, remote = str(common_dir(root)), remote_of(root)
        known = registry()
        for d, i in known:                                              # 같은 원격이라도 따로 두기로 한 것
            if i.get("separate") and i.get("base") == base and _same(root, d, i):
                return cls(d, _born(d, i, root), root)
        plain = [(d, i) for d, i in known if not i.get("separate")]
        for d, i in plain:
            if remote and i.get("remote") == remote:
                return cls(d, i, root)
        for d, i in plain:
            if i.get("base") == base and (not remote or not i.get("remote")) and _same(root, d, i):
                if remote:                                              # 원격이 나중에 생겼다
                    i = {**i, "remote": remote}
                    write_atomic(d / "project.json", json.dumps(i, ensure_ascii=False))
                return cls(d, _born(d, i, root), root)
        return None

    @classmethod
    def register(cls, cwd: str | Path | None = None, separate: bool = False) -> "Project":
        root = repo_root(cwd)
        if root is None:
            raise Refused("깃 저장소 안에서 실행해 주세요. 어느 프로젝트인지 저장소로 가립니다.")
        got = cls.open(root)
        if got and (not separate or got.info.get("separate")):
            if not Path(str(got.info.get("root"))).is_dir():             # 다른 컴퓨터에서 옮겨 온 기록
                got.info = {**got.info, "root": str(root), "base": str(common_dir(root))}
                write_atomic(got.folder / "project.json", json.dumps(got.info, ensure_ascii=False))
            return got
        common, remote = common_dir(root), remote_of(root)
        name = common.parent.name if common.name == ".git" else common.name
        key = str(common) if separate or not remote else remote
        folder = prepare_home() / "projects" / f"{slug(name)}-{hashlib.sha256(key.encode()).hexdigest()[:10]}"
        if (folder / "project.json").exists():                           # 같은 자리에 전혀 다른 저장소가 새로 생겼다. 옛 기록에 이어 쓰지 않는다
            folder = folder.with_name(f"{folder.name}-{_rand.token_hex(3)}")
        info = {"name": name, "base": str(common), "remote": remote, "root": str(root), "separate": separate, "created": now()}
        write_atomic(folder / "project.json", json.dumps(info, ensure_ascii=False))
        return cls(folder, _born(folder, info, root), root)

    def seen(self) -> None:
        """세션을 열 때의 커밋. 첫 커밋을 고쳐 써서 옛것이 지워져도 같은 저장소인 줄 안다."""
        if "first" in self.info and (h := git(self.root, "rev-parse", "HEAD")):
            write_atomic(self.folder / "head", h)

    def config(self) -> dict[str, Any]:
        return {**DEFAULTS, **{k: v for k, v in (self.info.get("config") or {}).items() if k in DEFAULTS}}

    def configure(self, **kw: Any) -> None:
        self.info = {**self.info, "config": {**(self.info.get("config") or {}), **kw}}
        write_atomic(self.folder / "project.json", json.dumps(self.info, ensure_ascii=False))

    # 깃
    def git(self, *args: str, timeout: float = 8, env: dict[str, str] | None = None) -> str | None:
        return git(self.root, *args, timeout=timeout, env=env)

    def branch(self) -> str:
        return self.git("symbolic-ref", "--short", "-q", "HEAD") or ""

    def head(self) -> str:
        return self.git("rev-parse", "--short=10", "HEAD") or ""

    def purge(self) -> int:
        """보관 기간이 지난 세션 이력만 지운다. 작업·확인 기록·지식은 남긴다."""
        days = int(self.config()["retention_days"])
        if days <= 0:
            return 0
        old = ago(days=days)
        with self.tx() as db:
            n = db.execute("DELETE FROM events WHERE t < ?", (old,)).rowcount
            db.execute("DELETE FROM outbox WHERE t < ?", (old,))
            db.execute("DELETE FROM sessions WHERE last < ? AND id NOT IN (SELECT session FROM events WHERE session IS NOT NULL)", (old,))
        return n


def _same(root: Path, folder: Path, i: dict[str, Any]) -> bool:
    """폴더 주소로만 가리는 저장소가 정말 그 저장소인가. 지우고 다시 만들었거나, 홈을 함께 쓰는 다른 서버의 같은 경로일 수 있다."""
    if not i.get("first") or git(root, "cat-file", "-e", f"{i['first']}^{{commit}}") is not None:
        return True
    try:
        return git(root, "cat-file", "-e", f"{(folder / 'head').read_text(encoding='utf-8').strip()}^{{commit}}") is not None
    except OSError:
        return False


def _born(folder: Path, i: dict[str, Any], root: Path) -> dict[str, Any]:
    """폴더 주소로 가리는 프로젝트에 첫 커밋을 한 번 적어 둔다. 못 찾으면 빈 글로 두고 다시 찾지 않는다."""
    if "first" in i or (i.get("remote") and not i.get("separate")) or git(root, "rev-parse", "HEAD") is None:
        return i
    i = {**i, "first": (git(root, "rev-list", "--max-parents=0", "HEAD") or "").split("\n")[-1]}
    write_atomic(folder / "project.json", json.dumps(i, ensure_ascii=False))
    return i


def network_drive(path: Path) -> str:
    """이 폴더가 네트워크 드라이브면 그 종류 (리눅스에서만 안다)."""
    try:
        rows = [x.split() for x in Path("/proc/mounts").read_text(encoding="utf-8").splitlines()]
    except OSError:
        return ""
    at = path.resolve()
    best = max((r for r in rows if len(r) > 2 and at.is_relative_to(re.sub(r"\\(\d{3})", lambda m: chr(int(m[1], 8)), r[1]))), key=lambda r: len(r[1]), default=None)
    return best[2] if best and re.match(r"nfs|cifs|smb|fuse\.sshfs|afs|lustre|ceph|glusterfs|fuse\.gluster", best[2]) else ""


def registry() -> list[tuple[Path, dict[str, Any]]]:
    out = []
    for p in sorted((home() / "projects").glob("*/project.json")):
        try:
            i = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(i, dict):
            out.append((p.parent, i))
    return out


def unreadable() -> str:
    """프로젝트를 적은 파일을 읽지 못하면 그 까닭. 등록하지 않은 것과 가리려고."""
    for p in (home() / "projects").glob("*/project.json"):
        try:
            p.read_bytes()
        except OSError as ex:
            return str(ex)
    return ""


def projects() -> tuple[list[Project], list[str]]:
    """(등록한 프로젝트, 저장소 폴더를 찾을 수 없는 것의 이름)."""
    known = [(d, i) for d, i in registry() if i.get("root")]
    return [Project(d, i, Path(i["root"])) for d, i in known if Path(i["root"]).is_dir()], [str(i.get("name")) for _, i in known if not Path(i["root"]).is_dir()]


def git(cwd: Path, *args: str, timeout: float = 8, env: dict[str, str] | None = None) -> str | None:
    """실패하면 None. 빈 결과("")와 '모름' 을 섞지 않는다."""
    clean = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}       # 깃 훅 안에서 불려도 이 저장소만 본다
    try:
        r = subprocess.run(["git", "-c", "core.quotepath=off", "-c", "core.fsmonitor=false", *args], cwd=cwd, capture_output=True,
                           timeout=timeout, stdin=subprocess.DEVNULL, env={**clean, **(env or {})})
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.decode("utf-8", "replace").rstrip("\n") if r.returncode == 0 else None


def repo_root(cwd: str | Path | None = None) -> Path | None:
    start = Path(cwd or os.getcwd()).resolve()
    return next((p for p in (start, *start.parents) if (p / ".git").exists()), None)


def common_dir(root: Path) -> Path:
    """워크트리끼리 같은 프로젝트가 되게 원래 저장소의 git 폴더를 쓴다."""
    g = root / ".git"
    if g.is_dir():
        return g.resolve()
    got = git(root, "rev-parse", "--git-common-dir")
    return ((root / got).resolve() if got else g.resolve())


def remote_of(root: Path) -> str:
    """origin 주소에서 계정 정보·형식 차이를 뺀 것 (https 와 ssh 가 같은 저장소면 같은 값)."""
    u = git(root, "config", "--get", "remote.origin.url") or ""
    if not u:
        return ""
    m = re.match(r"(?:[a-z][a-z0-9+.\-]*://)?(?:[^@/]+@)?([^/:]+)(?::\d+)?[:/]+(.+)$", u, re.I)
    if not m or u.startswith(("/", ".")) or re.match(r"[a-z]:[\\/]", u, re.I):
        return ""                                                       # 폴더 주소는 폴더로 가린다
    return f"{m.group(1)}/{re.sub(r'(?:[.]git)?/*$', '', m.group(2))}".lower()

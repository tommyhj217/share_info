# 시험하는 서버 안에서만 도는 코드 (conftest.py 의 together). 사람이 웹에서 할 일을 대신해 둔다:
# 프로젝트가 생기면 그때 켜져 있는 팀원을 모두 '읽고 쓰기' 구성원으로 더하고, 할 일과 인계에 적은 이름의 프로젝트가 없으면 먼저 만든다.
from team_knowledge import access, tasks

_create, _named = access.create, access.named


def create(db, who, name):
    sid = _create(db, who, name)
    db.execute("INSERT OR IGNORE INTO access(space,member,role,by,changed) SELECT ?,id,'write',?,'2026-01-01T00:00:00+00:00' FROM members WHERE active=1", (sid, who.member))
    return sid


def named(db, who, name):
    if not access.find(db, who, name):
        create(db, who, name)
    return _named(db, who, name)


access.create, access.named = create, named
assert tasks.access is access

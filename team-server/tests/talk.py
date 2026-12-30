# 시험하는 서버 안에서만 도는 코드 (conftest.py). 대화 요약을 켠 서버에서, 새 프로젝트의 요약도 관리하는 사람이 켜 둔 것으로 한다.
# 꺼져 있는 처음 상태와 켜는 길은 test_summary_off.py 가 이 코드 없이 본다.
from team_knowledge import access

_made = access.create


def talk(db, who, name):
    sid = _made(db, who, name)
    db.execute("UPDATE spaces SET summary=1 WHERE id=?", (sid,))
    return sid


access.create = talk

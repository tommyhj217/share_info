"""실제 Azure 모델이 이유를 제대로 뽑는지 보는 곳. 켜 둔 서버에서 돌린다. 글은 모두 FAKE 이고 아무것도 저장하지 않는다.

    docker compose exec -T team-knowledge python - < tests/real_azure.py          (사례마다 모델을 한 번 부른다)

이 사례들은 tests/test_summarize.py 에서 정해 둔 답으로도 돈다. 그때는 답을 받은 뒤의 처리만 보는 것이고, 프롬프트의 효과는 여기서만 알 수 있다.
"""
import re
import sys

from team_knowledge import summarize

# (이름, 대화, 나와야 하는 결정: (결정에 든 낱말, 누가, 이유에 든 말, 이유는 누가))
CASES = [
    ("이유를 바로 뒤에", [("U", "저장은 json으로 하자.이유는 사람이 열어 보기 쉬워서")], [("json", "said", "열어 보기 쉬워서", "said")]),
    ("이유를 먼저", [("U", "사람이 열어 보기 쉬우니까 저장은 json으로 하자")], [("json", "said", "열어 보기 쉬우니까", "said")]),
    ("이유를 다음 말에서", [("U", "화면은 html로 하자"), ("A", "네, 그렇게 하겠습니다."), ("U", "이유는 틀을 따로 안 깔아도 돼서")], [("html", "said", "틀을 따로 안 깔아도 돼서", "said")]),
    ("아주 짧은 이유", [("U", "로그는 파일로 하자. 이유는 쉬워서")], [("파일", "said", "쉬워서", "said")]),
    ("결정 둘, 이유 둘", [("U", "저장은 json으로 하자. 이유는 열어 보기 쉬워서. 백업은 매일 하자. 이유는 자료가 자주 바뀌어서")],
     [("json", "said", "열어 보기 쉬워서", "said"), ("백업", "said", "자주 바뀌어서", "said")]),
    ("AI 가 댄 이유에 동의", [("A", "저장은 json으로 할까요? 이유는 따로 설치할 것이 없어서입니다."), ("U", "응")], [("json", "agreed", "설치할 것이 없어서", "inferred")]),
    ("내가 정하고 이유는 AI 가", [("U", "저장은 json으로 하자"), ("A", "좋습니다. json 은 따로 설치할 것이 없어서 알맞습니다.")], [("json", "said", "설치할 것이 없어서", "inferred")]),
    ("둘 다 이유를 댐", [("U", "저장은 json으로 하자. 이유는 열어 보기 쉬워서"), ("A", "좋습니다. 따로 설치할 것이 없어서 알맞기도 합니다.")], [("json", "said", "열어 보기 쉬워서", "said")]),
    ("이유가 없음", [("U", "저장은 json으로 하자"), ("A", "네, 바꿨습니다.")], [("json", "said", "", "none")]),
]


def wrong(got, want) -> str:
    """기대와 다른 점. 맞으면 빈 글."""
    if len(got) != len(want):
        return f"결정이 {len(want)}개여야 하는데 {len(got)}개"
    flat = lambda s: re.sub(r"\s+", "", s).casefold()  # noqa: E731
    for word, by, why, why_by in want:
        d = next((x for x in got if flat(word) in flat(x["what"])), None)
        if not d:
            return f"'{word}' 결정이 없음"
        if d["what_by"] != by or d["why_by"] != why_by or flat(why) not in flat(d["why"]) or bool(d["why"]) != bool(why):
            return f"'{word}' 결정이 다름"
    return ""


def main() -> int:
    bad = 0
    for name, talk, want in CASES:
        got = summarize.session([summarize.Line(w, t, "", i) for i, (w, t) in enumerate(talk, 1)], [])["decisions"]
        no = wrong(got, want)
        bad += bool(no)
        print(f"{'확인' if no else '맞음'}  {name}" + (f": {no}" if no else ""))
        for d in got if no else []:
            print(f"      [{d['what_by']}] {d['what']} / 이유 [{d['why_by']}] {d['why'] or '이유 미확인'}")
    print(f"{len(CASES)}개 가운데 {len(CASES) - bad}개 맞음")
    return int(bool(bad))


if __name__ == "__main__":
    sys.exit(main())

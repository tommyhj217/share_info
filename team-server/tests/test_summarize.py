"""AI 가 뽑은 것을 코드가 근거와 맞춰 보는 규칙. AI 의 답은 시험이 정한다. 모두 FAKE."""
import pytest
from fake_azure import decision

from team_knowledge.summarize import Check, Line


def check(d, *lines, files=()):
    c = Check([Line(w, t, "", i) for i, (w, t) in enumerate(lines, 1)], list(files))
    return c.decision(decision(**d)), c


SAY = ("U", "저장은 SQLite 로 하자. 설치할 것이 없어서 좋아")


@pytest.mark.parametrize("what,quote,by", [
    ("저장은 SQLite 로", "저장은 SQLite 로 하자", "said"),
    ("저장은 SQLite 로", "저장은  sqlite로 하자", "said"),             # 띄어쓰기와 대소문자만 다름
    ("저장은 SQLite 로", "저장은 SQLite 가 좋겠어", "inferred"),        # 하지 않은 말
    ("저장은 SQLite 로 하고 매일 백업하며 암호화한다", "저장은 SQLite 로 하자", "inferred"),      # 말에 없는 것을 덧붙임
    ("저장은 SQLite 로 하지 않는다", "저장은 SQLite 로 하자", "inferred"),    # 뜻을 뒤집음
    ("저장은 SQLite 로", "", "inferred"),
])
def test_said_only_when_the_words_are_really_there(what, quote, by):
    got, _ = check({"what": what, "lines": [1], "said_quote": quote}, SAY)
    assert got["what_by"] == by


@pytest.mark.parametrize("what,by", [("YAML 로 저장한다", "said"), ("JSON 대신 YAML 로 저장한다", "said"), ("JSON 으로 저장한다", "inferred"), ("YAML 대신 JSON 으로 저장한다", "inferred")])
def test_a_instead_of_b_is_not_turned_around(what, by):
    say = "설정은 JSON 말고 YAML 로 저장하자"
    assert check({"what": what, "lines": [1], "said_quote": say}, ("U", say))[0]["what_by"] == by


@pytest.mark.parametrize("say", ["저장은 SQLite 로 할까?", "저장은 SQLite 로 하는 게 맞을까요"])
def test_a_question_is_not_a_decision(say):
    assert check({"what": "저장은 SQLite 로", "lines": [1], "said_quote": say}, ("U", say))[0]["what_by"] == "inferred"


ASKED = ("A", "저장은 SQLite 로 할까요? 이유는 설치할 것이 없어서입니다.")


@pytest.mark.parametrize("answer,by", [("응", "agreed"), ("네 그렇게 해줘", "agreed"), ("1번", "agreed"), ("추천대로", "agreed"), ("아니 그건 빼자", "inferred"), ("네 근데 SQLite 가 맞을까?", "inferred"),
                                       ("응 그런데 그 전에 화면부터 고치고 시험도 새로 써 줘 그다음에 다시 얘기하자", "inferred")])
def test_a_bare_yes_is_agreement_and_the_reason_stays_ai(answer, by):
    got, _ = check({"what": "저장은 SQLite 로 한다", "lines": [1], "agreed_line": 2, "why": "설치할 것이 없어서", "why_quote": "설치할 것이 없어서입니다"}, ASKED, ("U", answer))
    assert (got["what_by"], got["why_by"], got["why"]) == (by, "inferred", "설치할 것이 없어서")


def test_yes_must_answer_the_ai():
    got, _ = check({"what": "저장은 SQLite 로 한다", "lines": [1], "agreed_line": 2}, ("U", "저장은 SQLite 로 될지 봐줘"), ("U", "응"))
    assert got["what_by"] == "inferred"


def test_a_picked_option_is_agreement_not_own_words():
    d = {"what": "SQLite", "lines": [2], "said_quote": "SQLite", "agreed_line": 2}
    assert check(d, ("A", "어디에 저장할까요?\n- SQLite: 설치 없음\n- 파일"), ("P", "SQLite"))[0]["what_by"] == "agreed"


@pytest.mark.parametrize("why,quote,by", [
    ("설치할 것이 없어서", "설치할 것이 없어서 좋아", "said"),
    ("성능이 가장 빨라서", "성능이 가장 빨라서", "none"),                # 아무도 하지 않은 말
    ("성능이 가장 빨라서", "설치할 것이 없어서 좋아", "none"),            # 다른 말을 근거로 댐
    ("설치할 것이 있어서", "설치할 것이 없어서 좋아", "none"),            # 뒤집음
    ("설치할 것이 없어서 30초 빠름", "설치할 것이 없어서 좋아", "none"),   # 없는 숫자
    ("", "", "none"),
])
def test_unknown_reason_stays_unknown(why, quote, by):
    got, _ = check({"what": "저장은 SQLite 로", "lines": [1], "said_quote": "저장은 SQLite 로 하자", "why": why, "why_quote": quote}, SAY)
    assert (got["why_by"], bool(got["why"])) == (by, by != "none")


def test_alternatives_files_and_numbers_must_be_in_the_record():
    say = ("U", "저장은 SQLite 로 하자. 파일은 동시에 쓰면 깨져서 버린다")
    got, c = check({"what": "저장은 SQLite 로", "lines": [1], "said_quote": "저장은 SQLite 로 하자", "files": ["./src/Store.py", "src/none.py"],
                    "alternatives": [{"what": "파일", "why": "동시에 쓰면 깨져서", "why_quote": "동시에 쓰면 깨져서"}, {"what": "파일", "why": "느려서", "why_quote": "느려서"}, {"what": "Redis", "why": "비싸서", "why_quote": ""}]},
                   say, files=["src/store.py", "a.py"])
    assert got["files"] == ["src/store.py"]
    assert got["alternatives"] == [{"what": "파일", "why": "동시에 쓰면 깨져서", "why_by": "said"}, {"what": "파일", "why": "", "why_by": "none"}] and c.dropped == 1
    for bad in ({"what": "저장은 SQLite 3개로", "lines": [1]}, {"what": "저장은 SQLite 로", "lines": [7]}, {"what": "저장은 SQLite 로", "lines": []}, {"what": "Kafka 를 도입한다", "lines": [1]}):
        assert check(bad, say)[0] is None


def test_summary_lines_need_evidence():
    c = Check([Line("U", "시험 3개를 고쳐줘"), Line("E", "확인 pytest: 실패")], [])
    assert c.items([{"text": "시험 3개를 고침", "lines": [1]}, {"text": "시험 9개를 고침", "lines": [1]}, {"text": "배포까지 마쳤다", "lines": [2]}, {"text": "pytest 실패", "lines": [2]}, {"text": "pytest 실패", "lines": [5]}]) \
        == ["시험 3개를 고침", "pytest 실패"]
    assert c.dropped == 3


def test_long_sentences_of_the_person_are_not_copied():
    say = "저장은 SQLite 로 하자 " + "그래야 팀원이 각자 설치하지 않아도 되고 백업도 파일 하나로 끝나서 " * 2
    got, c = check({"what": say, "lines": [1], "said_quote": say, "why": say, "why_quote": say}, ("U", say))
    assert got["what"].endswith("…") and len(got["what"]) < 70 and len(got["why"]) < 70
    assert c.item({"text": say, "lines": [1]}) == "" and c.dropped == 1

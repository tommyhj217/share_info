"""AI 가 뽑은 것을 코드가 근거와 맞춰 보는 규칙. AI 의 답은 시험이 정한다. 모두 FAKE.

프롬프트를 바꿔 실제 모델이 더 잘 뽑는지는 여기서 알 수 없다. 그것은 tests/real_azure.py 로 본다.
"""
import subprocess
import sys

import pytest
from conftest import ROOT
from fake_azure import decision, rows
from real_azure import CASES, wrong

from team_knowledge.summarize import PROMPT, Check, Line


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


# ---- 이유가 빠지거나 다른 결정으로 나뉘지 않기
Q, R = "저장은 json으로 하자", "사람이 열어 보기 쉬워서"
ONE = [("U", f"{Q}.이유는 {R}")]


def many(lines, *ds):
    return Check([Line(w, t, "", i) for i, (w, t) in enumerate(lines, 1)], []).decisions([decision(**{"topic": "FAKE", "lines": [1], **d}) for d in ds])


def test_a_reason_cut_off_as_its_own_decision_goes_back():
    for quote in (R, f"이유는 {R}", "열어 보기 쉬워서"):
        for ds in ([{"what": Q, "said_quote": Q}, {"what": quote, "said_quote": quote}], [{"what": quote, "said_quote": quote}, {"what": Q, "said_quote": Q}]):
            got, = many(ONE, *ds)
            assert (got["what"], got["what_by"], got["why_by"], got["why_line"]) == (Q, "said", "said", 1) and got["why"] == quote.removeprefix("이유는 ")


def test_each_reason_goes_to_its_own_decision():
    say = [("U", "저장은 json으로 하자. 이유는 쉬워서 좋고 빨라서. 자료가 자주 바뀌니까 백업은 매일 하자")]
    got = many(say, {"what": Q, "said_quote": Q}, {"what": "백업은 매일 하자", "said_quote": "백업은 매일 하자"}, {"what": "빨라서", "said_quote": "쉬워서 좋고 빨라서"}, {"what": "자료가 자주 바뀌니까", "said_quote": "자료가 자주 바뀌니까"})
    assert [(x["what"], x["why"]) for x in got] == [(Q, "쉬워서 좋고 빨라서"), ("백업은 매일 하자", "자료가 자주 바뀌니까")]


def test_two_reasons_for_one_decision_both_stay():
    say = [("U", f"{Q}. 이유는 {R}. 그리고 설치할 게 없어서")]
    got, = many(say, {"what": Q, "said_quote": Q, "why": R, "why_quote": R}, {"what": "설치할 게 없어서", "said_quote": "설치할 게 없어서"})
    assert got["why"] == f"{R}, 설치할 게 없어서" and got["why_by"] == "said"


def test_a_real_decision_is_never_taken_for_a_reason():
    say = [("U", f"{Q}. 느려서 캐시는 빼자. 캐시를 빼자 느려서. 이유는 사용자가 많아서")]
    for quote in ("느려서 캐시는 빼자", "캐시를 빼자 느려서"):
        assert len(many(say, {"what": Q, "said_quote": Q}, {"what": quote, "said_quote": quote})) == 2
    for other in ("속도 때문에 캐시로 가죠", "형식은 보고서", "실행은 서버에서", "캐시는 빼주세요"):
        assert len(many([("U", f"{Q}. {other}")], {"what": Q, "said_quote": Q}, {"what": other, "said_quote": other})) == 2
    assert len(many(say, {"what": Q, "said_quote": Q}, {"what": "사용자가 많아서", "said_quote": "사용자가 많아서"})) == 1
    assert len(many([("U", "사용자가 많아서")], {"what": "사용자가 많아서", "said_quote": "사용자가 많아서"})) == 1      # 붙일 결정이 없으면 버리지 않는다


@pytest.mark.parametrize("say,why,quote,want,by", [
    (R, "가독성이 좋음", f"이유는 {R}", R, "said"),                         # 낱말을 바꿔 적음: 본인이 한 말로
    ("설치할 게 없어서", "설치 불필요", "설치할 게 없어서", "설치할 게 없어서", "said"),
    ("쉬워서", "쉬워서", "쉬워서", "쉬워서", "said"),                       # 세 글자
    ("비싸서", "싸서", "싸서", "", "none"),                                 # 다른 낱말의 토막
    ("안 빨라서", "빨라서", "빨라서", "", "none"),                          # 뒤집은 말
    (R, "가독성이 좋음", "가독성이 좋아서", "", "none"),                    # 하지 않은 말
])
def test_a_spoken_reason_keeps_the_spoken_words(say, why, quote, want, by):
    got, = many([("U", f"{Q}.이유는 {say}")], {"what": Q, "said_quote": Q, "why": why, "why_quote": quote})
    assert (got["why"], got["why_by"]) == (want, by)


def golden(text):
    """사례마다 바르게 뽑은 답. 프롬프트가 아니라 답을 받은 뒤의 처리를 본다."""
    talk = [(n, w, b) for n, w, b in rows(text)]
    want = next(w for _, t, w in CASES if [b for _, b in t] == [b for _, _, b in talk])
    out = []
    for word, by, why, _ in want:
        n, _, body = next(x for x in talk if word in x[2])
        what = next(p for p in body.replace("?", ".").split(".") if word in p).strip()
        what = what.removeprefix("사람이 열어 보기 쉬우니까 ")
        out.append(decision(topic="FAKE", what=what, lines=[n], said_quote=what if by == "said" else "", agreed_line=2 if by == "agreed" else 0, why=why, why_quote=why))
    return {"goal": {"text": "", "lines": []}, "done": [], "failed": [], "remaining": [], "decisions": out}


def test_the_cases_pass_when_the_model_answers_well(fake):
    fake.reply = golden
    r = subprocess.run([sys.executable, "-"], input=(ROOT / "tests/real_azure.py").read_text(encoding="utf-8"), capture_output=True, text=True, cwd=ROOT, env={**fake.env, "PATH": "", "PYTHONUTF8": "1"}, timeout=60)
    assert r.returncode == 0 and "9개 가운데 9개 맞음" in r.stdout, r.stdout + r.stderr
    assert len(fake.seen) == len(CASES) and all(x["instructions"] == PROMPT for x in fake.seen)
    fake.reply = lambda text: {**golden(text), "decisions": []}
    assert wrong([], CASES[0][2]) and subprocess.run([sys.executable, "-"], input=(ROOT / "tests/real_azure.py").read_text(encoding="utf-8"), capture_output=True, text=True, cwd=ROOT, env={**fake.env, "PATH": "", "PYTHONUTF8": "1"}, timeout=60).returncode == 1


def test_the_prompt_says_what_was_asked():
    """모델이 따르는지는 모른다. 지시가 빠지거나 서로 어긋나지 않는지만."""
    for part in ("따로 결정으로 만들지 말고", "what 과 why 는 말한 낱말을 그대로", "AI 가 댄 이유를 빠뜨리지 않는다", "지어내지 않는다"):
        assert PROMPT.count(part) == 1

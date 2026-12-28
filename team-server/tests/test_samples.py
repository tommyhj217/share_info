"""samples 명령과 FAKE 대화 세트. 모델이 바르게 답했을 때(아래 GOOD) 받은 답의 처리와 저장이 기대대로인지만 본다. 실제 모델이 그렇게 답하는지는 이 시험으로 알 수 없다."""
import re

import pytest
from fake_azure import Azure, auto, decision, rows

from team_knowledge import samples

NAMES = [c["name"] for c in samples.load()]


def good(text):
    """대화의 글만 보고 바르게 뽑은 답을 만든다. 기대값은 보지 않는다."""
    talk, out, facts = rows(text), [], []
    have = re.findall(r"^(D-\d+) \((.*?)\) (.*?)(?: / 이유: .*)?$", text.split("\n\n기록:\n")[0], re.M) if "\n\n기록:\n" in text else []
    for n, who, body in talk:
        before = next((b for m, _, b in reversed(talk) if m < n), "")
        if who != "사용자":
            if who == "사용자가 고른 답":
                out.append(decision(topic="담당", what=body, lines=[n - 1], agreed_line=n))
            continue
        if body == "응":
            m = re.match(r"(.+?)(?:할까요|바꿀까요)\? 이유는 (.+?)입니다", before)
            if m:
                out.append(decision(topic="저장", what=m[1] + "한다", lines=[n - 1], agreed_line=n, why=m[2], why_quote=m[2]))
            continue
        for s in [x.strip() for x in re.split(r"[.](?![a-z])", body) if x.strip()]:
            if m := re.match(r"(?:(.*?) 정한 |(.*?)한 )?이유는 (.+?)(?:이기도 해|야)?$", s):
                about = m[1] or m[2] or ""
                if out and not about:
                    out[-1] |= {"why": m[3], "why_quote": m[3]}
                elif have:
                    old = next((h for h in have if about and h[1][:2] in about), have[0])
                    out.append(decision(topic=old[1], what=old[2], lines=[n], of=old[0], why=m[3], why_quote=m[3]))
            elif re.search(r"(?:나와|해|돼|있어)$", s) and not s.startswith("지금은"):
                old = next((h for h in have if "표" in s and "표" in h[2]), None)
                of = old[0] if old else "#1" if facts else ""
                text2 = re.sub(r"\S+이 아니라 ", "", s)
                facts.append({"topic": s.split()[1], "text": text2, "said_quote": s, "of": of})
            elif s.endswith("자"):
                m = re.match(r"(.*니까) (.*)", s)
                what, why = (m[2], m[1]) if m else (s, "")
                topic = " ".join(re.match(r"(.+?)(?:은|는) ", what)[1].split())
                of = next((h[0] for h in have if h[1] == topic), "") or next((f"#{i}" for i, d in enumerate(out, 1) if d["topic"] == topic), "")
                out.append(decision(topic=topic, what=what, lines=[n], said_quote=what, of=of, why=why, why_quote=why))
    for d in out:                                                  # 사용자가 이유를 말하지 않았으면 AI 가 댄 이유
        m = next((m for _, w, b in talk if w == "AI" and (m := re.search(r"json 은 (.+?없어서)", b))), None)
        if m and not d["why"] and not d["of"]:
            d |= {"why": m[1], "why_quote": m[1]}
    return {**auto(""), "goal": {"text": "", "lines": []}, "decisions": out, "facts": facts}


@pytest.fixture
def azure(monkeypatch):
    a = Azure()
    for k, v in a.env.items():
        monkeypatch.setenv(k, v)
    yield a
    a.close()


def test_every_sample_passes_when_the_model_answers_well(azure, capsys):
    azure.reply = good
    code = samples.main([])
    out = capsys.readouterr().out
    assert code == 0 and f"{len(NAMES)}개 가운데 {len(NAMES)}개 맞음" in out, out
    assert len(NAMES) == len(set(NAMES)) >= 30 and samples.main(["바꾸기", "며칠"]) == 0 and "FAKE 대화 1개" in capsys.readouterr().out


def test_a_worse_answer_is_told_apart(azure, capsys):
    """고치기 전에 보던 잘못: 이유를 빠뜨림, 이유를 결정으로 나눔, 바뀐 결정을 새로 만듦, 묻기만 한 것을 바꿈."""
    def wrong(change):
        azure.reply = lambda t: {**good(t), "decisions": [y for d in good(t)["decisions"] for y in change(d)]}
        assert samples.main([]) == 1
        return re.findall(r"^다름  (.*?): [^:]*$", capsys.readouterr().out, re.M)
    assert len(wrong(lambda d: [{**d, "why": "", "why_quote": ""}])) >= 15
    assert len(wrong(lambda d: [])) == sum(bool(c["expect"]["decisions"]) for c in samples.load())
    lost = wrong(lambda d: [{**d, "of": ""}])
    assert {"나중 이유: 며칠 뒤 다른 세션"} <= set(lost)


def test_worse_knowledge_is_told_apart(azure, capsys):
    """AI 의 말과 한 번의 지시까지 지식으로 적거나, 고쳐 말한 것을 알아보지 못한 답."""
    def every(text):
        return {**good(text), "facts": [{"topic": "FAKE", "text": b[:80], "said_quote": b, "of": ""} for _, _, b in rows(text)]}
    azure.reply = every
    assert samples.main(["지식: 쌓지"]) == 0                                                  # 코드가 모두 걸러 낸다
    azure.reply = lambda t: {**good(t), "facts": []}
    capsys.readouterr()
    assert samples.main(["지식:"]) == 1 and capsys.readouterr().out.count("지식이 1개여야 하는데 0개") == sum(bool(c["expect"].get("knowledge")) for c in samples.load())


def test_stops_when_azure_is_not_there(azure, monkeypatch, capsys):
    azure.reply = lambda t: (429, {"error": {"code": "rate_limit", "message": t}})
    assert samples.main([]) == 1 and "멈춤" in capsys.readouterr().out and len(azure.seen) == 1
    monkeypatch.setenv("AZURE_OPENAI_API_KEY", "")
    assert samples.main([]) == 1 and len(azure.seen) == 1

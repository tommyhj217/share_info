"""저장소 맨 위의 tests/test_two_people.py 가 부르는 곳: 진짜 팀 서버와 가짜 Azure 를 띄우고 두 사람을 넣는다. 모두 FAKE.

한 줄에 하나씩 주고받는다. 처음에 {"url", "links"} 를 주고, 그 뒤로는 받은 글이 서버의 저장 파일이나 로그에 있는지 답한다. 입력이 닫히면 끝낸다.
off 를 주면 대화 요약을 켜지 않은 처음 상태로 띄운다.
"""
import json
import re
import sys
import tempfile
from pathlib import Path

from conftest import Server
from fake_azure import Azure

with tempfile.TemporaryDirectory() as tmp:
    azure = Azure()
    s = Server(Path(tmp), **(azure.env | ({"TK_AI_SUMMARY": ""} if sys.argv[1:] == ["off"] else {})), TK_FAKE_AZURE=str(azure.port))
    s.start()
    try:
        print(json.dumps({"url": s.url, "links": [re.search(r"http\S+/join/\S+", s.cmd("add", n))[0] for n in ("FAKE-A", "FAKE-B")]}), flush=True)      # type: ignore[index]
        for row in sys.stdin:
            word = json.loads(row)
            print(json.dumps({"stored": word.encode() in s.stored(), "azure": any(word in d["input"] for d in azure.seen), "outside": s.net.exists()}), flush=True)
    finally:
        s.stop()
        azure.close()

"""에이전트마다 다른 말투의 끝맺음 답. 모두 지어낸 FAKE 글이다. (이름, 답, 종류마다 뽑혀야 하는 수)"""
ANSWERS = [
    ("한국어 제목", "FAKE 내보내기를 고쳤습니다.\n\n## 무엇이 달라졌나\n- FAKE 표가 둘이어도 읽습니다\n- FAKE 빈 줄을 건너뜁니다\n\n## 남은 한계\n- FAKE 큰 파일은 재 보지 못했습니다", {"done": 2, "remaining": 1}),
    ("작은 제목으로 나눔", "## 주요 변경 사항\n### 서버\n- FAKE 저장 형식을 올림\n### 화면\n- FAKE 메뉴를 줄임\n\n## 배포 전에 할 일\n1. FAKE 백업 확인", {"done": 2, "remaining": 1}),
    ("굵은 갈래", "**변경 내용**\n\n**서버**\n- FAKE 권한을 고침\n\n**남은 문제:**\n- FAKE 윈도우에서 보지 못함", {"done": 1, "remaining": 1}),
    ("목록 안의 목록", "한 일:\n- 서버\n  - FAKE 형식을 올림\n  - FAKE 시험을 더함\n- FAKE 화면의 메뉴를 넷으로 줄임\n  - FAKE 까닭이 긴 설명\n", {"done": 3}),
    ("결정과 이유", "### 결정한 점\n- FAKE 저장은 SQLite 로 한다\n  - 이유: FAKE 설치할 것이 없어서\n  - FAKE 덧붙인 설명\n### 직접 확인할 것\n- FAKE 실제 모델로 보기", {"decision": 1, "remaining": 1}),
    ("영어", "Done. FAKE exporter works.\n\n### What changed\n- FAKE parser handles two tables\n\n### Follow-ups\n- FAKE measure large files\n\n### Known limitations\n- FAKE no Windows run", {"done": 1, "remaining": 2}),
    ("물음 제목", "### 뭐가 바뀌었나요?\n1. FAKE 읽기 순서를 바꿈\n\n### 확인하지 못한 것\n- FAKE 느린 회선", {"done": 1, "remaining": 1}),
    ("머리말이 있는 목록", "## 수정한 내용\n다음을 고쳤습니다:\n\n- FAKE 하나를 고침\n- FAKE 둘을 고침", {"done": 2}),
    ("표지 줄", "한 일: FAKE 고침\n정한 것: FAKE 캐시를 쓴다\n이유: FAKE 느려서\n안 된 것: FAKE 통째로 읽기 (이유: FAKE 메모리)\n남은 일: FAKE 재 보기", {"done": 1, "decision": 1, "tried": 1, "remaining": 1}),
    ("표지 없는 줄글", "FAKE 가져오기를 고쳤고 시험은 모두 통과했습니다. 큰 파일은 아직 재 보지 못했습니다.", {}),
    ("뽑으면 안 되는 말", "확인할 것이 많아 보입니다.\n바뀐 점을 설명하면 길어집니다.\n남은 한계는 없습니다만 다시 보겠습니다.\n더 할 일이 있으면 알려 주세요.", {}),
]

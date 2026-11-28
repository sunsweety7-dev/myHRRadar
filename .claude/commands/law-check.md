---
description: 법령 레이더 실행 → 사규 영향 분석 → 개정안 초안·액션 정리
argument-hint: [특정 법령명(선택)]
---

법령 레이더를 실행하고 우리 사규에 미치는 영향을 분석한다. 대상: $ARGUMENTS (비어 있으면 감시 법령 전체)

1. 서버가 떠 있으면 `curl -s -X POST http://127.0.0.1:8002/api/run/radar`, 아니면 `python -c "from backend import db; db.init_db(); from backend.briefing import run_job; import json; print(json.dumps(run_job('radar'), ensure_ascii=False, default=str, indent=1))"` 로 실행한다.
2. 결과의 🔴/🟡 항목을 **impact-analyst** 서브 에이전트에 넘겨 신구조문 대비표와 개정안 초안을 만든다.
3. `actions` 테이블의 담당·기한을 확인하고, 기한이 잡히지 않은 항목은 제안한다.
4. 최종 보고:
   | 판정 | 법령 | 시행일 | 관련 사규 | 조치 | 기한 |
   |---|---|---|---|---|---|
   API가 DEMO 모드이면 그 사실을 맨 위에 밝힌다.

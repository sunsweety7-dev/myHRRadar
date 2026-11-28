---
description: 정기 브리핑 생성·보강 (news | ai | labor | weekly | hiring)
argument-hint: <news|ai|labor|weekly|hiring> [mail]
---

정기 브리핑을 만든다. 인자: $ARGUMENTS

1. 첫 번째 인자를 브리핑 유형으로 쓴다 (없으면 `news`). 유형: news(01 Daily News), ai(02 AI Briefing), labor(03 수요 노무 학습), weekly(04 금요 HR 브리핑), hiring(05 채용시장 보고). MOM 브리핑은 이 시스템 범위가 아니다.
2. 오늘 날짜 `briefings/YYYY-MM-DD_<유형>.md`가 없으면 생성한다 (`POST /api/run/<유형>` 또는 `run_job('<유형>')`).
3. **briefing-writer** 서브 에이전트로 3줄 요약·업무 적용 포인트를 보강한다.
4. 인자에 `mail`이 있으면 보강본으로 Outlook 메일 **초안**만 만든다. 발송하지 않는다.
5. 보강한 파일 경로와 3줄 요약을 보고한다.

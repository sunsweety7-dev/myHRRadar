# 개인 계정 전환 후 Claude Code 진행 프롬프트

Claude Code에서 `C:\Users\Stephanie\myHRRadar` 폴더를 열고 아래 순서대로 입력한다.
각 단계가 끝나면 결과를 확인한 뒤 다음 단계로 넘어간다.

---

## STEP 0. 인수인계 (현재 상태 파악)
```
myHRRadar 프로젝트를 이어서 진행하려고 해.
README.md, CLAUDE.md, .claude/agents, .claude/commands를 읽고 현재 구조와 진행 상황을 파악해줘.
그리고 python tests/test_routine.py를 실행해서 정상 동작하는지 확인하고,
"완료된 것 / 남은 일 / 주의할 점"으로 요약해줘.
```

## STEP 1. 기본 설정 (한국어 답변)
```
앞으로 모든 프로젝트에서 항상 한국어로 답변하도록
C:\Users\Stephanie\.claude\CLAUDE.md 에 개인 설정을 추가해줘.
```

## STEP 2. 서버 실행 및 운영 점검
```
run.bat 기준으로 myHRRadar 서버를 8002 포트로 실행하고 대시보드를 열어줘.
그다음 ops-monitor 서브 에이전트로 스케줄러 생존 여부, 오늘 브리핑 누락, 작업 오류,
hr_intel.db 누적 현황을 점검해서 표로 보고해줘.
```

## STEP 3. 법령 API LIVE 전환
> 사전 작업(직접): open.law.go.kr에서 Open API 신청 → OC 값 발급 →
> 프로젝트 루트에 `.env` 파일을 만들고 `LAW_OC=발급값` 한 줄 저장 (키는 채팅에 붙여넣지 않기)
```
.env에 LAW_OC를 설정했어. CLAUDE.md 1번 룰에 따라
1) 국가법령정보 API로 근로기준법 1건과 판례 1건을 실제 조회해서 응답 구조가 코드의 파싱과 맞는지 확인하고,
2) 다르면 radar-healer 서브 에이전트로 backend/collectors.py를 수정해줘.
3) DEMO로 쌓인 데이터는 정리하고(서버 중지 → hr_intel.db 백업 후 삭제 → 재시작) 레이더를 LIVE로 다시 돌려줘.
인증값이 담긴 URL이나 응답은 출력하거나 로그에 남기지 마. 마지막에 테스트를 다시 실행해줘.
```

## STEP 4. 사규 매핑 교체
> 실제 사규 원문은 회사 정책 확인 후 사용. 개인 계정에는 조항명·키워드 수준만 넣는 것을 권장.
```
regulations/regulations.json을 우리 회사 사규 목록에 맞게 바꾸려고 해.
내가 아래에 규정명/조항/제목/관련 법령을 줄 테니 같은 형식으로 매핑을 만들고,
각 항목에 뉴스·판례 대조용 키워드를 5개 이상 제안해줘.
변경 후 /law-check를 실행해서 판정 결과가 어떻게 달라졌는지 보여줘.

[사규 목록]
- 
```

## STEP 5. GitHub 개인 저장소 연동
> 사전 작업(직접): 개인 GitHub에서 빈 저장소 `myHRRadar` 생성 (Private 권장, README 추가 안 함)
```
개인 GitHub 저장소 https://github.com/<내아이디>/myHRRadar.git 를 origin으로 연결해줘.
deploy-guardian 서브 에이전트로 테스트 → .env/*.db/briefings 미포함 확인 → 커밋 → 푸시까지 진행해줘.
푸시 전에 한 번 확인받고 진행해.
```

## STEP 6. 24시간 상시 구동
```
PC를 켜면 myHRRadar 서버가 자동으로 실행되도록 Windows 작업 스케줄러 등록 방법을 만들어줘.
등록/해제용 PowerShell 스크립트를 scripts/ 폴더에 만들고, 실행 전에 내용을 설명해줘.
서버가 꺼져 있던 동안 놓친 브리핑이 시작 시 보충되는지도 확인해줘.
```

## STEP 7. 정기 운영 커맨드 (평소 사용)
```
/briefing news
```
```
/briefing weekly
```
```
/law-check
```
```
/heal 오늘 수집 실패나 DEMO 폴백이 있었는지 진단하고, 있으면 고친 뒤 커밋까지 진행해줘.
```

## STEP 8. 고도화 (선택)
```
CLAUDE.md 룰을 지키면서 아래 고도화를 하나씩 진행해줘. 시작 전에 구현 계획을 먼저 보여줘.
1) 브리핑 3줄 요약·업무 적용 포인트를 Claude API로 자동 생성 (API 키는 .env, 실패 시 기존 방식 폴백)
2) 금요 HR 브리핑을 CEO 보고용 1페이지 HTML로도 저장
3) 누적 DB 검색 결과를 기간·카테고리 필터로 볼 수 있게 대시보드 개선
4) 기한이 7일 이내인 액션을 대시보드 상단에 경고로 표시
```

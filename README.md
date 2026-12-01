# myHRRadar · HR Intelligence Radar

ChatGPT로 받던 HR 정기 브리핑(MOM 제외 5종)과 **법령 레이더**를 하나로 묶은 Claude Code 기반 시스템.
수집 → SQLite 적재(중복 제거) → 사규 대조(🔴🟡🟢) → 액션 등록 → 대시보드·브리핑 파일까지 24시간 자동 실행된다.

## 구조
```
myHRRadar/
├── CLAUDE.md                 # 개발 룰 (파싱·DB·판정·응답·안전)
├── run.bat                   # 서버 실행
├── requirements.txt
├── backend/
│   ├── main.py               # FastAPI + BackgroundScheduler (6개 작업, 놓친 작업 자동 보충)
│   ├── collectors.py         # Google News RSS · 국가법령정보 법령/판례 API (실패 시 DEMO 폴백)
│   ├── radar.py              # 법령 버전 diff → 사규 대조 → 🔴🟡🟢 → 액션
│   ├── briefing.py           # 브리핑 5종 생성 + run_job()
│   ├── db.py                 # hr_intel.db (items, law_snapshots, actions, briefings, job_runs, logs)
│   └── utils.py / config.py / demo_data.py
├── frontend/                 # 대시보드 (index.html, style.css, app.js)
├── regulations/regulations.json   # 사규 ↔ 법령·키워드 매핑 (예시 → 실제 사규로 교체)
├── briefings/                # 생성된 브리핑 Markdown (커밋 제외)
├── tests/test_routine.py     # 샌드박스 검증 (DEMO, 네트워크 불필요)
└── .claude/
    ├── agents/  radar-healer · impact-analyst · briefing-writer · ops-monitor · deploy-guardian
    └── commands/ /heal · /law-check · /briefing
```

## 자동 실행 스케줄 (KST)
| 작업 | 주기 |
|---|---|
| 법령 레이더 | 매일 06:00 |
| 01 Daily News | 매일 08:30 |
| 02 AI Briefing | 매일 08:50 |
| 05 채용시장 보고 | 월 09:00 |
| 03 수요 노무 학습 | 수 09:00 |
| 04 금요 HR 브리핑 | 금 17:00 |

서버가 꺼져 있던 동안 놓친 오늘 작업은 서버 시작 시 자동 보충 실행된다.

가동 전 기간은 소급 수집할 수 있다: `python -m backend.backfill --from 2026-11-01 --to 2026-11-27`
(소급 항목은 "소급 수집"으로 표시, 과거 날짜 브리핑은 만들지 않고 기간 리포트 1건만 남긴다)

## 실행
```
python -m pip install -r requirements.txt
run.bat                      # 또는 python -m uvicorn backend.main:app --reload --port 8002
python tests/test_routine.py # 검증
```
대시보드: http://127.0.0.1:8002

## 법령 API를 LIVE로 전환하기
1. 국가법령정보 공동활용(open.law.go.kr)에서 Open API 사용 신청 → OC 값 발급
2. 프로젝트 루트에 `.env` 파일을 만들고 한 줄 추가: `LAW_OC=발급받은값`
   (선택) `WATCH_LAWS=근로기준법,최저임금법,...` 로 감시 법령 변경
3. DEMO로 쌓인 데이터를 비우려면 서버를 끄고 `backend/hr_intel.db` 삭제 후 재시작

## Claude Code 커맨드
- `/law-check` : 레이더 실행 → impact-analyst가 신구조문 대비표·개정안 초안 작성
- `/briefing <news|ai|labor|weekly|hiring> [mail]` : 브리핑 생성 → briefing-writer가 3줄 요약·업무 적용 보강 → (mail) Outlook 초안
- `/heal` : radar-healer 진단·치유 → ops-monitor 점검 → deploy-guardian 커밋(푸시는 승인 후)

## 진행 상황 / 다음 할 일 (새 세션·새 계정에서 이어갈 때)
- 완료: 백엔드·대시보드·스케줄러·에이전트·커맨드 구축, 테스트 30/30 통과, 실제 뉴스 수집 확인
- 남은 일
  1. `.env`에 `LAW_OC` 설정 → 법령·판례 LIVE 전환 (지금은 DEMO)
  2. `regulations/regulations.json`을 실제 사규 조항으로 교체 (회사 내부 문서는 회사 정책 확인 후)
  3. GitHub 원격 저장소 연결 후 푸시 (`/heal` 3단계 또는 deploy-guardian)
  4. 매일 자동 실행을 위한 서버 상시 구동 방식 결정 (PC 상시 실행 / 작업 스케줄러 등록)

## API
`GET /api/health` · `GET /api/dashboard` · `POST /api/run/{job}` · `GET /api/briefings` · `GET /api/radar`
· `GET/PATCH /api/actions` · `GET /api/search?q=` · `GET /api/logs` — 응답은 모두 `{"status","data","timestamp"}`

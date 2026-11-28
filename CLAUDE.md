# myHRRadar Development Rules & Guidelines

HR 정기 브리핑 5종과 법령 레이더를 하나로 묶은 HR Intelligence 시스템.
(ChatGPT 예약 브리핑 → Claude Code 기반 수집·판정·실행 시스템으로 전환)

## 0. 브리핑 구성 (MOM 제외)
| 코드 | 브리핑 | 주기 (KST) | 수집 소스 |
|---|---|---|---|
| `news` | 01 Daily News · 종합 뉴스·트렌드 | 매일 08:30 | Google News RSS |
| `ai` | 02 AI Briefing · AI 동향·업무 적용 | 매일 08:50 | Google News RSS |
| `hiring` | 05 채용시장 보고 · 인력시장·보상 | 월 09:00 | Google News RSS |
| `labor` | 03 수요 노무 학습 · 사례·전문지식 | 수 09:00 | 국가법령정보 판례 API + 이번 주 레이더 |
| `weekly` | 04 금요 HR 브리핑 · 판례·제도 + 주간 정리 | 금 17:00 | 판례 API + 레이더 + 액션 |
| `radar` | 법령 레이더 (변경 감지 → 사규 대조) | 매일 06:00 | 국가법령정보 법령 API |

## 1. 외부 API 연동 및 파싱 룰
- 국가법령정보 Open API(`law.go.kr/DRF/lawSearch.do`) 응답은 `LawSearch -> law`, `PrecSearch -> prec` 중첩 구조다.
  반드시 `backend/utils.py`의 `dig()` / `as_list()`로 안전하게 꺼낸다. (항목이 1건이면 list가 아니라 dict로 온다)
- 인증키(`LAW_OC`)는 환경변수(`.env`)에서만 읽는다. 코드·커밋·로그에 키를 남기지 않는다.
- 외부 호출 실패(403/500/타임아웃) 시 예외로 서버를 죽이지 말고, 마지막 정상 데이터(캐시) 또는 DEMO 데이터로 폴백하고 로그를 남긴다.
- DEMO 데이터는 항상 `source`에 `(DEMO)`를 붙여 실제 데이터와 구분한다.

## 2. SQLite(`backend/hr_intel.db`) 적재 룰
- 모든 수집 항목은 `items` 테이블에 `INSERT OR IGNORE`로 넣는다. 중복 판정 키는 `uid`(URL 또는 법령 MST/판례 일련번호의 해시).
- 법령 버전은 `law_snapshots`에 저장하고, **이전 스냅샷과 비교(diff)해서만** 변경을 판정한다. LLM 느낌으로 판정하지 않는다.
- 테이블은 `CREATE TABLE IF NOT EXISTS`로 자동 생성한다 (`backend/db.py: init_db()`).

## 3. 법령 레이더 판정 룰
- 사규 매핑은 `regulations/regulations.json`이 기준이다. 실제 사규로 교체해서 쓴다.
- 🔴 `red` : 변경 법령과 연결된 사규가 있고 시행일이 90일 이내(또는 이미 시행)
- 🟡 `yellow` : 연결된 사규가 있으나 시행일이 90일 이후, 또는 판례 키워드가 사규와 일치
- 🟢 `green` : 연결된 사규 없음 (참고용)
- 🔴는 `actions` 테이블에 액션(담당·기한)을 자동 등록한다. 기한 = 시행일 30일 전(이미 지났으면 오늘+7일).
- 판정과 개정안은 **초안**이다. 확정은 사람(필요 시 노무사)이 한다.

## 4. 응답 포맷 및 로그 룰
- FastAPI 응답은 표준 JSON: `{"status": "success" | "error", "data": ..., "timestamp": ...}` (`backend/utils.py: ok()/fail()`)
- 에이전트 로그 포맷: `[YYYY-MM-DD HH:MM:SS] 메시지 - 위치(출처)` (`backend/utils.py: log()`)
- 브리핑의 모든 항목에는 **출처 링크**를 붙인다. 뉴스 원문은 옮겨 싣지 않고 제목·링크만 쓴다.

## 5. 안전 룰
- 메일·메신저는 **초안까지만** 만든다. 발송은 사람이 한다.
- `.env`, `*.db`, `briefings/` 산출물은 커밋하지 않는다 (`.gitignore`).
- 개인 식별 정보(이름·연락처 등)는 이 시스템에 넣지 않는다.

## 6. 실행
- 서버: `run.bat` 또는 `python -m uvicorn backend.main:app --reload --port 8002`
- 검증: `python tests/test_routine.py`
- 대시보드: http://127.0.0.1:8002
- 상시 실행: `scripts/register_task.ps1 -Action Register` (로그온 시 `scripts/start_server.ps1`로 서버 자동 시작), 해제는 `-Action Unregister`

## 7. 저장소·브랜치
- 원격(origin): https://github.com/sunsweety7-dev/myHRRadar.git (개인 GitHub)
- 기본 브랜치: `master` → `origin/master`로 푸시한다. (이전 표기 `main`은 사용하지 않는다)
- 커밋 전 `python tests/test_routine.py` 전체 통과, `.env`·`*.db`·`briefings/`·`logs/` 미포함 확인
- 푸시는 사용자 확인 후에만 한다

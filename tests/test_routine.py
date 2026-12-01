"""myHRRadar 샌드박스 검증 스크립트 (네트워크 없이 DEMO 모드로 전체 루틴 점검)
실행: python tests/test_routine.py
"""
import os
import sys
import tempfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="hrradar_test_"))
os.environ.update({
    "HR_DB_PATH": str(TMP / "test.db"),
    "HR_BRIEF_DIR": str(TMP / "briefings"),
    "LAW_OC": "",            # 키 없음 → 법령/판례 DEMO
    "NEWS_OFFLINE": "1",     # 뉴스 DEMO
    "CATCH_UP": "0",
    "LLM_ENABLED": "0",      # Claude API 호출 없음 → 규칙 기반 산출 검증 (LLM 경로는 아래에서 가짜 응답으로 검증)
    "HR_REG_PATH": str(Path(__file__).resolve().parent / "sample_regulations.json"),  # 예시 매핑으로 고정 검증
})
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")  # Windows 콘솔(cp949)에서도 ✅/❌ 출력

from backend import db  # noqa: E402
from backend.briefing import run_job  # noqa: E402
from backend.utils import as_list, dig  # noqa: E402

results = []


def check(name, cond, detail=""):
    results.append(bool(cond))
    print(f"{'✅' if cond else '❌'} {name}" + (f" — {detail}" if detail else ""))


print(f"[테스트 DB] {TMP}\n")

# 1. 안전 파싱 (CLAUDE.md 1번)
single = {"LawSearch": {"law": {"법령명한글": "근로기준법"}}}
check("dig/as_list: 단건 dict 응답을 list로 통일", len(as_list(dig(single, "LawSearch", "law"))) == 1)
check("dig: 없는 경로는 default", dig({"a": None}, "a", "b", default="X") == "X")
check("as_list: None → []", as_list(None) == [])

# 2. DB 자동 생성 (2번)
db.init_db()
with db.conn() as c:
    tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
check("테이블 자동 생성", {"items", "law_snapshots", "actions", "briefings", "job_runs", "logs"} <= tables, ", ".join(sorted(tables)))

# 3. 법령 레이더 (3번)
r1 = run_job("radar")
changes = r1["result"]["changes"]
levels = {c["meta"]["law_name"]: c["level"] for c in changes}
check("레이더 1차 실행 성공", r1["status"] == "success", r1["message"])
check("근로기준법 → 🔴 (사규 연결 + 시행 90일 이내)", levels.get("근로기준법") == "red", str(levels))
check("일·가정 양립법 → 🟡 (시행 90일 이후)", any(v == "yellow" for k, v in levels.items() if "양립" in k))
check("산업안전보건법 → 🟢 (연결 사규 없음)", levels.get("산업안전보건법") == "green")
check("오래된 개정은 기준선만 저장 (알림 없음)", "최저임금법" not in levels and r1["result"]["baseline"] >= 1)
actions = db.list_actions("pending")
check("🔴 항목 액션 자동 등록", len(actions) >= 1, f"{len(actions)}건 · 기한 {actions[0]['due'] if actions else '-'}")

r2 = run_job("radar")
check("레이더 2차 실행: 변경 없음 (diff 기반, 중복 알림 없음)", len(r2["result"]["changes"]) == 0)
check("액션 중복 등록 없음", len(db.list_actions("pending")) == len(actions))

# 4. 브리핑 5종
for job in ["news", "ai", "labor", "weekly", "hiring"]:
    r = run_job(job)
    ok_ = r["status"] == "success"
    path = Path(r["result"]["file_path"]) if ok_ else None
    check(f"브리핑 {job} 생성·파일 저장", ok_ and path.exists(), path.name if path else r["message"])

news = db.latest_briefing("news")["body_md"]
check("Daily News에 오늘의 법령 레이더 알림 포함", "오늘의 법령 레이더" in news)
check("모든 뉴스 항목에 출처 링크", news.count("](http") >= 3)
labor = db.latest_briefing("labor")["body_md"]
check("노무 학습: 관련 사규·체크 질문 포함", "관련 사규" in labor and "체크 질문" in labor)
check("DEMO 데이터는 (DEMO) 표기", "(DEMO)" in labor)
weekly = db.latest_briefing("weekly")["body_md"]
check("금요 브리핑: 요약표·액션 진척 포함", "한 주 요약" in weekly and "액션 진척" in weekly)

# 고도화 2: CEO 보고용 1페이지 HTML
from backend.ceo_report import render_weekly_html  # noqa: E402
evil = {"since": "2026-11-21", "generated": "2026-11-28", "counts": {"news": 1},
        "lv": {"red": 1, "yellow": 0, "green": 0}, "pending": [],
        "news": [{"title": "<script>alert(1)</script>", "link": "javascript:alert(1)", "source": "x"}],
        "radar": [{"title": "<b>x</b>", "link": "https://www.law.go.kr/a", "summary": "s", "level": "red",
                   "meta": {"regs": ["취업규칙 <i>"]}}]}
html_out = render_weekly_html(evil)
check("CEO HTML: 특수문자 이스케이프", "<script>alert" not in html_out and "&lt;script&gt;" in html_out)
check("CEO HTML: javascript: 링크 차단", "javascript:alert" not in html_out and 'href="#"' in html_out)
check("CEO HTML: http(s) 링크 유지", "https://www.law.go.kr/a" in html_out)
r_w = run_job("weekly")
ceo_path = Path(r_w["result"].get("ceo_html", ""))
check("CEO HTML: 주간 실행 시 파일 저장", ceo_path.exists() and "주간 HR 보고" in ceo_path.read_text(encoding="utf-8"),
      ceo_path.name)

before = len(db.recent_items("news", 100))
run_job("news")
check("뉴스 재수집 시 중복 적재 없음", len(db.recent_items("news", 100)) == before)

# 5. API 표준 JSON (4번)
try:
    from fastapi.testclient import TestClient
    from backend.main import app

    with TestClient(app) as client:
        h = client.get("/api/health").json()
        check("/api/health 표준 JSON", h["status"] == "success" and "timestamp" in h and h["data"]["scheduler_running"])
        d = client.get("/api/dashboard").json()
        check("/api/dashboard 표준 JSON", d["status"] == "success" and "stats" in d["data"])
        aid = d["data"]["actions"][0]["id"]
        p = client.patch(f"/api/actions/{aid}", json={"status": "doing"}).json()
        check("액션 상태 변경 API", p["data"]["status"] == "doing")
        s = client.get("/api/search", params={"q": "근로기준법"}).json()
        check("누적 DB 검색 API", s["status"] == "success" and len(s["data"]) >= 1)
        # 고도화 3: 카테고리·기간 필터
        s2 = client.get("/api/search", params={"category": "news"}).json()
        check("검색: 검색어 없이 카테고리 필터만", s2["status"] == "success" and len(s2["data"]) >= 1
              and all(x["category"] == "news" for x in s2["data"]))
        s3 = client.get("/api/search", params={"q": "근로기준법", "category": "radar"}).json()
        check("검색: 검색어+카테고리 조합", all(x["category"] == "radar" for x in s3["data"]))
        from backend.utils import now as _now
        today_s = _now().date().isoformat()
        s4 = client.get("/api/search", params={"from": today_s, "to": today_s}).json()
        check("검색: 기간 필터(오늘 수집분)", s4["status"] == "success" and len(s4["data"]) >= 1)
        s5 = client.get("/api/search", params={"from": "2000-01-01", "to": "2000-01-02"}).json()
        check("검색: 기간 필터(범위 밖은 0건)", s5["status"] == "success" and s5["data"] == [])
        bad_d = client.get("/api/search", params={"from": "2026/11/28"})
        check("검색: 잘못된 날짜 → 400 + error JSON", bad_d.status_code == 400 and bad_d.json()["status"] == "error")
        bad_c = client.get("/api/search", params={"category": "nope"})
        check("검색: 잘못된 카테고리 → 400", bad_c.status_code == 400)
        bad = client.post("/api/run/unknown")
        check("잘못된 작업명 → 404 + error JSON", bad.status_code == 404 and bad.json()["status"] == "error")
        idx = client.get("/")
        check("대시보드 HTML 응답", idx.status_code == 200 and "myHRRadar" in idx.text)

        # 고도화 4: 기한 7일 이내 액션 경고 (완료·8일 이후 제외)
        from datetime import timedelta as _td
        from backend.utils import now as _now
        _t0 = _now().date()
        db.add_action("test-due-soon", "7일 이내 테스트", "테스트 규정", "red", (_t0 + _td(days=3)).isoformat())
        db.add_action("test-due-far", "8일 이후 테스트", "테스트 규정", "red", (_t0 + _td(days=8)).isoformat())
        db.add_action("test-due-done", "완료 테스트", "테스트 규정", "red", (_t0 + _td(days=2)).isoformat())
        _done_id = next(a["id"] for a in db.list_actions() if a["title"] == "완료 테스트")
        client.patch(f"/api/actions/{_done_id}", json={"status": "done"})
        _due = [a["title"] for a in client.get("/api/dashboard").json()["data"]["due_soon"]]
        check("기한 7일 이내 액션만 due_soon에 포함", "7일 이내 테스트" in _due and "8일 이후 테스트" not in _due and "완료 테스트" not in _due, str(_due))
except ImportError as e:
    check("FastAPI TestClient 사용 가능", False, f"{e} (pip install httpx)")

# 7. 1단계 고도화: 판례 품질 · LLM 보강(가짜 응답) · 놓친 작업 보충 · 운영 경고
from backend import briefing as _b, collectors as _col, llm as _llm  # noqa: E402
from backend.utils import now as _now2  # noqa: E402

check("LLM 미설정 시 OFF·호출 안 함", _llm.mode() == "OFF" and _llm.enrich_news([{"title": "t"}]) is None)
from backend import config as _cfg  # noqa: E402
import json as _json  # noqa: E402
import subprocess as _sp  # noqa: E402


class _R:
    def __init__(self, out, rc=0):
        self.stdout, self.stderr, self.returncode = out, "", rc


_saved = (_cfg.LLM_ENABLED, _cfg.LLM_BACKEND, _cfg.CLAUDE_CLI, _sp.run)
_calls = []
try:
    _cfg.LLM_ENABLED, _cfg.LLM_BACKEND, _cfg.CLAUDE_CLI = True, "claude_cli", __file__  # 존재하는 파일을 실행 파일로 가정
    _sp.run = lambda cmd, **kw: (_calls.append((cmd, kw)), _R(_json.dumps(
        {"type": "result", "subtype": "success", "is_error": False, "structured_output": {"ok": "yes"}})))[1]
    got = _llm.ask_json("sys", "user", {"type": "object"}, "test")
    cmd, kw = _calls[0]
    check("구독 방식: structured_output 반환", got == {"ok": "yes"})
    check("구독 방식: 도구·MCP·세션 저장 끔, 스키마 전달",
          all(x in cmd for x in ("-p", "--json-schema", "--strict-mcp-config", "--no-session-persistence"))
          and cmd[cmd.index("--tools") + 1] == "")
    check("구독 방식: API 키를 하위 프로세스에 넘기지 않음",
          "ANTHROPIC_API_KEY" not in kw["env"] and kw["cwd"] != str(Path(__file__).resolve().parent.parent))
    _sp.run = lambda cmd, **kw: _R(_json.dumps({"type": "result", "subtype": "error_max_turns", "is_error": True}))
    check("구독 방식: 오류 응답이면 None(폴백)", _llm.ask_json("s", "u", {"type": "object"}, "test") is None)
    _sp.run = lambda cmd, **kw: _R("not json", 1)
    check("구독 방식: 출력 해석 실패면 None(폴백)", _llm.ask_json("s", "u", {"type": "object"}, "test") is None)
    check("구독 방식: 모드 표시", _llm.mode() == "ON (Claude 구독)")
finally:
    _cfg.LLM_ENABLED, _cfg.LLM_BACKEND, _cfg.CLAUDE_CLI, _sp.run = _saved

check("병합 사건명 중복 제거", _b.clean_case_name("임금·임금·손해배상") == "임금·손해배상")

_orig_search = _col.search_precedents
_old = (_now2().date().replace(year=_now2().year - 30)).strftime("%Y%m%d")
_new = _now2().date().strftime("%Y%m%d")


def _fake_precs(q, display=3):
    return [
        {"case_id": f"o-{q}", "case_name": f"{q} 옛 사건", "case_no": f"OLD-{q}", "date": _old,
         "court": "고등법원", "kind": "", "link": "https://www.law.go.kr/x", "source": "테스트"},
        {"case_id": f"n-{q}", "case_name": f"{q} 사건·{q} 사건", "case_no": f"NEW-{q}", "date": _new,
         "court": "대법원", "kind": "", "link": "https://www.law.go.kr/y", "source": "테스트"},
    ]


_col.search_precedents = _fake_precs
try:
    picked = _b.collect_precedents(["가", "나", "다"], per_query=3, total=2)
finally:
    _col.search_precedents = _orig_search
check("판례: 오래된 판례 제외", all(not p["meta"]["case_no"].startswith("OLD") for p in picked))
check("판례: total 상한 적용", len(picked) == 2, str(len(picked)))
check("판례: 사건명 정리 반영", picked[0]["title"] == "가 사건")

r_l = run_job("labor")
lab = db.latest_briefing("labor")["body_md"]
check("노무 학습: 9건 이하 · 체크리스트 2개 이상", r_l["status"] == "success" and r_l["result"]["item_count"] <= 9
      and lab.count("  - [ ] ") >= 2 * max(1, r_l["result"]["item_count"]))

_orig_news, _orig_labor, _orig_ai = _llm.enrich_news, _llm.enrich_ai, _llm.enrich_labor
_llm.enrich_news = lambda items: {"three_line_summary": ["요약1", "요약2", "요약3"],
                                  "picks": [{"index": 1, "section": "경제", "background": "배경문장",
                                             "impact": "영향문장", "outlook": "전망문장"},
                                            {"index": 999, "section": "국내", "background": "x", "impact": "x",
                                             "outlook": "x"}]}
_llm.enrich_ai = lambda items: {"three_line_summary": ["a"], "points": [
    {"task": "채용 공고 초안", "how": "AI로 초안 작성", "horizon": "바로 적용", "related": [1, 99], "caution": ""}]}
_llm.enrich_labor = lambda precs: {"cards": [{"index": 1, "issue": "쟁점문장", "lesson": "시사점문장",
                                              "questions": ["질문A?", "질문B?"], "reg_fit": []}]}
try:
    run_job("news"); run_job("ai"); run_job("labor")
finally:
    _llm.enrich_news, _llm.enrich_ai, _llm.enrich_labor = _orig_news, _orig_ai, _orig_labor
nb = db.latest_briefing("news")["body_md"]
check("News LLM 보강: 3줄 요약·배경·영향·전망·출처 링크", all(k in nb for k in ("3줄 요약", "배경문장", "영향문장", "전망문장"))
      and "](http" in nb)
check("News LLM 보강: 범위 밖 index는 무시", nb.count("### ") == 1)
check("News에 쇼츠 대본 없음", "쇼츠" not in nb and "대본" not in nb)
ab = db.latest_briefing("ai")["body_md"]
check("AI 업무 적용 포인트(LLM)", "채용 공고 초안" in ab and "근거 기사 1번" in ab and "99번" not in ab)
lb = db.latest_briefing("labor")["body_md"]
check("노무 LLM 보강: 쟁점·시사점·맞춤 질문, 약한 사규 제외", "쟁점문장" in lb and "- [ ] 질문A?" in lb
      and lb.split("### 2.")[0].count("직접 연결 사규 없음") == 1)

try:
    from backend import main as _main
    from datetime import datetime as _dt, timedelta as _td2
    from backend.utils import KST as _KST

    _n = _dt(2026, 12, 1, 10, 0, tzinfo=_KST)  # 화요일 10:00
    check("보충: 월요일 채용 보고 예정 시각 계산", _main.last_due("hiring", _n) == _dt(2026, 11, 30, 9, 0, tzinfo=_KST))
    with db.conn() as c:
        c.execute("DELETE FROM job_runs")
        c.execute("INSERT INTO job_runs (job, started_at, status) VALUES ('hiring','2026-11-28 09:00:00','success')")
        c.execute("INSERT INTO job_runs (job, started_at, status) VALUES ('labor','2026-11-26 09:00:01','success')")
    missed = _main.missed_jobs(_n)
    check("보충: 며칠 꺼져 있어도 놓친 작업 감지(오늘 외)", "hiring" in missed and "labor" not in missed, str(missed))
    with db.conn() as c:
        c.execute("INSERT INTO job_runs (job, started_at, status, message) VALUES ('ai', ?, 'error', 'boom')",
                  (_now2().strftime("%Y-%m-%d %H:%M:%S"),))
    from backend.utils import log as _log
    _log("LLM 연결 실패(네트워크) → 규칙 기반 폴백", "test", "Claude API")
    kinds = {a["kind"] for a in _main.ops_alerts()}
    check("운영 경고: 실패·LLM 폴백 집계", {"error", "llm"} <= kinds, str(kinds))
except ImportError as e:
    check("main 모듈 import", False, str(e))

# 6. 로그 포맷
log_row = db.recent_logs(1)[0]
check("로그 저장 ([시간] 메시지 - 위치(출처))", all(log_row[k] for k in ("ts", "message", "location", "source")))

# ---------- 소급 수집(백필) ----------
from datetime import date as _date  # noqa: E402
from backend import backfill as _bf, collectors as _col  # noqa: E402

_saved_bf = (_bf.news_range, _col._law_api, _bf.PAUSE)
try:
    _bf.PAUSE = 0
    _bf.news_range = lambda q, s, e, limit=10: [
        {"title": f"{q} 육아휴직 제도 개편 {s} - 테스트일보", "link": f"https://example.com/{q}/{s}",
         "source": "테스트일보", "published": f"{s} 10:00", "date": s}]

    def _fake_law_api(params):
        if params["target"] == "law":
            return {"LawSearch": {"totalCnt": "2", "law": [
                {"법령명한글": "근로기준법 시행령", "법령ID": "9001", "법령일련번호": "777001",
                 "공포일자": "20261105", "시행일자": "20261105", "제개정구분명": "일부개정"},
                {"법령명한글": "가정보호심판규칙", "법령ID": "9002", "법령일련번호": "777002",
                 "공포일자": "20261103", "시행일자": "20261103"}]}}, None
        return {"PrecSearch": {"prec": [{"사건번호": "2026다9999", "사건명": "해고무효확인·해고무효확인",
                                         "선고일자": "2026.11.06", "법원명": "대법원"}]}}, None
    _col._law_api = _fake_law_api
    briefs_before = len(db.list_briefings(limit=999))
    r = _bf.run_backfill(_date(2026, 11, 1), _date(2026, 11, 14))
    hits = r["laws"]["watched_hits"]
    check("백필: 공포 법령 전체 중 감시 법령(시행령 포함)만 판정",
          r["laws"]["total_promulgated"] == 2 and len(hits) == 1 and hits[0]["meta"]["law_name"] == "근로기준법 시행령")
    bf_items = [x for x in db.search_items("", 500) if x["meta"].get("backfill")]
    check("백필: 소급 표시·기준일(발행·공포·선고일)로 적재",
          bool(bf_items) and all(x["meta"].get("backfilled_at") for x in bf_items)
          and any(x["category"] == "radar" and x["collected_at"].startswith("2026-11-05") for x in bf_items)
          and any(x["category"] == "prec" and x["collected_at"].startswith("2026-11-06") for x in bf_items))
    check("백필: 뉴스 3개 분야 적재·사규 태깅", all(r["news"][c]["new"] > 0 for c in ("news", "ai", "hiring"))
          and sum(v["regs_tagged"] for v in r["news"].values()) > 0)
    check("백필: 법령 스냅샷·과거 브리핑은 만들지 않음",
          db.last_snapshot("9001") is None and len(db.list_briefings(limit=999)) == briefs_before)
    check("백필: 기간 요약 리포트 생성",
          Path(r["report"]).exists() and "소급 수집 리포트" in Path(r["report"]).read_text(encoding="utf-8"))
    r2 = _bf.run_backfill(_date(2026, 11, 1), _date(2026, 11, 14))
    check("백필: 재실행해도 중복 적재 없음", sum(v["new"] for v in r2["news"].values()) == 0 and r2["precs"]["new"] == 0)
    check("최근 항목 조회는 소급분보다 실시간 수집분 우선", not db.recent_items("news", 1)[0]["meta"].get("backfill"))
finally:
    _bf.news_range, _col._law_api, _bf.PAUSE = _saved_bf

print(f"\n결과: {sum(results)}/{len(results)} 통과")
sys.exit(0 if all(results) else 1)

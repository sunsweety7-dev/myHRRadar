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
    "HR_REG_PATH": str(Path(__file__).resolve().parent / "sample_regulations.json"),  # 예시 매핑으로 고정 검증
})
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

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

# 6. 로그 포맷
log_row = db.recent_logs(1)[0]
check("로그 저장 ([시간] 메시지 - 위치(출처))", all(log_row[k] for k in ("ts", "message", "location", "source")))

print(f"\n결과: {sum(results)}/{len(results)} 통과")
sys.exit(0 if all(results) else 1)

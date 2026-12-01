"""myHRRadar FastAPI 백엔드
- 정기 브리핑 5종(MOM 제외) + 법령 레이더를 BackgroundScheduler로 24시간 자동 실행
- 표준 JSON 응답 {"status","data","timestamp"} (CLAUDE.md 4번 룰)
실행: python -m uvicorn backend.main:app --reload --port 8002
"""
import re
import threading
from contextlib import asynccontextmanager
from datetime import timedelta

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import collectors, db
from .briefing import BUILDERS, run_job
from . import llm
from .config import BRIEFINGS, CATCH_UP, CATCH_UP_DAYS, FRONT_DIR, JOB_LABELS, SCHEDULE
from .utils import KST, fail, log, now, ok, parse_ymd

DOW = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
DOW_KO = {"mon": "월", "tue": "화", "wed": "수", "thu": "목", "fri": "금", "sat": "토", "sun": "일", "*": "매일"}
JOB_ORDER = ["radar", "news", "ai", "hiring", "labor", "weekly"]  # 레이더가 먼저 돌아야 브리핑에 알림이 실림

scheduler = BackgroundScheduler(timezone=KST)


def last_due(job: str, n=None):
    """가장 최근에 '이미 돌았어야 하는' 예정 시각. CATCH_UP_DAYS 안에 없으면 None."""
    n = n or now()
    dow, h, m = SCHEDULE[job]
    for back in range(CATCH_UP_DAYS + 1):
        d = n - timedelta(days=back)
        if dow != "*" and DOW.index(dow) != d.weekday():
            continue
        sched = d.replace(hour=h, minute=m, second=0, microsecond=0)
        if sched <= n:
            return sched
    return None


def missed_jobs(n=None) -> list[str]:
    """마지막 예정 시각 이후 성공 기록이 없는 작업 (PC·서버가 꺼져 있던 기간 보충용).
    여러 날을 놓쳤어도 작업당 1회만 돈다 (브리핑은 실행 시점 기준으로 최신 내용을 모은다)."""
    out = []
    for job in JOB_ORDER:
        due = last_due(job, n)
        if due is None:
            continue
        last = db.last_run(job, "success")
        if last and last["started_at"] >= due.strftime("%Y-%m-%d %H:%M:%S"):
            continue
        out.append(job)
    return out


def ops_alerts() -> list[dict]:
    """대시보드 상단 운영 경고: 놓친 작업 · 마지막 실행 오류 · 24시간 내 DEMO/LLM 폴백."""
    alerts = []
    for job in missed_jobs():
        due = last_due(job)
        alerts.append({"level": "warn", "kind": "missed",
                       "text": f"{JOB_LABELS[job]} 미실행 (예정 {due.strftime('%m-%d %H:%M')})"})
    for job in JOB_ORDER:
        last = db.last_run(job)
        if last and last["status"] == "error":
            alerts.append({"level": "error", "kind": "error",
                           "text": f"{JOB_LABELS[job]} 실패 · {last['started_at'][5:16]} · {last['message'] or ''}"})
    since = (now() - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S")
    for kind, pattern, label in (("demo", "%DEMO 폴백%", "DEMO 데이터로 대체"),
                                 ("llm", "%LLM%폴백%", "LLM 보강 실패 → 규칙 기반 산출")):
        n_ = db.count_logs_since(since, pattern)
        if n_:
            alerts.append({"level": "warn", "kind": kind, "text": f"최근 24시간 {label} {n_}건 (로그 확인)"})
    return alerts


def catch_up() -> None:
    jobs = missed_jobs()
    if jobs:
        log(f"놓친 작업 보충 실행: {', '.join(JOB_LABELS[j] for j in jobs)}", "main.catch_up", "ops-monitor")
    for job in jobs:
        run_job(job)


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    for job, (dow, h, m) in SCHEDULE.items():
        scheduler.add_job(run_job, CronTrigger(day_of_week=dow, hour=h, minute=m, timezone=KST),
                          args=[job], id=job, replace_existing=True,
                          misfire_grace_time=3600, coalesce=True, max_instances=1)
    scheduler.start()
    log(f"스케줄러 시작 · 작업 {len(SCHEDULE)}개 · 법령 API {collectors.law_mode()}", "main.lifespan", "scheduler")
    if CATCH_UP:
        threading.Thread(target=catch_up, daemon=True).start()
    yield
    scheduler.shutdown(wait=False)
    log("스케줄러 종료", "main.lifespan", "scheduler")


app = FastAPI(title="myHRRadar", description="HR Intelligence Radar · 정기 브리핑 + 법령 레이더", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=FRONT_DIR), name="static")


@app.exception_handler(Exception)
async def unhandled(_, exc: Exception):
    log(f"처리되지 않은 오류: {type(exc).__name__}", "main.unhandled", "api")
    return JSONResponse(status_code=500, content=fail(f"{type(exc).__name__}"))


# ---------------- 화면 ----------------
@app.get("/", include_in_schema=False)
def index():
    return FileResponse(FRONT_DIR / "index.html")


# ---------------- 운영 상태 (ops-monitor) ----------------
def _schedule_rows() -> list[dict]:
    rows = []
    for job in JOB_ORDER:
        dow, h, m = SCHEDULE[job]
        sj = scheduler.get_job(job) if scheduler.running else None
        last = db.last_run(job)
        rows.append({
            "job": job,
            "label": JOB_LABELS[job],
            "group": BRIEFINGS.get(job, {}).get("group", "radar"),
            "dow": dow, "dow_ko": DOW_KO[dow], "time": f"{h:02d}:{m:02d}",
            "next_run": sj.next_run_time.strftime("%Y-%m-%d %H:%M") if sj and sj.next_run_time else None,
            "last_status": last["status"] if last else None,
            "last_run": last["started_at"] if last else None,
            "last_message": last["message"] if last else None,
        })
    return rows


@app.get("/api/health")
def health():
    rows = _schedule_rows()
    missed = missed_jobs()
    errors = [r["job"] for r in rows if r["last_status"] == "error"]
    return ok({
        "scheduler_running": scheduler.running,
        "law_api_mode": collectors.law_mode(),
        "jobs": rows,
        "missed_today": missed,   # 하위 호환 키: 실제로는 '마지막 예정분 이후 미실행' 전체
        "errors": errors,
        "llm_mode": llm.mode(),
        "healthy": scheduler.running and not missed and not errors,
    })


# ---------------- 대시보드 ----------------
@app.get("/api/dashboard")
def dashboard():
    day_start = now().strftime("%Y-%m-%d 00:00:00")
    today_counts = db.count_items_since(day_start)
    pending = db.list_actions("pending")
    # 기한 7일 이내(오늘 포함) · 완료 제외 → 대시보드 상단 경고
    today = now().date()
    due_soon = []
    for a in pending:
        d = parse_ymd(a.get("due"))
        if d and today <= d <= today + timedelta(days=7):
            due_soon.append({**a, "d_day": (d - today).days})
    radar = db.recent_items("radar", 12)
    rows = _schedule_rows()
    upcoming = sorted([r for r in rows if r["next_run"]], key=lambda r: r["next_run"])
    latest = {}
    for t in BUILDERS:
        b = db.latest_briefing(t)
        latest[t] = {**BRIEFINGS[t], "type": t, "briefing": b}
    return ok({
        "mode": collectors.law_mode(),
        "scheduler_running": scheduler.running,
        "stats": {
            "today_new": sum(today_counts.values()),
            "today_by_category": today_counts,
            "red_open": sum(1 for a in pending if a["level"] == "red"),
            "actions_pending": len(pending),
            "next_job": upcoming[0] if upcoming else None,
        },
        "briefings": latest,
        "radar": radar,
        "due_soon": due_soon,
        "alerts": ops_alerts(),
        "llm_mode": llm.mode(),
        "actions": db.list_actions(),
        "schedule": rows,
        "logs": db.recent_logs(40),
    })


# ---------------- 브리핑 ----------------
@app.get("/api/briefings")
def briefings(type: str | None = None, limit: int = 20):
    return ok(db.list_briefings(type, limit))


@app.get("/api/briefings/latest/{btype}")
def latest_briefing(btype: str):
    if btype not in BUILDERS:
        raise HTTPException(404, "unknown briefing type")
    return ok(db.latest_briefing(btype))


@app.post("/api/run/{job}")
def run_now(job: str):
    if job not in SCHEDULE:
        return JSONResponse(status_code=404, content=fail(f"알 수 없는 작업: {job}"))
    result = run_job(job)
    if result["status"] != "success":
        return JSONResponse(status_code=500, content=fail(result["message"], result))
    data = {k: v for k, v in result.items() if k != "result"}
    data["summary"] = (result["result"].get("title") if job != "radar"
                       else f"변경 {len(result['result']['changes'])}건")
    return ok(data)


# ---------------- 레이더·액션·검색 ----------------
@app.get("/api/radar")
def radar(limit: int = 30):
    return ok(db.recent_items("radar", limit))


class ActionPatch(BaseModel):
    status: str | None = None
    owner: str | None = None


@app.get("/api/actions")
def actions(status: str | None = None):
    return ok(db.list_actions(status))


@app.patch("/api/actions/{action_id}")
def patch_action(action_id: int, body: ActionPatch):
    if body.status and body.status not in ("open", "doing", "done"):
        return JSONResponse(status_code=400, content=fail("status는 open/doing/done 중 하나"))
    row = db.update_action(action_id, body.status, body.owner)
    if not row:
        return JSONResponse(status_code=404, content=fail("액션 없음"))
    log(f"액션 #{action_id} 상태 변경 → {row['status']}", "main.patch_action", "dashboard")
    return ok(row)


CATEGORIES = ("news", "ai", "hiring", "prec", "radar")


@app.get("/api/search")
def search(q: str = "", category: str | None = None,
           date_from: str | None = Query(None, alias="from"), date_to: str | None = Query(None, alias="to"),
           limit: int = 30):
    q = q.strip()
    for v in (date_from, date_to):
        if v and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
            return JSONResponse(status_code=400, content=fail("날짜는 YYYY-MM-DD 형식이어야 합니다"))
    if category and category not in CATEGORIES:
        return JSONResponse(status_code=400, content=fail(f"카테고리는 {'/'.join(CATEGORIES)} 중 하나"))
    if not (q or category or date_from or date_to):
        return ok([])
    return ok(db.search_items(q, min(max(limit, 1), 100), category, date_from, date_to))


@app.get("/api/logs")
def logs(limit: int = 50):
    return ok(db.recent_logs(limit))

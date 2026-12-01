"""SQLite 적재 허브 (CLAUDE.md 2번 룰). 테이블은 자동 생성된다."""
import json
import sqlite3
from contextlib import contextmanager

from .config import DB_PATH
from .utils import now_str

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid TEXT UNIQUE NOT NULL,
    category TEXT NOT NULL,          -- news / ai / hiring / prec / radar
    title TEXT NOT NULL,
    link TEXT,
    source TEXT,
    published TEXT,
    summary TEXT,
    level TEXT,                      -- red / yellow / green / NULL
    meta TEXT,                       -- JSON (관련 사규 등)
    collected_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_items_cat ON items(category, collected_at);

CREATE TABLE IF NOT EXISTS law_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    law_key TEXT NOT NULL,
    law_name TEXT NOT NULL,
    mst TEXT NOT NULL,
    promulgated TEXT,
    effective TEXT,
    change_type TEXT,
    source TEXT,
    captured_at TEXT NOT NULL,
    UNIQUE(law_key, mst)
);

CREATE TABLE IF NOT EXISTS actions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_uid TEXT NOT NULL,
    title TEXT NOT NULL,
    regulation TEXT,
    level TEXT,
    owner TEXT,
    due TEXT,
    status TEXT NOT NULL DEFAULT 'open',   -- open / doing / done
    created_at TEXT NOT NULL,
    UNIQUE(item_uid, regulation)
);

CREATE TABLE IF NOT EXISTS briefings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    type TEXT NOT NULL,
    title TEXT NOT NULL,
    body_md TEXT NOT NULL,
    item_count INTEGER DEFAULT 0,
    file_path TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS job_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,                  -- running / success / error
    message TEXT
);

CREATE TABLE IF NOT EXISTS logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    message TEXT NOT NULL,
    location TEXT,
    source TEXT
);
"""


@contextmanager
def conn():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB_PATH, timeout=10)
    c.row_factory = sqlite3.Row
    try:
        yield c
        c.commit()
    finally:
        c.close()


def init_db() -> None:
    with conn() as c:
        c.executescript(SCHEMA)


def _row(r) -> dict:
    d = dict(r)
    if "meta" in d:
        try:
            d["meta"] = json.loads(d["meta"]) if d["meta"] else {}
        except (TypeError, ValueError):
            d["meta"] = {}
    return d


# ---------- items ----------
def insert_item(item: dict) -> bool:
    """중복이면 False. (INSERT OR IGNORE)"""
    with conn() as c:
        cur = c.execute(
            """INSERT OR IGNORE INTO items
               (uid, category, title, link, source, published, summary, level, meta, collected_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (item["uid"], item["category"], item["title"], item.get("link"), item.get("source"),
             item.get("published"), item.get("summary"), item.get("level"),
             json.dumps(item.get("meta") or {}, ensure_ascii=False), item.get("collected_at") or now_str()),
        )
        return cur.rowcount == 1


def items_since(category: str | None, since: str, limit: int = 50) -> list[dict]:
    sql = "SELECT * FROM items WHERE collected_at >= ?"
    args: list = [since]
    if category:
        sql += " AND category = ?"
        args.append(category)
    sql += " ORDER BY collected_at DESC, id DESC LIMIT ?"
    args.append(limit)
    with conn() as c:
        return [_row(r) for r in c.execute(sql, args)]


def recent_items(category: str, limit: int = 10) -> list[dict]:
    with conn() as c:
        return [_row(r) for r in c.execute(
            "SELECT * FROM items WHERE category=? ORDER BY collected_at DESC, id DESC LIMIT ?", (category, limit))]


def search_items(q: str = "", limit: int = 30, category: str | None = None,
                 date_from: str | None = None, date_to: str | None = None) -> list[dict]:
    """누적 DB 검색. 검색어·카테고리·수집일(YYYY-MM-DD, 양끝 포함) 조건을 자유롭게 조합한다."""
    sql = "SELECT * FROM items WHERE 1=1"
    args: list = []
    if q:
        like = f"%{q}%"
        sql += " AND (title LIKE ? OR summary LIKE ?)"
        args += [like, like]
    if category:
        sql += " AND category = ?"
        args.append(category)
    if date_from:
        sql += " AND collected_at >= ?"
        args.append(f"{date_from} 00:00:00")
    if date_to:
        sql += " AND collected_at <= ?"
        args.append(f"{date_to} 23:59:59")
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(limit)
    with conn() as c:
        return [_row(r) for r in c.execute(sql, args)]


def count_items_since(since: str) -> dict:
    with conn() as c:
        rows = c.execute(
            "SELECT category, COUNT(*) n FROM items WHERE collected_at >= ? GROUP BY category", (since,))
        return {r["category"]: r["n"] for r in rows}


# ---------- law snapshots ----------
def last_snapshot(law_key: str) -> dict | None:
    with conn() as c:
        r = c.execute("SELECT * FROM law_snapshots WHERE law_key=? ORDER BY id DESC LIMIT 1",
                      (law_key,)).fetchone()
        return dict(r) if r else None


def save_snapshot(law: dict) -> None:
    with conn() as c:
        c.execute(
            """INSERT OR IGNORE INTO law_snapshots
               (law_key, law_name, mst, promulgated, effective, change_type, source, captured_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (law["law_key"], law["law_name"], law["mst"], law.get("promulgated"),
             law.get("effective"), law.get("change_type"), law.get("source"), now_str()),
        )


# ---------- actions ----------
def add_action(item_uid, title, regulation, level, due, owner="HR 담당(미지정)") -> bool:
    with conn() as c:
        cur = c.execute(
            """INSERT OR IGNORE INTO actions (item_uid, title, regulation, level, owner, due, status, created_at)
               VALUES (?,?,?,?,?,?, 'open', ?)""",
            (item_uid, title, regulation, level, owner, due, now_str()),
        )
        return cur.rowcount == 1


def list_actions(status: str | None = None) -> list[dict]:
    sql = "SELECT * FROM actions"
    args: list = []
    if status == "pending":
        sql += " WHERE status != 'done'"
    elif status:
        sql += " WHERE status = ?"
        args.append(status)
    sql += " ORDER BY CASE status WHEN 'done' THEN 1 ELSE 0 END, due ASC"
    with conn() as c:
        return [dict(r) for r in c.execute(sql, args)]


def update_action(action_id: int, status: str | None = None, owner: str | None = None) -> dict | None:
    with conn() as c:
        if status:
            c.execute("UPDATE actions SET status=? WHERE id=?", (status, action_id))
        if owner:
            c.execute("UPDATE actions SET owner=? WHERE id=?", (owner, action_id))
        r = c.execute("SELECT * FROM actions WHERE id=?", (action_id,)).fetchone()
        return dict(r) if r else None


# ---------- briefings ----------
def save_briefing(btype, title, body_md, item_count, file_path) -> int:
    with conn() as c:
        cur = c.execute(
            "INSERT INTO briefings (type, title, body_md, item_count, file_path, created_at) VALUES (?,?,?,?,?,?)",
            (btype, title, body_md, item_count, file_path, now_str()))
        return cur.lastrowid


def latest_briefing(btype: str) -> dict | None:
    with conn() as c:
        r = c.execute("SELECT * FROM briefings WHERE type=? ORDER BY id DESC LIMIT 1", (btype,)).fetchone()
        return dict(r) if r else None


def list_briefings(btype: str | None = None, limit: int = 20) -> list[dict]:
    sql = "SELECT id, type, title, item_count, file_path, created_at FROM briefings"
    args: list = []
    if btype:
        sql += " WHERE type=?"
        args.append(btype)
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(limit)
    with conn() as c:
        return [dict(r) for r in c.execute(sql, args)]


# ---------- job runs (ops-monitor) ----------
def job_start(job: str) -> int:
    with conn() as c:
        return c.execute("INSERT INTO job_runs (job, started_at, status) VALUES (?,?, 'running')",
                         (job, now_str())).lastrowid


def job_end(run_id: int, status: str, message: str = "") -> None:
    with conn() as c:
        c.execute("UPDATE job_runs SET finished_at=?, status=?, message=? WHERE id=?",
                  (now_str(), status, message[:500], run_id))


def last_run(job: str, status: str | None = None) -> dict | None:
    sql = "SELECT * FROM job_runs WHERE job=?"
    args: list = [job]
    if status:
        sql += " AND status=?"
        args.append(status)
    sql += " ORDER BY id DESC LIMIT 1"
    with conn() as c:
        r = c.execute(sql, args).fetchone()
        return dict(r) if r else None


# ---------- logs ----------
def add_log(ts, message, location, source) -> None:
    with conn() as c:
        c.execute("INSERT INTO logs (ts, message, location, source) VALUES (?,?,?,?)",
                  (ts, message, location, source))


def recent_logs(limit: int = 40) -> list[dict]:
    with conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM logs ORDER BY id DESC LIMIT ?", (limit,))]


def count_logs_since(since: str, like: str) -> int:
    with conn() as c:
        return c.execute("SELECT COUNT(*) FROM logs WHERE ts >= ? AND message LIKE ?", (since, like)).fetchone()[0]

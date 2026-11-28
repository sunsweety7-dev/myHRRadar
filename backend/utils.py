"""공통 유틸: 안전 파싱, 표준 JSON 응답, 에이전트 로그 (CLAUDE.md 1·4번 룰)."""
import hashlib
from datetime import date, datetime
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")


def now() -> datetime:
    return datetime.now(KST)


def now_str() -> str:
    return now().strftime("%Y-%m-%d %H:%M:%S")


def dig(data, *keys, default=None):
    """중첩 dict/list에서 안전하게 값을 꺼낸다. 중간에 없으면 default."""
    cur = data
    for key in keys:
        if isinstance(cur, dict):
            cur = cur.get(key)
        elif isinstance(cur, list) and isinstance(key, int) and -len(cur) <= key < len(cur):
            cur = cur[key]
        else:
            return default
        if cur is None:
            return default
    return cur


def as_list(value) -> list:
    """API가 1건이면 dict, 여러 건이면 list로 주는 경우를 통일한다."""
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def uid_of(*parts) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:16]


def parse_ymd(value) -> date | None:
    """'20260115' 또는 '2026-01-15' → date"""
    if not value:
        return None
    digits = "".join(ch for ch in str(value) if ch.isdigit())
    if len(digits) < 8:
        return None
    try:
        return datetime.strptime(digits[:8], "%Y%m%d").date()
    except ValueError:
        return None


def fmt_ymd(value) -> str:
    d = parse_ymd(value)
    return d.isoformat() if d else "-"


def norm_name(name: str) -> str:
    """법령명 비교용: 공백·가운뎃점 차이를 무시."""
    return "".join(ch for ch in (name or "") if ch not in " ·ㆍ•‧")


def ok(data):
    return {"status": "success", "data": data, "timestamp": now_str()}


def fail(message: str, data=None):
    return {"status": "error", "data": data, "message": message, "timestamp": now_str()}


def log(message: str, location: str, source: str = "system") -> str:
    """[시간] 메시지 - 위치(출처) 포맷으로 출력하고 DB에 남긴다."""
    ts = now_str()
    line = f"[{ts}] {message} - {location}({source})"
    print(line, flush=True)
    try:
        from . import db
        db.add_log(ts, message, location, source)
    except Exception:
        pass  # 로그 저장 실패가 본 작업을 막지 않도록
    return line

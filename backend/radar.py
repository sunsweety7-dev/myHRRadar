"""법령 레이더: 법령 버전 diff → 사규 대조 → 🔴🟡🟢 판정 → 액션 등록 (CLAUDE.md 3번 룰)."""
import json
from datetime import timedelta

from . import collectors, db
from .config import REG_PATH, WATCH_LAWS
from .utils import fmt_ymd, log, norm_name, now, parse_ymd, uid_of

LEVEL_ICON = {"red": "🔴", "yellow": "🟡", "green": "🟢"}
RECENT_DAYS = 90  # 최초 기준선 저장 시, 최근 90일 내 공포된 개정은 '최근 개정'으로 평가


def load_regulations() -> list[dict]:
    try:
        return json.loads(REG_PATH.read_text(encoding="utf-8")).get("regulations", [])
    except Exception as e:
        log(f"사규 매핑 로드 실패({type(e).__name__})", "radar.load_regulations", "regulations.json")
        return []


def reg_label(r: dict) -> str:
    return f"{r['regulation']} {r['article']}({r['title']})"


def regs_by_law(law_name: str, regs: list[dict]) -> list[dict]:
    key = norm_name(law_name)
    return [r for r in regs if any(norm_name(l) == key for l in r.get("laws", []))]


def regs_by_text(text: str, regs: list[dict]) -> list[dict]:
    return [r for r in regs if any(k in (text or "") for k in r.get("keywords", []))]


def judge(linked: list[dict], effective) -> str:
    if not linked:
        return "green"
    eff = parse_ymd(effective)
    if eff is None or (eff - now().date()).days <= 90:
        return "red"
    return "yellow"


def action_due(effective) -> str:
    today = now().date()
    eff = parse_ymd(effective)
    due = (eff - timedelta(days=30)) if eff else today + timedelta(days=7)
    if due < today:
        due = today + timedelta(days=7)
    return due.isoformat()


def run_radar() -> dict:
    regs = load_regulations()
    changes, baseline = [], 0
    for name in WATCH_LAWS:
        law = collectors.search_law(name)
        if not law or not law.get("mst"):
            continue
        prev = db.last_snapshot(law["law_key"])
        if prev and prev["mst"] == law["mst"]:
            continue  # 변경 없음 (diff 기준)

        db.save_snapshot(law)
        if prev is None:
            prom = parse_ymd(law.get("promulgated"))
            if not prom or (now().date() - prom).days > RECENT_DAYS:
                baseline += 1
                continue  # 최초 기준선만 저장

        linked = regs_by_law(law["law_name"], regs)
        level = judge(linked, law.get("effective"))
        item = {
            "uid": uid_of("law", law["law_key"], law["mst"]),
            "category": "radar",
            "title": f"[{law['change_type']}] {law['law_name']}",
            "link": law["link"],
            "source": law["source"],
            "published": fmt_ymd(law.get("promulgated")),
            "summary": f"공포 {fmt_ymd(law.get('promulgated'))} · 시행 {fmt_ymd(law.get('effective'))} · 관련 사규 {len(linked)}건",
            "level": level,
            "meta": {
                "law_name": law["law_name"],
                "effective": fmt_ymd(law.get("effective")),
                "change_type": law["change_type"],
                "regs": [reg_label(r) for r in linked],
                "first_seen": prev is None,
            },
        }
        if db.insert_item(item) and level == "red":
            due = action_due(law.get("effective"))
            for r in linked:
                db.add_action(item["uid"], f"{law['law_name']} 개정 반영 검토", reg_label(r), level, due)
        changes.append(item)
        log(f"{LEVEL_ICON[level]} {law['law_name']} 변경 감지 · 관련 사규 {len(linked)}건",
            "radar.run_radar", law["source"])

    log(f"법령 레이더 완료: 감시 {len(WATCH_LAWS)}건 · 변경 {len(changes)}건 · 기준선 {baseline}건 ({collectors.law_mode()})",
        "radar.run_radar", "국가법령정보센터")
    return {"mode": collectors.law_mode(), "watched": len(WATCH_LAWS), "changes": changes, "baseline": baseline}

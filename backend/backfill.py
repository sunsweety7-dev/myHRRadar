"""소급 수집(백필): 가동 전 기간의 뉴스·법령 개정·판례를 같은 규칙으로 수집 → 적재 → 판정한다.

- 실행: python -m backend.backfill --from 2026-11-01 --to 2026-11-27
- 소급 항목은 meta.backfill=True, meta.backfilled_at(실제 수집 시각)으로 표시한다.
  collected_at은 기사 발행일·법령 공포일·판례 선고일(기준일)로 넣어서, 오늘 브리핑·오늘 수집 건수에 섞이지 않게 한다.
- 법령 스냅샷(law_snapshots)은 건드리지 않는다. 실시간 레이더의 diff 기준이 흐트러지지 않도록.
- 과거 날짜의 브리핑은 만들지 않는다(운영 이력처럼 보이지 않게). 대신 기간 요약 리포트 1건을 남긴다.
"""
import argparse
import time
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import quote

import requests

from . import collectors, db
from .briefing import clean_case_name
from .config import BRIEF_DIR, BRIEFINGS, WATCH_LAWS
from .radar import action_due, judge, load_regulations, reg_label, regs_by_law, regs_by_text
from .utils import KST, as_list, dig, fmt_ymd, log, norm_name, now_str, parse_ymd, uid_of

NEWS_CATEGORIES = ("news", "ai", "hiring")
PER_WEEK = 10          # 검색어·주간 구간당 최대 기사 수
PAUSE = 1.0            # 외부 호출 간격(초)
RETRIES = 3            # 뉴스 검색 재시도 횟수
LAW_SUFFIXES = (" 시행령", " 시행규칙")


def _weeks(start: date, end: date):
    """[start, end] 구간을 7일 단위로 자른다 (양끝 포함)."""
    cur = start
    while cur <= end:
        last = min(cur + timedelta(days=6), end)
        yield cur, last
        cur = last + timedelta(days=1)


def _stamp(d: date | None) -> str:
    return f"{d.isoformat()} 09:00:00" if d else now_str()


def _insert(item: dict, basis: date | None) -> bool:
    item.setdefault("meta", {}).update({"backfill": True, "backfilled_at": now_str()})
    item["collected_at"] = _stamp(basis)
    return db.insert_item(item)


# ---------------- 뉴스 (Google News 날짜 범위 검색) ----------------
def news_range(query: str, start: date, end: date, limit: int = PER_WEEK) -> list[dict]:
    q = f"{query} after:{start.isoformat()} before:{(end + timedelta(days=1)).isoformat()}"
    url = f"https://news.google.com/rss/search?q={quote(q)}&hl=ko&gl=KR&ceid=KR:ko"
    root = None
    for attempt in range(RETRIES):
        try:
            res = requests.get(url, headers=collectors.UA, timeout=15)
            res.raise_for_status()
            root = ET.fromstring(res.content)
            break
        except Exception as e:
            if attempt == RETRIES - 1:
                log(f"소급 뉴스 수집 실패({type(e).__name__}): {query} {start}~{end}", "backfill.news_range", "Google News")
                return []
            time.sleep(PAUSE * 3 * (attempt + 1))  # 일시 차단·SSL 끊김은 잠시 뒤 재시도
    out = []
    for it in root.iter("item"):
        title, link = (it.findtext("title") or "").strip(), (it.findtext("link") or "").strip()
        if not title or not link:
            continue
        try:
            pub = parsedate_to_datetime(it.findtext("pubDate") or "").astimezone(KST)
        except (TypeError, ValueError):
            continue
        if not (start <= pub.date() <= end):
            continue  # 검색 연산자가 느슨할 수 있어 기간을 한 번 더 거른다
        out.append({"title": title, "link": link, "source": (it.findtext("source") or "Google News").strip(),
                    "published": pub.strftime("%Y-%m-%d %H:%M"), "date": pub.date()})
        if len(out) >= limit:
            break
    return out


def backfill_news(start: date, end: date, regs: list[dict]) -> dict:
    stats = {}
    for cat in NEWS_CATEGORIES:
        new = tagged = 0
        for q in [q for q in BRIEFINGS[cat]["queries"] if q]:  # 헤드라인 피드(빈 검색어)는 과거 조회 불가
            for ws, we in _weeks(start, end):
                for n in news_range(q, ws, we):
                    matched = regs_by_text(n["title"], regs)
                    item = {"uid": uid_of(cat, n["title"].rsplit(" - ", 1)[0].strip()), "category": cat,
                            "title": n["title"], "link": n["link"], "source": n["source"],
                            "published": n["published"], "summary": "",
                            "level": "yellow" if matched else None,
                            "meta": {"query": q, "regs": [reg_label(r) for r in matched]}}
                    if _insert(item, n["date"]):
                        new += 1
                        tagged += bool(matched)
                time.sleep(PAUSE)
        stats[cat] = {"new": new, "regs_tagged": tagged}
    return stats


# ---------------- 법령 (공포일자 범위 전체 조회 → 감시 법령 판정) ----------------
def _base_name(name: str) -> str:
    for s in LAW_SUFFIXES:
        if name.endswith(s):
            return name[: -len(s)]
    return name


def laws_promulgated(start: date, end: date) -> tuple[list[dict], int]:
    rng = f"{start:%Y%m%d}~{end:%Y%m%d}"
    rows, total, page = [], 0, 1
    while True:
        data, err = collectors._law_api({"target": "law", "ancYd": rng, "display": 100, "page": page})
        if err:
            log(f"소급 법령 조회 실패({err})", "backfill.laws_promulgated", "국가법령정보센터")
            break
        total = int(dig(data, "LawSearch", "totalCnt", default=0) or 0)
        batch = as_list(dig(data, "LawSearch", "law"))
        rows += batch
        if not batch or len(rows) >= total:
            break
        page += 1
        time.sleep(PAUSE)
    return rows, total


def backfill_laws(start: date, end: date, regs: list[dict]) -> dict:
    rows, total = laws_promulgated(start, end)
    watch = {norm_name(w) for w in WATCH_LAWS}
    hits = []
    for x in rows:
        name = x.get("법령명한글") or ""
        base = _base_name(name)
        if norm_name(base) not in watch:
            continue
        linked = regs_by_law(base, regs)
        level = judge(linked, x.get("시행일자"))
        law_key, mst = str(x.get("법령ID") or norm_name(name)), str(x.get("법령일련번호") or "")
        change = x.get("제개정구분명") or "개정"
        item = {
            "uid": uid_of("law", law_key, mst), "category": "radar",
            "title": f"[{change}] {name}", "link": f"https://www.law.go.kr/법령/{quote(name)}",
            "source": "국가법령정보센터", "published": fmt_ymd(x.get("공포일자")),
            "summary": f"공포 {fmt_ymd(x.get('공포일자'))} · 시행 {fmt_ymd(x.get('시행일자'))} · 관련 사규 {len(linked)}건",
            "level": level,
            "meta": {"law_name": name, "effective": fmt_ymd(x.get("시행일자")), "change_type": change,
                     "regs": [reg_label(r) for r in linked], "first_seen": True},
        }
        is_new = _insert(item, parse_ymd(x.get("공포일자")))
        if is_new and level == "red":
            for r in linked:
                db.add_action(item["uid"], f"{name} 개정 반영 검토", reg_label(r), level, action_due(x.get("시행일자")))
        hits.append({**item, "is_new": is_new})
    return {"total_promulgated": total, "watched_hits": hits}


# ---------------- 판례 (선고일자 범위) ----------------
def backfill_precedents(start: date, end: date, regs: list[dict]) -> dict:
    rng = f"{start:%Y%m%d}~{end:%Y%m%d}"
    queries = list(dict.fromkeys(BRIEFINGS["labor"]["queries"] + BRIEFINGS["weekly"]["queries"]))
    new, seen = [], set()
    for q in queries:
        data, err = collectors._law_api({"target": "prec", "query": q, "prncYd": rng, "display": 50, "sort": "ddes"})
        time.sleep(PAUSE)
        if err:
            log(f"소급 판례 조회 실패({err}): {q}", "backfill.backfill_precedents", "국가법령정보센터")
            continue
        for x in as_list(dig(data, "PrecSearch", "prec")):
            case_no = x.get("사건번호") or ""
            if not case_no or case_no in seen:
                continue
            seen.add(case_no)
            name = clean_case_name(x.get("사건명") or "")
            matched = regs_by_text(f"{name} {q}", regs)
            item = {"uid": uid_of("prec", case_no), "category": "prec", "title": name,
                    "link": f"https://www.law.go.kr/판례/({quote(case_no)})", "source": "국가법령정보센터 판례",
                    "published": fmt_ymd(x.get("선고일자")),
                    "summary": f"{x.get('법원명') or ''} {fmt_ymd(x.get('선고일자'))} 선고 · {case_no}",
                    "level": "yellow" if matched else None,
                    "meta": {"query": q, "case_no": case_no, "court": x.get("법원명") or "",
                             "regs": [reg_label(r) for r in matched]}}
            if _insert(item, parse_ymd(x.get("선고일자"))):
                new.append(item)
    return {"new": len(new), "items": new}


# ---------------- 요약 리포트 ----------------
def period_items(start: date, end: date) -> list[dict]:
    """기간 안의 소급 항목 전체 (여러 번 나눠 돌려도 누적 기준으로 집계)."""
    rows = db.search_items("", 100000, date_from=start.isoformat(), date_to=end.isoformat())
    return [r for r in rows if r["meta"].get("backfill")]


def _report(start: date, end: date, total_promulgated: int) -> str:
    names = {"news": "01 Daily News", "ai": "02 AI Briefing", "hiring": "05 채용시장"}
    rows = period_items(start, end)
    by = {c: [r for r in rows if r["category"] == c] for c in ("news", "ai", "hiring", "radar", "prec")}
    tagged = lambda xs: sum(1 for x in xs if x["meta"].get("regs"))  # noqa: E731
    n_news = sum(len(by[c]) for c in NEWS_CATEGORIES)
    hits = sorted(by["radar"], key=lambda h: h["published"] or "")
    reds = [h for h in hits if h["level"] == "red"]
    icon = {"red": "🔴", "yellow": "🟡", "green": "🟢"}
    lines = [
        f"# 소급 수집 리포트 · {start} ~ {end}",
        f"> 가동 전 기간을 같은 수집·판정 규칙으로 소급 적재한 결과예요. 집계 {now_str()}.",
        "> 이 기간의 정기 브리핑은 만들지 않았어요(실제 운영 이력과 구분).", "",
        "## 요약",
        "| 구분 | 결과 |", "|---|---|",
        f"| 뉴스·동향 적재 | {n_news}건 (사규 관련 태깅 {sum(tagged(by[c]) for c in NEWS_CATEGORIES)}건) |",
        f"| 기간 중 공포 법령 전체 | {total_promulgated}건 |",
        f"| 그중 HR 감시 법령 | {len(hits)}건 (🔴 {len(reds)}건) |",
        f"| 노무 판례 (선고일 기준) | {len(by['prec'])}건 |", "",
        "## 분야별 뉴스", "| 브리핑 | 적재 | 사규 관련 |", "|---|---|---|",
        *[f"| {names[c]} | {len(by[c])} | {tagged(by[c])} |" for c in NEWS_CATEGORIES], "",
        "## 법령 레이더 판정",
    ]
    lines += [f"- {icon.get(h['level'], '')} [{h['title']}]({h['link']}) · {h['summary']}"
              + (f" · {', '.join(h['meta']['regs'])}" if h["meta"].get("regs") else "") for h in hits] or ["- 해당 없음"]
    lines += ["", "## 노무 판례"]
    lines += [f"- [{p['title']}]({p['link']}) · {p['summary']}" for p in by["prec"]] or [
        "- 해당 없음 (판례 DB는 선고 후 공개까지 시차가 있어요)"]
    return "\n".join(lines) + "\n"


def run_backfill(start: date, end: date) -> dict:
    db.init_db()
    run_id = db.job_start("backfill")
    try:
        regs = load_regulations()
        laws = backfill_laws(start, end, regs)
        precs = backfill_precedents(start, end, regs)
        news = backfill_news(start, end, regs)
        body = _report(start, end, laws["total_promulgated"])
        path = BRIEF_DIR / f"backfill_{start}_{end}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
        n_news = sum(v["new"] for v in news.values())
        msg = f"소급 {start}~{end}: 뉴스 {n_news} · 법령 {len(laws['watched_hits'])}/{laws['total_promulgated']} · 판례 {precs['new']}"
        db.job_end(run_id, "success", msg)
        log(msg, "backfill.run_backfill", "backfill")
        return {"news": news, "laws": laws, "precs": precs, "report": str(path)}
    except Exception as e:
        db.job_end(run_id, "error", type(e).__name__)
        raise


def main() -> None:
    ap = argparse.ArgumentParser(description="myHRRadar 소급 수집")
    ap.add_argument("--from", dest="start", required=True, help="YYYY-MM-DD")
    ap.add_argument("--to", dest="end", required=True, help="YYYY-MM-DD (포함)")
    a = ap.parse_args()
    start, end = datetime.strptime(a.start, "%Y-%m-%d").date(), datetime.strptime(a.end, "%Y-%m-%d").date()
    r = run_backfill(start, end)
    print(open(r["report"], encoding="utf-8").read())


if __name__ == "__main__":
    main()

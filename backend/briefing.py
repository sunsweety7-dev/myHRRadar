"""정기 브리핑 생성기 (MOM 제외 5종) + 작업 실행 래퍼.
모든 항목에 출처 링크와 '우리 회사 영향(관련 사규)'을 붙인다."""
from datetime import timedelta

from . import ceo_report, collectors, db, llm
from .config import BRIEF_DIR, BRIEFINGS, JOB_LABELS, LABOR_PREC_COUNT, PREC_MAX_AGE_YEARS
from .radar import LEVEL_ICON, load_regulations, reg_label, regs_by_text, run_radar
from .utils import fmt_ymd, log, now, parse_ymd, uid_of

WEEKDAY = "월화수목금토일"

AI_HINTS = [
    ("에이전트", "반복 집계·보고 업무 중 에이전트로 자동화할 후보 점검"),
    ("채용", "서류 스크리닝·면접 질문지 생성 보조 적용 검토"),
    ("교육", "사내 교육 콘텐츠 생성·맞춤 학습 경로 적용 검토"),
    ("규제", "사내 AI 활용 가이드 개정 필요 여부 확인"),
    ("기본법", "AI 관련 법제 변화에 따른 사내 가이드·고지 의무 확인"),
    ("보안", "AI 사용 시 개인정보·기밀 입력 금지 수칙 재공지 검토"),
    ("개인정보", "AI 도구에 임직원 정보 입력 기준 점검"),
    ("생산성", "부서별 AI 활용 사례 수집·공유 채널 운영 검토"),
    ("코딩", "Claude Code 기반 내부 도구 개발 후보 발굴"),
    ("도입", "타사 도입 사례를 우리 업무 프로세스와 비교 검토"),
]


# ---------------- 공통 ----------------
def _today_label() -> str:
    d = now()
    return f"{d.strftime('%Y-%m-%d')} ({WEEKDAY[d.weekday()]})"


def _day_start() -> str:
    return now().strftime("%Y-%m-%d 00:00:00")


def _week_start() -> str:
    d = now().date()
    return (d - timedelta(days=d.weekday())).strftime("%Y-%m-%d 00:00:00")


def _sort_impact_first(items: list[dict]) -> list[dict]:
    return sorted(items, key=lambda x: 0 if (x.get("meta") or {}).get("regs") else 1)


def _news_lines(items: list[dict]) -> list[str]:
    lines = []
    for i, it in enumerate(items, 1):
        lines.append(f"{i}. [{it['title']}]({it['link']}) — {it.get('source') or ''} · {it.get('published') or ''}")
        regs = (it.get("meta") or {}).get("regs")
        if regs:
            lines.append(f"   - 🏷 우리 회사 영향 검토: {', '.join(regs)}")
    return lines


def _radar_lines(items: list[dict]) -> list[str]:
    lines = []
    for it in items:
        meta = it.get("meta") or {}
        regs = ", ".join(meta.get("regs") or []) or "연결 사규 없음"
        lines.append(f"- {LEVEL_ICON.get(it.get('level'), '')} [{it['title']}]({it['link']}) — {it.get('summary', '')}")
        lines.append(f"   - 관련 사규: {regs}")
    return lines


def collect_news(category: str, queries: list[str], per_query: int = 6, window: str = "7d") -> list[dict]:
    """RSS 수집 → 사규 키워드 태깅 → DB 적재. 새로 들어온 항목만 반환."""
    regs = load_regulations()
    new_items, seen = [], set()
    for q in queries:
        for n in collectors.google_news(q, per_query, window):
            title_key = n["title"].rsplit(" - ", 1)[0].strip()
            uid = uid_of(category, title_key)
            if uid in seen:
                continue
            seen.add(uid)
            matched = regs_by_text(n["title"], regs)
            item = {
                "uid": uid, "category": category, "title": n["title"], "link": n["link"],
                "source": n["source"], "published": n["published"], "summary": "",
                "level": "yellow" if matched else None,
                "meta": {"query": q, "regs": [reg_label(r) for r in matched]},
            }
            if db.insert_item(item):
                new_items.append(item)
    return new_items


def clean_case_name(name: str) -> str:
    """병합 사건명이 '청구의소·청구의소'처럼 반복되면 한 번만 남긴다."""
    parts = [x.strip() for x in (name or "").split("·") if x.strip()]
    return "·".join(dict.fromkeys(parts)) or "(사건명 없음)"


def collect_precedents(queries: list[str], per_query: int = 3, total: int | None = None) -> list[dict]:
    """판례 수집 → 품질 필터(최근 N년·중복 제거) → DB 적재. 이번 실행에서 고른 판례(신규 여부 표시) 반환.
    검색어별 후보를 최신순으로 정렬한 뒤 검색어를 돌아가며 1건씩 뽑는다(주제 쏠림 방지).
    검색어당 최대 per_query건, total이 있으면 그 수까지만 쓴다."""
    regs = load_regulations()
    today = now().date()
    cutoff = today.replace(year=today.year - PREC_MAX_AGE_YEARS, day=min(today.day, 28))
    pools = []
    for q in queries:
        cands = [p for p in collectors.search_precedents(q, max(per_query * 5, 15))
                 if not ((d := parse_ymd(p.get("date"))) and d < cutoff)]  # 너무 오래된 판례 제외
        cands.sort(key=lambda x: parse_ymd(x.get("date")) or today, reverse=True)
        pools.append((q, cands))

    limit = total or per_query * len(queries)
    out, seen = [], set()
    for _round in range(per_query):
        for q, cands in pools:
            if len(out) >= limit:
                break
            while cands:
                p = cands.pop(0)
                if p["case_no"] in seen:
                    continue
                seen.add(p["case_no"])
                name = clean_case_name(p["case_name"])
                matched = regs_by_text(f"{name} {q}", regs)
                item = {
                    "uid": uid_of("prec", p["case_no"]), "category": "prec",
                    "title": name, "link": p["link"], "source": p["source"],
                    "published": fmt_ymd(p["date"]),
                    "summary": f"{p['court']} {fmt_ymd(p['date'])} 선고 · {p['case_no']}",
                    "level": "yellow" if matched else None,
                    "meta": {"query": q, "case_no": p["case_no"], "court": p["court"],
                             "regs": [reg_label(r) for r in matched]},
                }
                item["is_new"] = db.insert_item(item)
                out.append(item)
                break
    return out


def _save(btype: str, title: str, lines: list[str], count: int) -> dict:
    body = "\n".join(lines).strip() + "\n"
    BRIEF_DIR.mkdir(parents=True, exist_ok=True)
    path = BRIEF_DIR / f"{now().strftime('%Y-%m-%d')}_{btype}.md"
    path.write_text(body, encoding="utf-8")
    bid = db.save_briefing(btype, title, body, count, str(path))
    return {"id": bid, "type": btype, "title": title, "item_count": count, "file_path": str(path), "body_md": body}


def _header(btype: str, summary: str) -> tuple[str, list[str]]:
    b = BRIEFINGS[btype]
    title = f"{b['no']}. {b['name']} · {_today_label()}"
    return title, [f"# {title}", f"> {b['desc']} · {summary}", ""]


# ---------------- 브리핑 5종 ----------------
AI_NOTE = "> 🤖 해설은 기사 제목을 바탕으로 AI가 작성한 초안입니다. 사실관계는 원문 링크로 확인하세요."


def _with_recent(category: str, new: list[dict], n: int) -> list[dict]:
    """신규가 적은 날(재실행·보충 직후 등)에는 최근 수집분으로 후보를 채운다. 신규가 앞에 온다."""
    if len(new) >= n:
        return new
    uids = {x["uid"] for x in new}
    return new + [x for x in db.recent_items(category, n * 2) if x["uid"] not in uids][: n - len(new)]


def _three_lines(ai: dict | None) -> list[str]:
    summary = [x for x in (ai or {}).get("three_line_summary", []) if x][:3]
    if not summary:
        return []
    return ["## 📌 오늘의 3줄 요약", *[f"{i}. {x}" for i, x in enumerate(summary, 1)], ""]


def build_news() -> dict:
    cfg = BRIEFINGS["news"]
    new = collect_news("news", cfg["queries"], 6, cfg.get("window", "1d"))
    widened = False
    if len(new) < 5 and cfg.get("fallback_window"):
        # 최근 24시간 기사가 부족하면 48시간까지 넓힌다 (확대 사실을 본문에 표시)
        new += collect_news("news", cfg["queries"], 6, cfg["fallback_window"])
        widened = True
    new = _sort_impact_first(new)
    items = _with_recent("news", new, 15)
    impact = sum(1 for i in items if (i.get("meta") or {}).get("regs"))
    title, lines = _header("news", f"신규 {len(new)}건 · 사규 관련 {impact}건"
                           + (" · 검색 범위 48시간으로 확대" if widened else ""))
    alerts = [i for i in db.items_since("radar", _day_start()) if i.get("level") in ("red", "yellow")]
    if alerts:
        lines += ["## 🚨 오늘의 법령 레이더", *_radar_lines(alerts), ""]

    cands = items[:20]
    ai = llm.enrich_news(cands)
    picks, used = [], set()
    for pk in (ai or {}).get("picks", []):
        idx = pk.get("index", 0)
        if 1 <= idx <= len(cands) and idx not in used:
            used.add(idx)
            picks.append(pk)
    if picks:
        lines += _three_lines(ai)
        lines.append("## 주요 뉴스")
        for n, pk in enumerate(picks, 1):
            it = cands[pk["index"] - 1]
            lines += [f"### {n}. [{pk['section']}] [{it['title']}]({it['link']})",
                      f"- 출처: {it.get('source') or ''} · {it.get('published') or ''}",
                      f"- 배경: {pk['background']}", f"- 영향: {pk['impact']}", f"- 전망: {pk['outlook']}"]
            regs = (it.get("meta") or {}).get("regs")
            if regs:
                lines.append(f"- 🏷 우리 회사 영향 검토: {', '.join(regs)}")
            lines.append("")
        rest = [it for i, it in enumerate(cands, 1) if i not in used][:8]
        if rest:
            lines += ["## 그 밖의 기사", *_news_lines(rest), ""]
        lines.append(AI_NOTE)
    else:
        lines += ["## 주요 뉴스" if new else "## 주요 뉴스 (신규 없음 · 최근 수집분)", *_news_lines(items[:10])]
    return _save("news", title, lines, len(new))


def build_ai() -> dict:
    new = _sort_impact_first(collect_news("ai", BRIEFINGS["ai"]["queries"]))
    items = _with_recent("ai", new, 8)
    title, lines = _header("ai", f"신규 {len(new)}건")
    cands = items[:12]
    ai = llm.enrich_ai(cands)
    points = (ai or {}).get("points") or []
    if points:
        lines += _three_lines(ai)
    lines += ["## AI 동향", *_news_lines(cands[:10]), ""]
    if points:
        lines.append("## 💡 업무 적용 포인트")
        for i, pt in enumerate(points, 1):
            refs = ", ".join(f"{r}번" for r in pt.get("related", []) if 1 <= r <= min(len(cands), 10))
            lines.append(f"{i}. **{pt['task']}** ({pt['horizon']}) — {pt['how']}"
                         + (f" · 근거 기사 {refs}" if refs else ""))
            if pt.get("caution"):
                lines.append(f"   - ⚠️ {pt['caution']}")
        lines += ["", AI_NOTE]
    else:
        text = " ".join(i["title"] for i in items)
        hints = [h for k, h in AI_HINTS if k in text] or ["이번 주 AI 동향 중 HR 반복 업무에 적용할 사례 1건 선정"]
        lines += ["## 💡 업무 적용 포인트", *[f"- {h}" for h in dict.fromkeys(hints)],
                  "", "> 심화 분석은 Claude Code에서 `/briefing ai` 실행 시 briefing-writer가 보강합니다."]
    return _save("ai", title, lines, len(new))


def build_hiring() -> dict:
    new = _sort_impact_first(collect_news("hiring", BRIEFINGS["hiring"]["queries"]))
    items = new or db.recent_items("hiring", 8)
    pay = [i for i in items if any(k in i["title"] for k in ("연봉", "임금", "보상", "인상"))]
    title, lines = _header("hiring", f"신규 {len(new)}건 · 보상 관련 {len(pay)}건")
    lines += ["## 인력시장 동향", *_news_lines(items[:10]), ""]
    if pay:
        lines += ["## 💰 보상 관련 체크", *[f"- [{p['title']}]({p['link']})" for p in pay[:5]],
                  "- 체크: 우리 직군별 보상 수준·인상률 가이드와 비교 필요 여부"]
    return _save("hiring", title, lines, len(new))


def _fallback_questions(regs: list[str]) -> list[str]:
    if regs:
        return [f"{regs[0]}의 현재 문구·운영이 이 판결의 판단 기준과 어긋나는 부분은 없는가?",
                "최근 1년 안에 우리 회사에서 비슷한 쟁점의 사례·문의가 있었는가?"]
    return ["우리 회사 운영 관행에 비슷한 사례가 있는가?",
            "관련 내용을 다루는 사규 조항이 없다면 신설이 필요한가?"]


def build_labor() -> dict:
    precs = collect_precedents(BRIEFINGS["labor"]["queries"], per_query=3, total=LABOR_PREC_COUNT)
    radar_week = db.items_since("radar", _week_start())
    title, lines = _header("labor", f"판례 {len(precs)}건 · 이번 주 법령 변경 {len(radar_week)}건")
    ai = llm.enrich_labor(precs)
    cards = {c["index"]: c for c in (ai or {}).get("cards", [])}
    lines.append("## 📚 이번 주 학습 카드")
    for i, p in enumerate(precs, 1):
        regs = p["meta"]["regs"]
        card = cards.get(i)
        if card:  # LLM이 관련이 약하다고 본 사규는 뺀다
            regs = [regs[j - 1] for j in card.get("reg_fit", []) if 1 <= j <= len(regs)]
        lines += [
            f"### {i}. {p['title']}{' 🆕' if p.get('is_new') else ''}",
            f"- {p['summary']} · [원문]({p['link']}) · 출처: {p['source']}",
        ]
        if card:
            lines += [f"- 쟁점: {card['issue']}", f"- 실무 시사점: {card['lesson']}"]
        lines.append(f"- 🏷 관련 사규: {', '.join(regs) if regs else '직접 연결 사규 없음'}")
        questions = [q for q in (card or {}).get("questions", []) if q][:3] or _fallback_questions(regs)
        lines += ["- ✅ 체크 질문:", *[f"  - [ ] {q}" for q in questions], ""]
    if cards:
        lines += ["> 🤖 쟁점·시사점·체크 질문은 사건명을 바탕으로 AI가 작성한 초안입니다. 판결 내용은 원문으로 확인하세요.", ""]
    if radar_week:
        lines += ["## ⚖️ 이번 주 실제 법령 변경 (실무 연결)", *_radar_lines(radar_week)]
    return _save("labor", title, lines, len(precs))


def build_weekly() -> dict:
    since = _week_start()
    counts = db.count_items_since(since)
    radar_week = db.items_since("radar", since)
    precs = collect_precedents(BRIEFINGS["weekly"]["queries"], 2)
    pending = db.list_actions("pending")
    done = [a for a in db.list_actions("done")]
    lv = {k: sum(1 for r in radar_week if r.get("level") == k) for k in ("red", "yellow", "green")}
    title, lines = _header("weekly", f"주간 정리 ({since[:10]} ~ {now().strftime('%Y-%m-%d')})")
    lines += [
        "## 📊 한 주 요약",
        "| 구분 | 건수 |", "|---|---|",
        f"| 뉴스·트렌드 신규 | {counts.get('news', 0)} |",
        f"| AI 동향 신규 | {counts.get('ai', 0)} |",
        f"| 채용시장 신규 | {counts.get('hiring', 0)} |",
        f"| 판례 신규 | {counts.get('prec', 0)} |",
        f"| 법령 레이더 | 🔴 {lv['red']} · 🟡 {lv['yellow']} · 🟢 {lv['green']} |",
        f"| 액션 | 진행 필요 {len(pending)} · 완료 {len(done)} |",
        "",
    ]
    if radar_week:
        lines += ["## ⚖️ 이번 주 법령 변경", *_radar_lines(radar_week), ""]
    if pending:
        lines += ["## ✅ 액션 진척 (진행 필요)", "| 기한 | 할 일 | 관련 사규 | 담당 | 상태 |", "|---|---|---|---|---|"]
        lines += [f"| {a['due']} | {a['title']} | {a['regulation']} | {a['owner']} | {a['status']} |" for a in pending]
        lines.append("")
    if precs:
        lines += ["## 🧑‍⚖️ 최신 판례·제도"]
        lines += [f"- [{p['title']}]({p['link']}) — {p['summary']}"
                  + (f" · 🏷 {', '.join(p['meta']['regs'])}" if p['meta']['regs'] else "") for p in precs]
        lines.append("")
    top_news = _sort_impact_first(db.items_since("news", since, 30))[:5]
    if top_news:
        lines += ["## 📰 이번 주 주요 뉴스 Top 5", *_news_lines(top_news), ""]
    lines += ["> 이 문서는 CEO 주간 보고 초안입니다. 판정·개정안은 담당자 검토 후 확정하세요."]
    res = _save("weekly", title, lines, len(radar_week) + len(precs))
    # 고도화 2: CEO 보고용 1페이지 HTML. 실패해도 주간 Markdown 저장 결과는 그대로 돌려준다.
    try:
        res["ceo_html"] = ceo_report.write_weekly_html({
            "since": since[:10], "generated": now().strftime("%Y-%m-%d"), "counts": counts, "lv": lv,
            "pending": pending, "radar": radar_week, "news": top_news,
        })
    except Exception as e:  # noqa: BLE001 - 보고서 부가 산출물의 실패가 브리핑 전체를 막지 않게 한다
        log(f"CEO HTML 저장 실패({type(e).__name__}) · 주간 본문은 저장됨", "briefing.build_weekly", "ceo_report")
    return res


BUILDERS = {"news": build_news, "ai": build_ai, "hiring": build_hiring, "labor": build_labor, "weekly": build_weekly}


def run_job(job: str) -> dict:
    """스케줄러/수동 실행 공통 진입점. 실패해도 예외를 밖으로 던지지 않고 기록한다."""
    if job != "radar" and job not in BUILDERS:
        raise KeyError(job)
    run_id = db.job_start(job)
    label = JOB_LABELS.get(job, job)
    log(f"{label} 실행 시작", f"briefing.run_job[{job}]", "scheduler")
    try:
        result = run_radar() if job == "radar" else BUILDERS[job]()
        msg = (f"변경 {len(result['changes'])}건" if job == "radar" else f"항목 {result['item_count']}건")
        db.job_end(run_id, "success", msg)
        log(f"{label} 완료 · {msg}", f"briefing.run_job[{job}]", "scheduler")
        return {"job": job, "status": "success", "message": msg, "result": result}
    except Exception as e:
        db.job_end(run_id, "error", f"{type(e).__name__}: {e}")
        log(f"{label} 실패: {type(e).__name__}: {e}", f"briefing.run_job[{job}]", "scheduler")
        return {"job": job, "status": "error", "message": f"{type(e).__name__}: {e}"}

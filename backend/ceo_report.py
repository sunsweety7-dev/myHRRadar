"""금요 HR 브리핑 → CEO 보고용 1페이지 HTML (고도화 2).
- 주간 브리핑과 같은 데이터를 구조화된 값으로 받아 렌더링한다 (Markdown을 다시 파싱하지 않음).
- 외부 CSS·스크립트 없이 한 파일로 완결, 인쇄 시 A4 한 장.
- 모든 텍스트는 이스케이프하고, 링크는 http(s)만 허용한다 (javascript: 차단).
- 판정·개정안은 초안이며 확정은 담당자가 한다 (CLAUDE.md 3번)."""
from html import escape

from .config import BRIEF_DIR
from .utils import now

CSS = """
@page { size: A4; margin: 12mm; }
* { box-sizing: border-box; }
body { margin: 0; font-family: "Malgun Gothic", "Apple SD Gothic Neo", system-ui, sans-serif;
  color: #1d2433; font-size: 12px; line-height: 1.5; background: #fff; }
.page { max-width: 780px; margin: 0 auto; padding: 16px; }
header { border-bottom: 2px solid #1f3a5f; padding-bottom: 8px; margin-bottom: 12px; }
h1 { margin: 0; font-size: 20px; color: #1f3a5f; }
.period { color: #6b7486; font-size: 12px; margin-top: 2px; }
h2 { font-size: 14px; color: #1f3a5f; margin: 14px 0 6px; padding-top: 6px; border-top: 1px dashed #e3e7ee; }
.kpis { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; }
.kpi { border: 1px solid #e3e7ee; border-radius: 8px; padding: 8px 10px; }
.kpi .k { color: #6b7486; font-size: 11px; }
.kpi .v { font-size: 18px; font-weight: 700; color: #1f3a5f; }
.kpi.red .v { color: #c0392b; }
ul { margin: 4px 0; padding-left: 18px; }
li { margin: 3px 0; }
a { color: #2e75b6; text-decoration: none; }
.muted { color: #6b7486; font-size: 11px; }
.box { border: 1px solid #e3e7ee; border-radius: 8px; padding: 8px 10px; margin-bottom: 6px; page-break-inside: avoid; }
.box.red { border-left: 4px solid #c0392b; }
.box.yellow { border-left: 4px solid #c98a00; }
.box.green { border-left: 4px solid #2e8b57; }
.none { color: #6b7486; }
table { width: 100%; border-collapse: collapse; font-size: 11px; }
td, th { border: 1px solid #e3e7ee; padding: 4px 6px; text-align: left; vertical-align: top; }
th { background: #f5f7fb; }
footer { margin-top: 12px; padding-top: 6px; border-top: 1px solid #e3e7ee; color: #6b7486; font-size: 10px; }
"""

LEVEL_LABEL = {"red": "🔴 개정 필요", "yellow": "🟡 검토", "green": "🟢 참고"}


def _link(url: str | None) -> str:
    """http(s) 링크만 허용. 그 밖의 스킴은 '#'으로 막는다."""
    url = (url or "").strip()
    return escape(url, quote=True) if url.startswith(("http://", "https://")) else "#"


def _text(value) -> str:
    return escape(str(value if value is not None else ""), quote=True)


def render_weekly_html(ctx: dict) -> str:
    """ctx 키: since(str), counts(dict), lv(dict red/yellow/green), pending(list[action]),
    radar(list[item]), news(list[item]), generated(str)"""
    counts = ctx["counts"]
    lv = ctx["lv"]
    pending = ctx["pending"]
    radar = ctx["radar"]
    news = ctx["news"]

    red_items = [r for r in radar if r.get("level") == "red"]
    decision_html = ""
    for r in red_items[:3]:
        regs = (r.get("meta") or {}).get("regs") or []
        decision_html += (
            f'<div class="box red"><b><a href="{_link(r.get("link"))}" target="_blank" rel="noopener">'
            f'{_text(r.get("title"))}</a></b><div class="muted">{_text(r.get("summary"))}</div>'
            f'<div>관련 사규: {_text(", ".join(regs)) if regs else "직접 연결 사규 없음"}</div></div>'
        )
    if pending:
        rows = "".join(
            f"<tr><td>{_text(a.get('due'))}</td><td>{_text(a.get('title'))}</td>"
            f"<td>{_text(a.get('regulation'))}</td><td>{_text(a.get('owner'))}</td></tr>"
            for a in pending[:5]
        )
        decision_html += (
            "<table><tr><th>기한</th><th>할 일</th><th>관련 사규</th><th>담당</th></tr>"
            f"{rows}</table>"
        )
    if not decision_html:
        decision_html = '<div class="none">이번 주 의사결정 필요 사항 없음</div>'

    radar_html = "".join(
        f'<li class="{_text(r.get("level"))}">{LEVEL_LABEL.get(r.get("level"), "")} · '
        f'<a href="{_link(r.get("link"))}" target="_blank" rel="noopener">{_text(r.get("title"))}</a>'
        f' <span class="muted">{_text(r.get("summary"))}</span></li>'
        for r in radar[:5]
    ) or '<li class="none">이번 주 법령 변경 없음</li>'

    news_html = "".join(
        f'<li><a href="{_link(n.get("link"))}" target="_blank" rel="noopener">{_text(n.get("title"))}</a>'
        f' <span class="muted">· {_text(n.get("source"))}</span></li>'
        for n in news[:5]
    ) or '<li class="none">이번 주 주요 뉴스 없음</li>'

    kpi = lambda label, value, cls="": (  # noqa: E731
        f'<div class="kpi {cls}"><div class="k">{_text(label)}</div><div class="v">{_text(value)}</div></div>'
    )
    kpis = (
        kpi("뉴스·트렌드 신규", counts.get("news", 0))
        + kpi("AI 동향 신규", counts.get("ai", 0))
        + kpi("채용시장 신규", counts.get("hiring", 0))
        + kpi("판례 신규", counts.get("prec", 0))
        + kpi("법령 🔴 개정 필요", lv.get("red", 0), "red")
        + kpi("법령 🟡 · 🟢", f"{lv.get('yellow', 0)} · {lv.get('green', 0)}")
        + kpi("진행 필요 액션", len(pending))
    )

    return f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>주간 HR 보고 (CEO)</title>
<style>{CSS}</style></head>
<body><div class="page">
<header>
  <h1>주간 HR 보고 · CEO 요약</h1>
  <div class="period">기간 {_text(ctx["since"])} ~ {_text(ctx["generated"])}</div>
</header>
<h2>📊 한 주 요약</h2>
<div class="kpis">{kpis}</div>
<h2>⚠️ 의사결정 필요 사항</h2>
{decision_html}
<h2>⚖️ 이번 주 법령 변경</h2>
<ul>{radar_html}</ul>
<h2>📰 주요 뉴스 Top 5</h2>
<ul>{news_html}</ul>
<footer>이 문서는 초안입니다. 판정·개정안은 담당자(필요 시 노무사) 검토 후 확정하세요. 메일 발송은 사람이 합니다. 기사 원문은 옮기지 않고 제목·출처 링크만 씁니다.</footer>
</div></body></html>
"""


def write_weekly_html(ctx: dict) -> str:
    """briefings/YYYY-MM-DD_weekly_ceo.html 로 저장하고 경로를 돌려준다."""
    BRIEF_DIR.mkdir(parents=True, exist_ok=True)
    path = BRIEF_DIR / f"{now().strftime('%Y-%m-%d')}_weekly_ceo.html"
    path.write_text(render_weekly_html(ctx), encoding="utf-8")
    return str(path)

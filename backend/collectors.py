"""외부 소스 수집기 (CLAUDE.md 1번 룰).
- Google News RSS (키 불필요)
- 국가법령정보 Open API: 법령(target=law) / 판례(target=prec)
실패 시 서버를 죽이지 않고 DEMO 데이터로 폴백한다. 로그에는 인증값이 담긴 URL을 남기지 않는다."""
import xml.etree.ElementTree as ET
from datetime import timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import quote

import requests

from . import demo_data
from .config import LAW_OC, NEWS_OFFLINE
from .utils import KST, as_list, dig, log, norm_name, now

UA = {"User-Agent": "myHRRadar/1.0 (+internal HR briefing)"}
LAW_SEARCH_URL = "https://www.law.go.kr/DRF/lawSearch.do"


# ---------------- Google News RSS ----------------
def google_news(query: str, limit: int = 6, window: str = "7d") -> list[dict]:
    """query가 빈 문자열이면 Google News 한국판 주요 뉴스(헤드라인) 피드를 쓴다."""
    if NEWS_OFFLINE:
        return demo_data.demo_news(query or "주요 뉴스")
    if query:
        url = f"https://news.google.com/rss/search?q={quote(query + ' when:' + window)}&hl=ko&gl=KR&ceid=KR:ko"
    else:
        url = "https://news.google.com/rss?hl=ko&gl=KR&ceid=KR:ko"
    try:
        res = requests.get(url, headers=UA, timeout=10)
        res.raise_for_status()
        root = ET.fromstring(res.content)
    except Exception as e:  # 네트워크/파싱 오류 → DEMO 폴백
        log(f"뉴스 수집 실패({type(e).__name__}) → DEMO 폴백: {query}", "collectors.google_news", "Google News")
        return demo_data.demo_news(query)

    days = int(window[:-1]) if window[:-1].isdigit() and window.endswith("d") else 7
    cutoff = now() - timedelta(days=days)
    out = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        if not title or not link:
            continue
        published = ""
        try:
            pub_dt = parsedate_to_datetime(it.findtext("pubDate") or "").astimezone(KST)
            if pub_dt < cutoff:
                continue  # 헤드라인 피드는 기간 필터가 없으므로 여기서 거른다
            published = pub_dt.strftime("%Y-%m-%d %H:%M")
        except (TypeError, ValueError):
            pass
        out.append({
            "title": title,
            "link": link,
            "source": (it.findtext("source") or "Google News").strip(),
            "published": published,
        })
        if len(out) >= limit:
            break
    return out


# ---------------- 국가법령정보 Open API ----------------
def _law_api(params: dict):
    """(json, error) 반환. 키 없음/HTTP 오류/JSON 아님 모두 error로 돌려준다."""
    if not LAW_OC:
        return None, "no_key"
    try:
        res = requests.get(LAW_SEARCH_URL, params={"OC": LAW_OC, "type": "JSON", **params},
                           headers=UA, timeout=15)
        if res.status_code != 200:
            return None, f"HTTP {res.status_code}"
        return res.json(), None
    except ValueError:
        return None, "JSON 아님(인증값 미등록 또는 IP 미허용 가능)"
    except Exception as e:
        return None, type(e).__name__


def search_law(name: str) -> dict | None:
    """감시 법령의 최신 버전 1건. 실패 시 DEMO."""
    data, err = _law_api({"target": "law", "query": name, "display": 20})
    if err:
        if err != "no_key":
            log(f"법령 API 오류({err}) → DEMO 폴백: {name}", "collectors.search_law", "국가법령정보센터")
        return demo_data.demo_law(name)

    candidates = [x for x in as_list(dig(data, "LawSearch", "law"))
                  if norm_name(x.get("법령명한글", "")) == norm_name(name)]
    if not candidates:
        log(f"법령 검색 결과 없음: {name}", "collectors.search_law", "국가법령정보센터")
        return None
    latest = max(candidates, key=lambda x: (x.get("공포일자") or "", x.get("법령일련번호") or ""))
    official = latest.get("법령명한글") or name
    return {
        "law_key": str(latest.get("법령ID") or norm_name(name)),
        "law_name": official,
        "mst": str(latest.get("법령일련번호") or ""),
        "promulgated": latest.get("공포일자"),
        "effective": latest.get("시행일자"),
        "change_type": latest.get("제개정구분명") or "개정",
        "ministry": latest.get("소관부처명") or "",
        "link": f"https://www.law.go.kr/법령/{quote(official)}",
        "source": "국가법령정보센터",
    }


def search_precedents(query: str, display: int = 3) -> list[dict]:
    """최근 선고 판례. 실패 시 DEMO."""
    data, err = _law_api({"target": "prec", "query": query, "display": display, "sort": "ddes"})
    if err:
        if err != "no_key":
            log(f"판례 API 오류({err}) → DEMO 폴백: {query}", "collectors.search_precedents", "국가법령정보센터")
        return demo_data.demo_precedents(query)

    out = []
    for x in as_list(dig(data, "PrecSearch", "prec")):
        case_no = x.get("사건번호") or ""
        if not case_no:
            continue  # 출처 검증: 사건번호 없는 항목은 버린다
        out.append({
            "case_id": str(x.get("판례일련번호") or case_no),
            "case_name": x.get("사건명") or "(사건명 없음)",
            "case_no": case_no,
            "date": x.get("선고일자"),
            "court": x.get("법원명") or "",
            "kind": x.get("사건종류명") or "",
            "link": f"https://www.law.go.kr/판례/({quote(case_no)})",
            "source": "국가법령정보센터 판례",
        })
    return out


def law_mode() -> str:
    return "LIVE" if LAW_OC else "DEMO"

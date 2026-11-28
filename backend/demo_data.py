"""API 키가 없거나 외부 호출이 실패했을 때 쓰는 DEMO 데이터.
실제 데이터와 혼동되지 않도록 source에 항상 (DEMO)를 붙이고, 판례 사건번호도 DEMO- 로 시작한다."""
from datetime import timedelta
from urllib.parse import quote

from .utils import norm_name, now, uid_of


def _d(days: int) -> str:
    return (now().date() + timedelta(days=days)).strftime("%Y%m%d")


def demo_law(name: str) -> dict | None:
    # (공포일 offset, 시행일 offset, 개정구분) — 오늘 기준 상대 날짜라 언제 돌려도 시연 가능
    table = {
        "근로기준법": (-14, 45, "일부개정"),                                  # 🔴 사규 연결 + 90일 이내
        "남녀고용평등과일가정양립지원에관한법률": (-21, 150, "일부개정"),    # 🟡 사규 연결 + 90일 이후
        "산업안전보건법": (-7, 30, "일부개정"),                                # 🟢 예시 사규 매핑 없음
        "최저임금법": (-400, -380, "일부개정"),                                # 오래된 개정 → 기준선만 저장
        "근로자퇴직급여보장법": (-500, -470, "타법개정"),
        "기간제및단시간근로자보호등에관한법률": (-600, -590, "타법개정"),
        "개인정보보호법": (-300, -200, "일부개정"),
    }
    row = table.get(norm_name(name))
    if not row:
        return None
    p, e, ctype = row
    return {
        "law_key": f"DEMO-{norm_name(name)}",
        "law_name": name,
        "mst": f"DEMO-{_d(p)}",
        "promulgated": _d(p),
        "effective": _d(e),
        "change_type": ctype,
        "ministry": "고용노동부",
        "link": f"https://www.law.go.kr/법령/{quote(name)}",
        "source": "국가법령정보센터 (DEMO)",
    }


def demo_precedents(query: str) -> list[dict]:
    samples = {
        "연장근로": "[예시] 포괄임금 약정과 연장근로수당 산정 범위",
        "통상임금": "[예시] 정기상여금의 통상임금 포함 여부",
        "해고": "[예시] 수습기간 종료 후 본채용 거부의 정당성",
        "직장 내 괴롭힘": "[예시] 직장 내 괴롭힘 조사 절차 위반과 징계 효력",
        "근로기준법": "[예시] 근로자성 판단 기준(프리랜서 계약)",
        "육아휴직": "[예시] 육아휴직 복귀 후 직무 변경의 불리한 처우 여부",
        "임금": "[예시] 임금 체불과 지연이자 산정",
    }
    title = samples.get(query, f"[예시] {query} 관련 사건")
    n = int(uid_of("demo-prec", query)[:6], 16) % 9000 + 1000  # 실행마다 같은 값 (중복 적재 방지)
    return [{
        "case_id": f"DEMO-{n}",
        "case_name": title,
        "case_no": f"DEMO-2026다{n}",
        "date": _d(-(n % 20) - 1),
        "court": "대법원",
        "kind": "민사",
        "link": "https://www.law.go.kr/precSc.do",
        "source": "국가법령정보센터 판례 (DEMO)",
    }]


def demo_news(query: str) -> list[dict]:
    return [{
        "title": f"[DEMO] '{query}' 관련 최신 기사 {i}",
        "link": f"https://news.google.com/search?q={quote(query)}&demo={i}",
        "source": "Google News (DEMO)",
        "published": now().strftime("%Y-%m-%d %H:%M"),
    } for i in (1, 2)]

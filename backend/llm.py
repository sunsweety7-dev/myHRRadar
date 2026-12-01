"""LLM 보강 단계 (수집 → 적재 → 판정 → **산출 보강**).

- 공개 자료(뉴스 제목·판례 사건명·사규 조항명)만 보낸다. 개인 식별 정보는 보내지 않는다 (CLAUDE.md 5번 룰).
- 키(ANTHROPIC_API_KEY)는 .env에서만 읽고, 로그에 남기지 않는다.
- 미설정·오류·거절 시 None을 돌려준다. 호출부는 None이면 기존 규칙 기반 산출로 폴백한다.
  폴백 로그 문구에는 'LLM … 폴백'을 넣어 대시보드 운영 경고가 집계할 수 있게 한다.
"""
import json

from . import config
from .utils import log

_client = None


def enabled() -> bool:
    return bool(config.LLM_ENABLED and config.ANTHROPIC_API_KEY)


def mode() -> str:
    if not config.LLM_ENABLED:
        return "OFF"
    return "ON" if config.ANTHROPIC_API_KEY else "OFF (키 없음)"


def _get_client():
    global _client
    if _client is None:
        import anthropic

        _client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY, timeout=180.0, max_retries=2)
    return _client


def ask_json(system: str, user: str, schema: dict, where: str) -> dict | None:
    """JSON 스키마로 응답을 받는다. 실패하면 None."""
    if not enabled():
        return None
    try:
        import anthropic
    except ImportError:
        log("LLM SDK 미설치(pip install anthropic) → 규칙 기반 폴백", where, "Claude API")
        return None

    try:
        resp = _get_client().beta.messages.create(
            model=config.LLM_MODEL,
            max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",  # 안전 분류기가 거절하면 서버가 대체 모델로 다시 실행
            output_config={"effort": config.LLM_EFFORT,
                           "format": {"type": "json_schema", "schema": schema}},
            system=system,
            messages=[{"role": "user", "content": user}],
        )
    except anthropic.AuthenticationError:
        log("LLM 인증 실패(ANTHROPIC_API_KEY 확인) → 규칙 기반 폴백", where, "Claude API")
        return None
    except anthropic.RateLimitError:
        log("LLM 호출 한도 초과(429) → 규칙 기반 폴백", where, "Claude API")
        return None
    except anthropic.APIStatusError as e:
        log(f"LLM API 오류(HTTP {e.status_code}) → 규칙 기반 폴백", where, "Claude API")
        return None
    except anthropic.APIConnectionError:
        log("LLM 연결 실패(네트워크) → 규칙 기반 폴백", where, "Claude API")
        return None
    except Exception as e:  # noqa: BLE001 - 보강 단계 실패가 브리핑 전체를 막지 않게 한다
        log(f"LLM 호출 오류({type(e).__name__}) → 규칙 기반 폴백", where, "Claude API")
        return None

    if resp.stop_reason == "refusal":
        log("LLM 응답 거절(refusal) → 규칙 기반 폴백", where, "Claude API")
        return None
    if resp.stop_reason == "max_tokens":
        log("LLM 응답 잘림(max_tokens) → 규칙 기반 폴백", where, "Claude API")
        return None
    text = next((b.text for b in resp.content if b.type == "text"), None)
    try:
        return json.loads(text or "")
    except ValueError:
        log("LLM 응답 JSON 파싱 실패 → 규칙 기반 폴백", where, "Claude API")
        return None


# ---------------- 브리핑별 프롬프트 ----------------
NEWS_SYSTEM = """너는 국내외 주요 언론과 경제지의 뉴스를 종합 분석하는 뉴스 에디터다.
뉴스에 관심이 많지 않은 일반 직장인도 3~5분 안에 오늘의 핵심 이슈를 이해하도록 돕는다.

규칙
- 후보 기사 목록에서 일반인이 꼭 알아야 할 기사 5~7건을 고른다. 같은 사건을 다룬 기사는 1건만 고른다.
- 국내·국제·경제·산업/AI·정책이 한쪽으로 쏠리지 않게 고른다.
- 각 기사마다 배경(왜 이런 일이 생겼나), 영향(나와 회사에 무엇이 달라지나), 전망(앞으로 볼 지점)을 각 1~2문장으로 쓴다.
- 너는 기사 제목과 출처만 보고 있다. 제목에서 알 수 없는 수치·발언·날짜를 지어내지 않는다.
  확실하지 않으면 "원문 확인 필요"라고 쓴다.
- 쉬운 우리말로, 전문용어는 짧게 풀어 쓴다.
- three_line_summary는 오늘 뉴스 전체를 3문장으로 요약한다."""

NEWS_SCHEMA = {
    "type": "object",
    "properties": {
        "three_line_summary": {"type": "array", "items": {"type": "string"}},
        "picks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "index": {"type": "integer"},
                    "section": {"type": "string", "enum": ["국내", "국제", "경제", "산업·AI", "정책"]},
                    "background": {"type": "string"},
                    "impact": {"type": "string"},
                    "outlook": {"type": "string"},
                },
                "required": ["index", "section", "background", "impact", "outlook"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["three_line_summary", "picks"],
    "additionalProperties": False,
}

AI_SYSTEM = """너는 기업 HR팀의 AI 도입 담당자다. 이 HR팀은 채용, 인사평가, 노무관리, 복리후생,
근태·OT 집계, 사규 관리, 해외법인 인력관리를 맡고 있고 Claude·Notion·Microsoft 365를 쓴다.

규칙
- 후보 AI 기사들을 보고, 이 HR팀이 실제로 해볼 수 있는 업무 적용 포인트 3~5개를 뽑는다.
- 각 포인트는 '무엇을(대상 업무) → 어떻게(방법) → 기대 효과'가 드러나게 1~2문장으로 쓴다.
- 근거가 된 기사 번호를 related에 넣는다. 기사와 무관한 일반론은 쓰지 않는다.
- 개인정보·평가 결과 같은 민감 정보를 AI에 넣어야 하는 방안이면 주의점을 caution에 쓴다. 없으면 빈 문자열.
- 너는 기사 제목만 보고 있다. 제목에 없는 사실을 지어내지 않는다.
- three_line_summary는 오늘 AI 동향을 3문장으로 요약한다."""

AI_SCHEMA = {
    "type": "object",
    "properties": {
        "three_line_summary": {"type": "array", "items": {"type": "string"}},
        "points": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "task": {"type": "string"},
                    "how": {"type": "string"},
                    "horizon": {"type": "string", "enum": ["바로 적용", "검토 필요", "중장기"]},
                    "related": {"type": "array", "items": {"type": "integer"}},
                    "caution": {"type": "string"},
                },
                "required": ["task", "how", "horizon", "related", "caution"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["three_line_summary", "points"],
    "additionalProperties": False,
}

LABOR_SYSTEM = """너는 기업 HR 담당자를 가르치는 노무 실무 강사다.
판례 목록(사건명·법원·선고일·관련 사규 후보)을 받아 주간 학습 카드를 만든다.

규칙
- 각 판례마다 issue(이 사건의 쟁점 한 줄), lesson(인사담당자가 가져갈 실무 시사점 1~2문장),
  questions(우리 회사 사규·운영을 점검하는 체크 질문 2~3개)를 쓴다.
- 체크 질문은 판례마다 달라야 하고, '예/아니오'로 답하고 바로 확인할 수 있게 구체적으로 쓴다.
  관련 사규 후보가 있으면 그 조항을 질문에 직접 언급한다.
- 관련 사규 후보 중 실제로 관련이 약한 것은 reg_fit에서 제외한다 (관련 있는 사규 번호만 남긴다).
- 너는 사건명만 보고 있다. 판결 결론이나 금액을 지어내지 말고, 사건명에서 읽히는 쟁점만 다룬다.
  결론이 필요한 대목은 "원문 확인"이라고 쓴다."""

LABOR_SCHEMA = {
    "type": "object",
    "properties": {
        "cards": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "index": {"type": "integer"},
                    "issue": {"type": "string"},
                    "lesson": {"type": "string"},
                    "questions": {"type": "array", "items": {"type": "string"}},
                    "reg_fit": {"type": "array", "items": {"type": "integer"}},
                },
                "required": ["index", "issue", "lesson", "questions", "reg_fit"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["cards"],
    "additionalProperties": False,
}


def _numbered(items: list[dict]) -> str:
    return "\n".join(f"{i}. {it['title']} ({it.get('source') or ''}, {it.get('published') or ''})"
                     for i, it in enumerate(items, 1))


def enrich_news(items: list[dict]) -> dict | None:
    if not items:
        return None
    return ask_json(NEWS_SYSTEM, "오늘의 후보 기사 목록:\n" + _numbered(items), NEWS_SCHEMA, "llm.enrich_news")


def enrich_ai(items: list[dict]) -> dict | None:
    if not items:
        return None
    return ask_json(AI_SYSTEM, "오늘의 AI 기사 목록:\n" + _numbered(items), AI_SCHEMA, "llm.enrich_ai")


def enrich_labor(precs: list[dict]) -> dict | None:
    if not precs:
        return None
    lines = []
    for i, p in enumerate(precs, 1):
        regs = p["meta"].get("regs") or []
        reg_txt = "; ".join(f"[{j}] {r}" for j, r in enumerate(regs, 1)) or "없음"
        lines.append(f"{i}. {p['title']} — {p['summary']}\n   관련 사규 후보: {reg_txt}")
    return ask_json(LABOR_SYSTEM, "이번 주 판례:\n" + "\n".join(lines), LABOR_SCHEMA, "llm.enrich_labor")

"""myHRRadar 설정. 비밀값은 프로젝트 루트의 .env(커밋 금지)에서만 읽는다."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_env() -> None:
    env_path = BASE_DIR / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_env()

DB_PATH = Path(os.getenv("HR_DB_PATH", BASE_DIR / "backend" / "hr_intel.db"))
BRIEF_DIR = Path(os.getenv("HR_BRIEF_DIR", BASE_DIR / "briefings"))
FRONT_DIR = BASE_DIR / "frontend"
REG_PATH = Path(os.getenv("HR_REG_PATH", BASE_DIR / "regulations" / "regulations.json"))

LAW_OC = os.getenv("LAW_OC", "").strip()          # 국가법령정보 Open API 인증값
NEWS_OFFLINE = os.getenv("NEWS_OFFLINE", "0") == "1"  # 1이면 뉴스도 DEMO 데이터 사용
CATCH_UP = os.getenv("CATCH_UP", "1") == "1"      # 서버 시작 시 놓친 브리핑 보충 실행
CATCH_UP_DAYS = int(os.getenv("CATCH_UP_DAYS", "7"))  # 마지막 성공 이후 며칠 전 예정분까지 보충할지

# LLM 보강 단계. LLM_ENABLED=0이거나 사용할 수단이 없으면 규칙 기반 산출로 동작한다.
#   LLM_BACKEND=claude_cli : 로그인된 Claude Code(구독)를 헤드리스로 호출 (API 키 불필요)
#   LLM_BACKEND=api        : Anthropic API (ANTHROPIC_API_KEY 필요)
#   미지정 시: API 키가 있으면 api, 없으면 claude_cli
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "").strip()
LLM_ENABLED = os.getenv("LLM_ENABLED", "1") == "1"
LLM_BACKEND = os.getenv("LLM_BACKEND", "api" if ANTHROPIC_API_KEY else "claude_cli").strip()
LLM_MODEL = os.getenv("LLM_MODEL", "claude-opus-5-5")   # api 방식 모델
LLM_CLI_MODEL = os.getenv("LLM_CLI_MODEL", "opus")      # 구독 방식 모델 별칭 (opus | sonnet | haiku)
LLM_EFFORT = os.getenv("LLM_EFFORT", "low")       # low | medium | high — 요약·분류 위주라 low로 시작
LLM_CLI_TIMEOUT = int(os.getenv("LLM_CLI_TIMEOUT", "600"))  # 구독 방식 1회 호출 제한 시간(초)
CLAUDE_CLI = os.getenv("CLAUDE_CLI", "").strip()           # claude.exe 경로 (비우면 자동 탐색)

# 판례 수집 품질 기준
PREC_MAX_AGE_YEARS = int(os.getenv("PREC_MAX_AGE_YEARS", "10"))  # 이보다 오래된 판례는 학습 카드에서 제외
LABOR_PREC_COUNT = int(os.getenv("LABOR_PREC_COUNT", "9"))       # 수요 노무 학습 판례 수

DEFAULT_WATCH_LAWS = [
    "근로기준법",
    "최저임금법",
    "남녀고용평등과 일·가정 양립 지원에 관한 법률",
    "근로자퇴직급여 보장법",
    "산업안전보건법",
    "기간제 및 단시간근로자 보호 등에 관한 법률",
    "개인정보 보호법",
]
WATCH_LAWS = [s.strip() for s in os.getenv("WATCH_LAWS", ",".join(DEFAULT_WATCH_LAWS)).split(",") if s.strip()]

# 정기 브리핑 정의 (MOM 제외)
BRIEFINGS = {
    "news": {
        "no": "01", "name": "Daily News", "desc": "국내외 종합 뉴스·배경·영향", "group": "intel",
        # "" = Google News 한국판 주요 뉴스(헤드라인). 나머지는 분야별 보강 검색어.
        "queries": ["", "경제 금리 환율 증시", "국제 정세 미국 중국", "정부 정책 발표",
                    "AI 반도체 산업", "고용노동부 노동 정책"],
        "window": "1d", "fallback_window": "2d",  # 최근 24시간, 부족하면 48시간까지 확대
    },
    "ai": {
        "no": "02", "name": "AI Briefing", "desc": "AI 동향·업무 적용", "group": "intel",
        "queries": ["생성형 AI 기업 업무 활용", "AI 에이전트 기업 도입", "HR AI 인사관리"],
    },
    "labor": {
        "no": "03", "name": "수요 노무 학습", "desc": "사례·전문지식", "group": "dev",
        # 판례 검색어 (판례명 기준 검색). 돌아가며 최신 판례를 1건씩 뽑아 9건을 채운다.
        "queries": ["연장근로", "통상임금", "해고", "직장 내 괴롭힘", "임금", "퇴직금",
                    "근로자성", "육아휴직", "전보", "징계", "산업재해", "차별"],
    },
    "weekly": {
        "no": "04", "name": "금요 HR 브리핑", "desc": "최신 판례·제도 + 주간 정리", "group": "dev",
        "queries": ["근로기준법", "육아휴직", "임금"],                  # 판례 검색어
    },
    "hiring": {
        "no": "05", "name": "채용시장 보고", "desc": "인력시장·보상", "group": "biz",
        "queries": ["채용 시장 동향", "연봉 인상률 보상 트렌드", "고용동향 취업자"],
    },
}

# 스케줄 (KST): job -> (요일, 시, 분)  요일 "*" = 매일
SCHEDULE = {
    "radar": ("*", 6, 0),
    "news": ("*", 8, 30),
    "ai": ("*", 8, 50),
    "hiring": ("mon", 9, 0),
    "labor": ("wed", 9, 0),
    "weekly": ("fri", 17, 0),
}
JOB_LABELS = {
    "radar": "법령 레이더",
    "news": "01 Daily News",
    "ai": "02 AI Briefing",
    "labor": "03 수요 노무 학습",
    "weekly": "04 금요 HR 브리핑",
    "hiring": "05 채용시장 보고",
}

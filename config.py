"""랏코봇 설정 — 서버마다 바뀌는 값은 전부 여기(또는 .env)에서 관리"""
import os
import re

from dotenv import load_dotenv

load_dotenv()


def _int_env(name: str, default: int = 0) -> int:
    v = os.getenv(name, "").strip().strip("'\"")
    return int(v) if v.isdigit() else default


def _clean_supabase_url(raw: str) -> str:
    url = raw.strip().strip("'\"").rstrip("/")
    # 실수로 /rest/v1 등이 붙어 들어와도 PGRST125 에러가 나지 않도록 자동 정규화
    return re.sub(r"/rest/v1/?$", "", url)


# ── 필수 ──────────────────────────────────────────────
TOKEN = os.getenv("DISCORD_TOKEN", "").strip().strip("'\"")
SUPABASE_URL = _clean_supabase_url(os.getenv("SUPABASE_URL", ""))
# 봇은 서버에서만 돌아가므로 service_role 키를 쓴다 (봇 전용 DB 함수는 이 키로만 실행 가능)
SUPABASE_KEY = os.getenv("SUPABASE_SERVICE_KEY", "").strip().strip("'\"")

if not TOKEN:
    raise RuntimeError("DISCORD_TOKEN 환경변수가 설정되지 않았습니다.")
if not SUPABASE_URL or not SUPABASE_KEY:
    raise RuntimeError("SUPABASE_URL / SUPABASE_SERVICE_KEY 환경변수가 설정되지 않았습니다.")

PREFIX = os.getenv("DEFAULT_PREFIX", "!")

# ── 서버 / 권한 ───────────────────────────────────────
GUILD_ID = _int_env("GUILD_ID")  # 비우면 봇이 들어가 있는 첫 서버 기준
OWNER_IDS = {
    449924737561395201,
    658181149973282837,
}
LOG_CHANNEL_ID = _int_env("LOG_CHANNEL_ID")  # 멤버 동기화/삭제 알림 (비우면 콘솔에만)

# ── 채널 ──────────────────────────────────────────────
BIRTHDAY_CHANNEL_ID = 1557866992512409650
VOICE_CHANNEL_A_ID = 1558806907706282004
VOICE_CHANNEL_B_ID = 1558807423983292579
VOICE_TIMEOUT_CHANNEL_IDS = {
    1558052710442475591,
    1558052800896966657,
    1558052838431531087,
    1558052858136494161,
    1558052916567343214,
    1558052934435086426,
}
VOICE_TIMEOUT_SECONDS = _int_env("VOICE_TIMEOUT_SECONDS", 6 * 3600)
VOICE_TIMEOUT_CHECK_SECONDS = _int_env("VOICE_TIMEOUT_CHECK_SECONDS", 30)

# ── 종족 역할 → team_id ───────────────────────────────
ROLE_TEAM_MAP = {
    1556323926693642312: "chiikawa",
    1556324021979713536: "hachiware",
    1556324340784431217: "usagi",
    1556324066326216704: "kurimanju",
    1556324215563493437: "momonga",
    1556324296731660350: "shisa",
    1558124747487973436: "rakko",
    1580134517124108318: "anoko",
}
_ANOKO_ROLE_ID = _int_env("ANOKO_ROLE_ID")
if _ANOKO_ROLE_ID and _ANOKO_ROLE_ID not in ROLE_TEAM_MAP:
    ROLE_TEAM_MAP = {k: v for k, v in ROLE_TEAM_MAP.items() if v != "anoko"}
    ROLE_TEAM_MAP[_ANOKO_ROLE_ID] = "anoko"

# ── 멤버 동기화 / 채팅 집계 ───────────────────────────
LEAVE_PURGE_DAYS = _int_env("LEAVE_PURGE_DAYS", 7)
CHAT_FLUSH_SECONDS = _int_env("CHAT_FLUSH_SECONDS", 30)

# ── 내전 ──────────────────────────────────────────────
OW_MMR_STEP = 20
LOBBY_EXPIRE_HOURS = 48

# ── 오버워치 인게임 랭크 (OverFast API) ───────────────
OVERFAST_URL = os.getenv("OVERFAST_URL", "https://overfast-api.tekrop.fr").rstrip("/")
OW_RANK_REFRESH_HOUR = 5

# ── 하치와레 AI 대화 (Google Gemini API) ──────────────
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip().strip("'\"")  # 비우면 대화 기능만 꺼짐
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip().strip("'\"")
ASK_DAILY_LIMIT = _int_env("ASK_DAILY_LIMIT", 20)           # 1인 하루 대화 수 (소유자는 무제한)
ASK_COOLDOWN = 5                                            # 연속 질문 간격(초)
ASK_MAX_TOKENS = 1024                                       # 추론 토큰 포함 여유 한도
ASK_HISTORY_MAX_USERS = 50                                  # 메모리에 유지할 최대 대화 유저 수

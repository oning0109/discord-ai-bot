"""하치와레 컨셉 특화 대화 (Google Gemini REST API) — /물어봐 또는 @봇 멘션

* 외부 날씨 API를 제거하고 '치이카와 세계관 몰입(수련 운세·간식 점지)'과 '내전 코칭·픽/맵 점지'에 특화
* 추가 패키지 없이 내장 aiohttp 로 Gemini generateContent API 직접 호출 (thoughtSignature 보존)
* 인격(말투·세계관)은 prompts/persona.txt 에서 관리
"""
from collections import OrderedDict
import datetime
import json
import logging
import os
import random
import time

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

import config
from cogs.hero_picker import OVERWATCH_HEROES, VALORANT_HEROES
from cogs.map_picker import OVERWATCH_MAPS, VALORANT_MAPS

log = logging.getLogger("rakko.ask")
KST = datetime.timezone(datetime.timedelta(hours=9))
PERSONA_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "prompts", "persona.txt")
GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"

CHIIKAWA_FORTUNES = [
    ("반짝반짝 대길", "황금 풀이 쑥쑥 뽑히고 사스마타 끝이 매서운 최고의 날! 내전에서도 결정적인 한 방이 터질 예감이야."),
    ("따끈따끈 중길", "차분하게 합을 맞추면 승리가 따라오는 날! 아군이랑 호흡을 맞추면 어이없는 역전승도 노려볼 만해."),
    ("달콤달콤 소길", "무리해서 돌진하기보다 한 템포 숨을 고르면 좋은 일이 생기는 날! 쉬는 시간엔 단 걸 챙겨 먹자."),
    ("우당탕탕 평길", "조금 꼬여도 '어떻게든 되라~!' 하고 외치면 위기를 넘길 수 있는 날! 실수해도 웃어넘기는 게 비결이야."),
]

CHIIKAWA_SNACKS = [
    "동굴 집에서 끓여 먹는 따끈한 차루메라 라멘",
    "랏코 스승님이 사주시는 달콤한 딸기 파르페",
    "라멘 '랑(郎)'의 마늘·채소 듬뿍 곱빼기 라멘",
    "우사기가 어디선가 들고 온 출렁출렁 거대 푸딩",
    "쿠리만쥬 선배의 짭짤한 버터 구이 오징어와 탄산음료",
    "시사가 정성껏 튀겨 준 바삭한 사타안다기 도넛",
    "식빵에 버터랑 설탕 솔솔 뿌려 구운 러스크",
    "제초 수련 끝나고 마시는 시원한 멜론 소다",
]

CHIIKAWA_ITEMS = [
    "손에 착 감기는 파란 사스마타",
    "구깃구깃하지만 소중한 제초 검정 5급 합격증",
    "랏코 스승님의 망토 브로치",
    "추억을 찍는 파란 토이 카메라",
    "반짝이는 황금 풀잎 책갈피",
    "토벌 보상으로 받은 작은 복주머니",
]

PLAYSTYLE_TIPS = [
    "첫 교전은 욕심내지 말고 아군 위치부터 확인하기!",
    "연패 중일수록 에임에 힘 빼고 엄폐물 하나만 더 끼고 싸우기!",
    "오늘은 과감하게 이니시를 열거나 각을 넓혀 봐도 좋은 흐름!",
    "브리핑 한마디('나 여기 봐줄게!')가 팀 분위기를 확 살려줄 거야!",
    "궁극기는 아끼다 똥 되기 전에 한 명만 확실히 끊는 데 써보기!",
]

TOOLS = [{
    "functionDeclarations": [
        {
            "name": "pick_scrim_loadout",
            "description": "오버워치 또는 발로란트 내전에서 플레이할 랜덤 영웅/요원과 추천 전장, 오늘의 플레이 팁을 뽑는다. 픽 추천·점지·뭐 할지 고민할 때 사용.",
            "parameters": {
                "type": "OBJECT",
                "properties": {
                    "game": {
                        "type": "STRING",
                        "description": "게임 종류 ('오버워치' 또는 '발로란트')",
                    },
                    "role": {
                        "type": "STRING",
                        "description": "원하는 역할군 (옵치: 탱커/딜러/힐러/랜덤, 발로: 타격대/척후대/감시자/전략가/랜덤). 없으면 '랜덤'",
                    },
                },
                "required": ["game"],
            },
        },
        {
            "name": "draw_chiikawa_fortune",
            "description": "오늘의 치이카와 마을 수련·내전 운세와 행운의 간식, 행운의 소지품을 뽑는다. 운세·간식 추천·오늘 기운을 물어볼 때 사용.",
            "parameters": {
                "type": "OBJECT",
                "properties": {},
            },
        },
    ]
}]


def load_persona() -> str:
    try:
        with open(PERSONA_PATH, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return "너는 치이카와 세계관의 다정하고 밝은 친구 하치와레다. 친근한 반말로 응원하며 대답한다."


def run_scrim_picker(game_raw: str, role_raw: str = "랜덤") -> dict:
    g = (game_raw or "").strip().lower()
    role = (role_raw or "랜덤").strip()
    if any(k in g for k in ("발로", "val")):
        pool = VALORANT_HEROES
        role_map = {"타격": "타격대", "척후": "척후대", "감시": "감시자", "전략": "전략가", "연막": "전략가"}
        matched_role = next((v for k, v in role_map.items() if k in role), role if role in pool else None)
        if matched_role:
            chosen_role = matched_role
            hero = random.choice(pool[chosen_role])
        else:
            chosen_role, hero = random.choice([(r, h) for r, hs in pool.items() for h in hs])
        chosen_map = random.choice(VALORANT_MAPS)
        return {
            "게임": "발로란트",
            "역할군": chosen_role,
            "추천_요원": hero,
            "행운의_맵": chosen_map,
            "내전_원포인트": random.choice(PLAYSTYLE_TIPS),
        }

    pool = OVERWATCH_HEROES
    role_map = {"탱": "탱커", "돌격": "탱커", "딜": "딜러", "공격": "딜러", "힐": "힐러", "지원": "힐러", "서폿": "힐러"}
    matched_role = next((v for k, v in role_map.items() if k in role), role if role in pool else None)
    if matched_role:
        chosen_role = matched_role
        hero = random.choice(pool[chosen_role])
    else:
        chosen_role, hero = random.choice([(r, h) for r, hs in pool.items() for h in hs])
    mode, maps = random.choice(list(OVERWATCH_MAPS.items()))
    return {
        "게임": "오버워치",
        "역할군": chosen_role,
        "추천_영웅": hero,
        "행운의_전장": f"{random.choice(maps)} ({mode})",
        "내전_원포인트": random.choice(PLAYSTYLE_TIPS),
    }


def run_chiikawa_fortune() -> dict:
    grade, desc = random.choice(CHIIKAWA_FORTUNES)
    return {
        "운세_등급": grade,
        "운세_풀이": desc,
        "행운의_간식": random.choice(CHIIKAWA_SNACKS),
        "행운의_소지품": random.choice(CHIIKAWA_ITEMS),
    }


class Ask(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.persona = load_persona()
        self.session: aiohttp.ClientSession | None = None
        self.usage: dict[int, int] = {}
        self.usage_day = ""
        self.last_at: dict[int, float] = {}
        self.history: OrderedDict[int, list] = OrderedDict()

    async def cog_load(self):
        connector = aiohttp.TCPConnector(limit=6, ttl_dns_cache=300)
        self.session = aiohttp.ClientSession(
            connector=connector,
            timeout=aiohttp.ClientTimeout(total=30),
        )

    async def cog_unload(self):
        if self.session and not self.session.closed:
            await self.session.close()

    def _save_history(self, uid: int, entries: list):
        self.history[uid] = entries[-6:]
        self.history.move_to_end(uid)
        while len(self.history) > config.ASK_HISTORY_MAX_USERS:
            self.history.popitem(last=False)

    # ── Gemini generateContent 호출 ───────────────────
    async def chat(self, system: str, contents: list) -> dict:
        url = f"{GEMINI_API_BASE}/{config.GEMINI_MODEL}:generateContent"
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": contents,
            "tools": TOOLS,
            "generationConfig": {"maxOutputTokens": config.ASK_MAX_TOKENS},
        }
        async with self.session.post(
            url,
            headers={"x-goog-api-key": config.GEMINI_API_KEY, "Content-Type": "application/json"},
            json=body,
        ) as r:
            data = await r.json()
            if r.status >= 400:
                err_msg = (data.get("error") or {}).get("message", data)
                raise RuntimeError(f"Gemini {r.status}: {err_msg}")
            candidates = data.get("candidates") or []
            if not candidates:
                raise RuntimeError(f"Gemini 응답 후보 없음: {data.get('promptFeedback') or data}")
            content = candidates[0].get("content") or {"role": "model", "parts": []}
            content.setdefault("role", "model")
            return content

    def _run_tool(self, fname: str, args: dict) -> dict:
        if fname == "pick_scrim_loadout":
            return run_scrim_picker(args.get("game", "오버워치"), args.get("role", "랜덤"))
        if fname == "draw_chiikawa_fortune":
            return run_chiikawa_fortune()
        return {"error": "알 수 없는 도구"}

    async def answer(self, user: discord.abc.User, question: str) -> str:
        now_kst = datetime.datetime.now(KST)
        system = f"{self.persona}\n\n[현재 상황]\n시각: {now_kst:%Y-%m-%d %H:%M} (한국 시간) / 말 건 제자 이름: {user.display_name}"
        past = list(self.history.get(user.id, ()))
        user_turn = {"role": "user", "parts": [{"text": question[:500]}]}
        contents = [*past, user_turn]

        for _ in range(3):
            model_content = await self.chat(system, contents)
            parts = model_content.get("parts") or []
            calls = [p["functionCall"] for p in parts if "functionCall" in p]
            if not calls:
                text = "".join(p.get("text", "") for p in parts if not p.get("thought") and "text" in p).strip()
                if not text:
                    text = "에엣…?! 잠깐 머릿속이 하얘졌어! 다시 한 번만 말해 줄래?"
                self._save_history(user.id, past + [user_turn, model_content])
                return text[:1500]

            # 모델의 functionCall 턴을 원본 그대로(thoughtSignature 보존) 추가
            contents.append(model_content)
            resp_parts = []
            for fc in calls:
                fname = fc.get("name", "")
                args = fc.get("args") or {}
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except Exception:
                        args = {}
                resp_parts.append({"functionResponse": {"name": fname, "response": self._run_tool(fname, args)}})
            contents.append({"role": "user", "parts": resp_parts})

        return "으음… 생각이 너무 길어져 버렸어! 조금만 짧게 다시 물어봐 줄래?"

    # ── 사용 제한 및 일일 캐시 정리 ───────────────────
    async def check_limit(self, user: discord.abc.User) -> str | None:
        today = datetime.datetime.now(KST).strftime("%Y-%m-%d")
        if today != self.usage_day:
            self.usage.clear()
            self.last_at.clear()
            self.usage_day = today
        if await self.bot.is_owner(user):
            return None
        if time.monotonic() - self.last_at.get(user.id, 0) < config.ASK_COOLDOWN:
            return "잠깐만~! 숨 좀 고르고 몇 초 뒤에 다시 이야기하자!"
        if self.usage.get(user.id, 0) >= config.ASK_DAILY_LIMIT:
            return f"와아… 오늘 벌써 {config.ASK_DAILY_LIMIT}번이나 수다 떨었네! 목 좀 축이고 내일 또 이야기하자, 약속!"
        return None

    async def handle(self, user, question: str) -> str:
        if not config.GEMINI_API_KEY:
            return "앗, 아직 대화 열쇠(`GEMINI_API_KEY`)가 연결되지 않았나 봐!"
        if not question.strip():
            return "응? 부른 거야?! 무슨 이야기든 해 줘, 듣고 있어!"
        blocked = await self.check_limit(user)
        if blocked:
            return blocked
        self.last_at[user.id] = time.monotonic()
        self.usage[user.id] = self.usage.get(user.id, 0) + 1
        try:
            return await self.answer(user, question)
        except Exception as e:
            log.error("대화 실패: %s", e)
            self.usage[user.id] = max(0, self.usage.get(user.id, 1) - 1)
            return "으앗… 잠깐 통신이 엉켰나 봐! 조금만 있다가 다시 불러 줄래?"

    # ── 진입점 ────────────────────────────────────────
    @app_commands.command(name="물어봐", description="하치와레와 수다를 떨거나 내전 픽 점지·멘탈 케어·오늘의 수련 운세를 물어봅니다.")
    @app_commands.describe(question="하고 싶은 말 (예: 내전 연패했어 위로해줘 / 오늘 옵치 힐러 골라줘 / 간식 추천!)")
    @app_commands.rename(question="질문")
    async def ask_cmd(self, interaction: discord.Interaction, question: str):
        await interaction.response.defer(thinking=True)
        reply = await self.handle(interaction.user, question)
        await interaction.followup.send(f"> {question[:200]}\n{reply}", allowed_mentions=discord.AllowedMentions.none())

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not self.bot.user or self.bot.user not in message.mentions:
            return
        if message.content.startswith(config.PREFIX):
            return
        question = message.content.replace(f"<@{self.bot.user.id}>", "").replace(f"<@!{self.bot.user.id}>", "").strip()
        async with message.channel.typing():
            reply = await self.handle(message.author, question)
        await message.reply(reply, mention_author=False, allowed_mentions=discord.AllowedMentions.none())


async def setup(bot):
    await bot.add_cog(Ask(bot))

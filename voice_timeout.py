"""특정 통화방 일일 누적 이용 시간 제한 (KST 기준 하루 총 6시간) + 실시간 접속 현황 DB 반영

* config.VOICE_TIMEOUT_CHANNEL_IDS 에 포함된 통화방 이용 시간을 유저별로 KST 날짜 단위로 합산한다.
* 중간에 나갔다가 다시 들어가거나 대상 통화방 간에 이동해도 같은 날 누적 시간이 유지된다.
* 하루 총 이용 시간이 config.VOICE_TIMEOUT_SECONDS(기본 6시간)에 도달하면 즉시 퇴장시키며,
  같은 날 다시 입장해도 즉시 퇴장시킨다.
* 누적 시간과 현재 접속 중인 통화방을 DB(bot_voice_daily)에 저장해 봇 재시작 후에도 유지되고,
  웹사이트 관리자 페이지에서 실시간으로 확인할 수 있다.
"""
import asyncio
import datetime
import logging
import time

import discord
from discord.ext import commands, tasks

import config

log = logging.getLogger("rakko.voice_timeout")
KST = datetime.timezone(datetime.timedelta(hours=9))


def _today_kst() -> str:
    return datetime.datetime.now(KST).strftime("%Y-%m-%d")


def _old_cutoff_kst(days: int = 7) -> str:
    return (datetime.datetime.now(KST) - datetime.timedelta(days=days)).strftime("%Y-%m-%d")


class VoiceTimeout(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db
        self._day: str = _today_kst()
        self._used: dict[int, float] = {}                  # user_id → 오늘 누적된 초(이미 정산된 시간)
        self._joined: dict[int, float] = {}                # user_id → 현재 활성 구간 시작 monotonic()
        self._active_ch: dict[int, tuple[str, str]] = {}   # user_id → (channel_id, channel_name)
        self._dirty: set[int] = set()                      # DB 반영 대기 user_id
        self._loaded = False
        self._load_lock = asyncio.Lock()

    async def cog_load(self):
        if self.bot.is_ready():
            await self._ensure_loaded()
        self.check_timeouts.change_interval(seconds=config.VOICE_TIMEOUT_CHECK_SECONDS)
        self.check_timeouts.start()

    async def cog_unload(self):
        self.check_timeouts.cancel()
        now = time.monotonic()
        for uid in list(self._joined):
            self._bank_active(uid, now, keep_active=False)
            self._set_active_ch(uid, None)
        for uid in list(self._active_ch):
            self._set_active_ch(uid, None)
        await self._flush()
        self._used.clear()
        self._joined.clear()
        self._active_ch.clear()
        self._dirty.clear()
        self._loaded = False

    def _is_main(self, guild: discord.Guild | None) -> bool:
        main = self.bot.main_guild()
        return guild is not None and main is not None and guild.id == main.id

    def _total_today(self, uid: int, now: float) -> float:
        base = self._used.get(uid, 0.0)
        if uid in self._joined:
            base += max(0.0, now - self._joined[uid])
        return base

    def _set_active_ch(self, uid: int, ch) -> bool:
        if ch is None:
            if self._active_ch.pop(uid, None) is not None:
                self._dirty.add(uid)
                return True
            return False
        val = (str(ch.id), ch.name)
        if self._active_ch.get(uid) != val:
            self._active_ch[uid] = val
            self._dirty.add(uid)
            return True
        return False

    def _bank_active(self, uid: int, now: float, *, keep_active: bool) -> float:
        if uid not in self._joined:
            return self._used.get(uid, 0.0)
        elapsed = max(0.0, now - self._joined[uid])
        total = self._used.get(uid, 0.0) + elapsed
        self._used[uid] = total
        if keep_active:
            self._joined[uid] = now
        else:
            self._joined.pop(uid, None)
        if elapsed > 0:
            self._dirty.add(uid)
        return total

    async def _flush(self):
        if not self._dirty:
            return
        dirty_ids = list(self._dirty)
        self._dirty.clear()
        payload = {}
        for uid in dirty_ids:
            ch_info = self._active_ch.get(uid)
            payload[uid] = {
                "used_seconds": int(self._used.get(uid, 0)),
                "active_channel_id": ch_info[0] if ch_info else None,
                "active_channel_name": ch_info[1] if ch_info else None,
            }
        try:
            await self.db.save_voice_daily(self._day, payload)
        except Exception as e:
            log.error("일일 통화방 이용 시간 저장 실패 (%d명, 다음 주기에 재시도): %s", len(payload), e)
            self._dirty.update(dirty_ids)

    async def _rollover_if_needed(self, now: float):
        cur_day = _today_kst()
        if cur_day == self._day:
            return
        saved_active = dict(self._active_ch)
        for uid in list(self._joined):
            self._bank_active(uid, now, keep_active=True)
            self._set_active_ch(uid, None)
        await self._flush()
        old_day = self._day
        self._day = cur_day
        self._used.clear()
        self._dirty.clear()
        for uid in list(self._joined):
            self._joined[uid] = now
            self._used[uid] = 0.0
            if uid in saved_active:
                self._active_ch[uid] = saved_active[uid]
            self._dirty.add(uid)
        await self._flush()
        log.info("🕛 통화방 일일 이용 시간 초기화 (KST %s → %s)", old_day, cur_day)
        try:
            await self.db.delete_old_voice_daily(_old_cutoff_kst(7))
        except Exception as e:
            log.warning("오래된 통화방 이용 기록 정리 실패: %s", e)

    async def _disconnect(self, member: discord.Member, reason: str, *, channel=None) -> bool:
        ch = channel or (member.voice.channel if member.voice else None)
        if ch is None:
            return True
        ch_name = ch.name
        try:
            await member.move_to(None, reason=reason)
            log.info("🔇 일일 통화방 한도(%d시간) 초과 퇴장: %s (채널 %s)",
                     config.VOICE_TIMEOUT_SECONDS // 3600, member, ch_name)
            return True
        except discord.Forbidden:
            log.warning("통화방 퇴장 권한 없음 (멤버 이동 권한 필요): %s (채널 %s)", member, ch_name)
            return False
        except discord.HTTPException as e:
            log.warning("통화방 자동 퇴장 실패 %s: %s", member, e)
            return False

    async def _seed_existing(self, skip_ids: set[int] = ()):
        guild = self.bot.main_guild()
        if guild is None:
            return
        now = time.monotonic()
        limit = config.VOICE_TIMEOUT_SECONDS
        for ch_id in config.VOICE_TIMEOUT_CHANNEL_IDS:
            ch = guild.get_channel(ch_id)
            if ch is None:
                continue
            # 멤버 캐시가 비어 있어도 _voice_states 기반(ch.voice_states)으로 전원 확인한다.
            vs_map = getattr(ch, "voice_states", None)
            if isinstance(vs_map, dict):
                candidate_ids = list(vs_map.keys())
            else:
                candidate_ids = [m.id for m in getattr(ch, "members", ())]

            for uid in candidate_ids:
                if uid in skip_ids:
                    continue
                member = guild.get_member(uid)
                if member is None:
                    try:
                        member = await guild.fetch_member(uid)
                    except discord.HTTPException:
                        continue
                if member.bot:
                    continue
                if self._total_today(uid, now) >= limit:
                    kicked = await self._disconnect(member, f"하루 통화방 이용 한도({limit // 3600}시간) 초과", channel=ch)
                    if kicked:
                        self._joined.pop(uid, None)
                        self._set_active_ch(uid, None)
                    continue
                if uid not in self._joined:
                    self._joined[uid] = now
                    self._used.setdefault(uid, 0.0)
                    self._dirty.add(uid)
                self._set_active_ch(uid, ch)

    async def _ensure_loaded(self) -> bool:
        if self._loaded:
            return False
        async with self._load_lock:
            if self._loaded:
                return False
            self._day = _today_kst()
            try:
                saved = await self.db.load_voice_daily(self._day)
                for uid, sec in saved.items():
                    self._used[uid] = max(self._used.get(uid, 0.0), float(sec))
                await self.db.clear_active_voice(self._day)
                self._loaded = True
            except Exception as e:
                log.error("일일 통화방 이용 기록 불러오기 실패 (다음 주기에 재시도): %s", e)
                return False
            await self._seed_existing()
            await self._flush()
            return True

    @commands.Cog.listener()
    async def on_ready(self):
        just_loaded = await self._ensure_loaded()
        if not just_loaded and self._loaded:
            await self._seed_existing()
            await self._flush()

    @commands.Cog.listener()
    async def on_resumed(self):
        await self._ensure_loaded()
        await self._rollover_if_needed(time.monotonic())
        await self._seed_existing()
        await self._flush()

    @commands.Cog.listener()
    async def on_voice_state_update(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ):
        if member.bot or not self._is_main(member.guild):
            return
        await self._ensure_loaded()
        now = time.monotonic()
        await self._rollover_if_needed(now)

        after_ch = after.channel
        if after_ch and after_ch.id in config.VOICE_TIMEOUT_CHANNEL_IDS:
            limit = config.VOICE_TIMEOUT_SECONDS
            if self._total_today(member.id, now) >= limit:
                self._bank_active(member.id, now, keep_active=False)
                kicked = await self._disconnect(member, f"하루 통화방 이용 한도({limit // 3600}시간) 초과", channel=after_ch)
                if kicked:
                    self._set_active_ch(member.id, None)
                await self._flush()
                return
            is_new = member.id not in self._joined
            if is_new:
                self._joined[member.id] = now
                self._used.setdefault(member.id, 0.0)
                self._dirty.add(member.id)
            ch_changed = self._set_active_ch(member.id, after_ch)
            if is_new or ch_changed:
                await self._flush()
        else:
            had_state = member.id in self._joined or member.id in self._active_ch
            self._bank_active(member.id, now, keep_active=False)
            self._set_active_ch(member.id, None)
            if had_state:
                await self._flush()

    @tasks.loop(seconds=30)
    async def check_timeouts(self):
        await self._ensure_loaded()
        guild = self.bot.main_guild()
        if guild is None:
            return
        now = time.monotonic()
        await self._rollover_if_needed(now)

        limit = config.VOICE_TIMEOUT_SECONDS
        kicked_now: set[int] = set()
        for uid in list(self._joined):
            member = guild.get_member(uid)
            ch = member.voice.channel if (member and member.voice) else None
            if ch is None:
                # 멤버 캐시가 없더라도 대상 통화방의 voice_states 에 남아 있으면 복구한다.
                for cid in config.VOICE_TIMEOUT_CHANNEL_IDS:
                    cand = guild.get_channel(cid)
                    vs_map = getattr(cand, "voice_states", None)
                    if isinstance(vs_map, dict) and uid in vs_map:
                        ch = cand
                        if member is None:
                            try:
                                member = await guild.fetch_member(uid)
                            except discord.HTTPException:
                                ch = None
                        break
            if ch is None or ch.id not in config.VOICE_TIMEOUT_CHANNEL_IDS or member is None:
                self._bank_active(uid, now, keep_active=False)
                self._set_active_ch(uid, None)
                continue
            total = self._bank_active(uid, now, keep_active=True)
            self._set_active_ch(uid, ch)
            if total >= limit:
                kicked = await self._disconnect(member, f"하루 통화방 이용 한도({limit // 3600}시간) 초과", channel=ch)
                if kicked:
                    self._joined.pop(uid, None)
                    self._set_active_ch(uid, None)
                    kicked_now.add(uid)

        # 게이트웨이 끊김/RESUMED 등으로 입장 이벤트를 놓친 인원도 주기적으로 스캔한다.
        await self._seed_existing(skip_ids=kicked_now)
        await self._flush()

    @check_timeouts.before_loop
    async def _wait_ready(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(VoiceTimeout(bot))

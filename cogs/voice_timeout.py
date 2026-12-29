"""특정 통화방 장기 체류(3시간 이상) 자동 퇴장

* config.VOICE_TIMEOUT_CHANNEL_IDS 에 포함된 통화방 입장 시각을 메모리에서 추적한다.
* 봇이 이미 켜져 있을 때 들어가 있던 인원도 on_ready 시점 기준으로 추적을 시작한다.
* config.VOICE_TIMEOUT_SECONDS 이상 머무르면 통화방에서 연결을 해제(move_to(None))한다.
"""
import logging
import time

import discord
from discord.ext import commands, tasks

import config

log = logging.getLogger("rakko.voice_timeout")


class VoiceTimeout(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        # user_id → (channel_id, joined_monotonic)
        self._joined: dict[int, tuple[int, float]] = {}

    async def cog_load(self):
        if self.bot.is_ready():
            self._seed_existing()
        self.check_timeouts.change_interval(seconds=config.VOICE_TIMEOUT_CHECK_SECONDS)
        self.check_timeouts.start()

    async def cog_unload(self):
        self.check_timeouts.cancel()
        self._joined.clear()

    def _is_main(self, guild: discord.Guild | None) -> bool:
        main = self.bot.main_guild()
        return guild is not None and main is not None and guild.id == main.id

    def _seed_existing(self):
        guild = self.bot.main_guild()
        if guild is None:
            return
        now = time.monotonic()
        for ch_id in config.VOICE_TIMEOUT_CHANNEL_IDS:
            ch = guild.get_channel(ch_id)
            if ch is None:
                continue
            for member in getattr(ch, "members", ()):
                if not member.bot and member.id not in self._joined:
                    self._joined[member.id] = (ch_id, now)

    @commands.Cog.listener()
    async def on_ready(self):
        self._seed_existing()

    @commands.Cog.listener()
    async def on_voice_state_update(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ):
        if member.bot or not self._is_main(member.guild):
            return
        after_ch = after.channel
        if after_ch and after_ch.id in config.VOICE_TIMEOUT_CHANNEL_IDS:
            cur = self._joined.get(member.id)
            # 같은 통화방 안에서 음소거/화면공유 등 상태만 바뀔 때는 타이머를 유지한다.
            if cur is None or cur[0] != after_ch.id:
                self._joined[member.id] = (after_ch.id, time.monotonic())
        else:
            self._joined.pop(member.id, None)

    @tasks.loop(seconds=30)
    async def check_timeouts(self):
        guild = self.bot.main_guild()
        if guild is None or not self._joined:
            return
        now = time.monotonic()
        limit = config.VOICE_TIMEOUT_SECONDS
        expired = [
            (uid, ch_id)
            for uid, (ch_id, joined_at) in list(self._joined.items())
            if now - joined_at >= limit
        ]
        for uid, ch_id in expired:
            member = guild.get_member(uid)
            if member is None or not member.voice or not member.voice.channel:
                self._joined.pop(uid, None)
                continue
            ch = member.voice.channel
            if ch.id != ch_id or ch.id not in config.VOICE_TIMEOUT_CHANNEL_IDS:
                self._joined.pop(uid, None)
                continue
            ch_name = ch.name
            try:
                await member.move_to(
                    None,
                    reason=f"특정 통화방 {limit // 3600}시간 이상 체류 자동 퇴장",
                )
                self._joined.pop(uid, None)
                log.info("🔇 통화방 %d시간 초과 자동 퇴장: %s (채널 %s)", limit // 3600, member, ch_name)
            except discord.Forbidden:
                log.warning("통화방 퇴장 권한 없음 (멤버 이동 권한 필요): %s (채널 %s)", member, ch_name)
            except discord.HTTPException as e:
                log.warning("통화방 자동 퇴장 실패 %s: %s", member, e)

    @check_timeouts.before_loop
    async def _wait_ready(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(VoiceTimeout(bot))

import random
import discord
from discord.ext import commands

VALORANT_HEROES = {
    "타격대": ["제트", "레이즈", "피닉스", "레이나", "요루", "네온", "아이소", "웨이레이"],
    "척후대": ["소바", "브리치", "스카이", "케이/오", "페이드", "게코", "테호"],
    "감시자": ["세이지", "사이퍼", "킬조이", "체임버", "데드록", "바이스", "비토"],
    "전략가": ["브림스톤", "바이퍼", "오멘", "아스트라", "하버", "클로브", "믹스"],
}

OVERWATCH_HEROES = {
    "탱커": [
        "디몬(D.Mon)", "디바(D.Va)", "도미나", "둠피스트", "라마트라", "라인하르트", "레킹볼",
        "로드호그", "마우가", "시그마", "오리사", "윈스턴", "자리야", "정커퀸", "해저드",
    ],
    "딜러": [
        "겐지", "리퍼", "메이", "바스티온", "벤데타", "벤처", "소전", "솔져: 76", "시메트라",
        "시에라", "시온", "안란", "애쉬", "에코", "엠레", "위도우메이커", "정크렛", "캐서디",
        "토르비욘", "트레이서", "파라", "프레야", "한조",
    ],
    "힐러": [
        "아나", "바티스트", "브리기테", "일리아리", "키리코", "독트린", "우양", "제트팩 캣",
        "라이프위버", "루시우", "메르시", "모이라", "젠야타", "주노", "솜브라", "미즈키",
    ],
}

GAME_SPECS = {
    "val": {
        "pool": VALORANT_HEROES,
        "placeholder": "🎯 발로란트 역할군을 선택하세요",
        "title": "🎯 발로란트 요원 추천 완료!",
        "unit": "요원",
        "color": discord.Color.red(),
        "options": [
            discord.SelectOption(label="타격대", value="타격대", description="돌파 및 교전 중심 요원", emoji="⚔️"),
            discord.SelectOption(label="척후대", value="척후대", description="정보 수집 및 진입 보조 요원", emoji="🏹"),
            discord.SelectOption(label="감시자", value="감시자", description="수비 및 후방 경계 요원", emoji="🛡️"),
            discord.SelectOption(label="전략가", value="전략가", description="연막 및 전장 통제 요원", emoji="☁️"),
            discord.SelectOption(label="전체 상관없이 랜덤", value="랜덤", description="모든 발로란트 요원 중 추천", emoji="🎲"),
        ],
    },
    "ow": {
        "pool": OVERWATCH_HEROES,
        "placeholder": "🛡️ 오버워치 역할군을 선택하세요",
        "title": "🛡️ 오버워치 영웅 추천 완료!",
        "unit": "영웅",
        "color": discord.Color.orange(),
        "options": [
            discord.SelectOption(label="탱커", value="탱커", description="돌격 영웅 중 랜덤 추천", emoji="🛡️"),
            discord.SelectOption(label="딜러", value="딜러", description="공격 영웅 중 랜덤 추천", emoji="⚔️"),
            discord.SelectOption(label="힐러", value="힐러", description="지원 영웅 중 랜덤 추천", emoji="💉"),
            discord.SelectOption(label="전체 상관없이 랜덤", value="랜덤", description="모든 오버워치 영웅 중 추천", emoji="🎲"),
        ],
    },
}


class RolePickerView(discord.ui.View):
    def __init__(self, author_id: int, spec_key: str):
        super().__init__(timeout=120)
        self.author_id = author_id
        self.spec = GAME_SPECS[spec_key]
        sel = discord.ui.Select(placeholder=self.spec["placeholder"], options=self.spec["options"])
        sel.callback = self.on_select
        self.add_item(sel)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message("❌ 명령어를 호출한 본인만 선택할 수 있습니다.", ephemeral=True)
            return False
        return True

    async def on_select(self, interaction: discord.Interaction):
        role = interaction.data["values"][0]
        pool = self.spec["pool"]
        if role == "랜덤":
            pairs = [(r, h) for r, heroes in pool.items() for h in heroes]
            actual_role, chosen = random.choice(pairs)
            role_display = f"전체 랜덤 (추첨된 역할군: {actual_role})"
        else:
            chosen = random.choice(pool[role])
            role_display = role

        embed = discord.Embed(
            title=self.spec["title"],
            description=f"**선택 역할군:** `{role_display}`\n\n✨ **추천 {self.spec['unit']}:** **{chosen}**",
            color=self.spec["color"],
        )
        embed.set_footer(text=f"추첨 요청자: {interaction.user.display_name}")
        await interaction.response.edit_message(content=None, embed=embed, view=None)


class HeroPickerView(discord.ui.View):
    def __init__(self, author_id: int):
        super().__init__(timeout=120)
        self.author_id = author_id

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message("❌ 명령어를 호출한 본인만 선택할 수 있습니다.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="발로란트", style=discord.ButtonStyle.danger, emoji="🎯")
    async def valorant_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(
            content="🎯 **[발로란트]** 원하시는 역할군을 선택해 주세요.",
            embed=None,
            view=RolePickerView(self.author_id, "val"),
        )

    @discord.ui.button(label="오버워치", style=discord.ButtonStyle.primary, emoji="🛡️")
    async def overwatch_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(
            content="🛡️ **[오버워치]** 원하시는 역할군을 선택해 주세요.",
            embed=None,
            view=RolePickerView(self.author_id, "ow"),
        )


class HeroPicker(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.hybrid_command(name="랜덤캐릭터", description="발로란트 또는 오버워치의 역할군별 랜덤 영웅/요원을 추천합니다.")
    async def pick_hero(self, ctx: commands.Context):
        await ctx.send("🎮 **랜덤 캐릭터 추천**: 게임을 선택해 주세요!", view=HeroPickerView(ctx.author.id))


async def setup(bot):
    await bot.add_cog(HeroPicker(bot))

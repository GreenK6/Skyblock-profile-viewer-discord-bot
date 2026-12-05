"""Discord commands and presentation. Run with: python bot.py"""

import asyncio
import logging
import os
from collections.abc import Callable

import aiohttp
import discord
from discord import app_commands
from dotenv import load_dotenv

from api import ApiError, HypixelApi
from cache import CachedValue
from progression import (
    CollectionReport, PlayerProfile, SkillProgress, get_collection_progress,
    get_election_report, get_skill_progress, get_skyblock_level, select_profile,
    strongest_collections, weakest_collections,
)

DISCLAIMER = "Not affiliated with or endorsed by Hypixel."
LOGGER = logging.getLogger(__name__)


def make_embed(title: str, description: str = "", *, data_note: str = "", error: bool = False) -> discord.Embed:
    embed = discord.Embed(title=title[:256], description=description[:4096],
                          color=discord.Color.red() if error else discord.Color.teal())
    embed.set_footer(text=f"{data_note} | {DISCLAIMER}" if data_note else DISCLAIMER)
    return embed


def add_field(embed: discord.Embed, title: str, value: str, inline: bool = False) -> None:
    # Keep all text within Discord embed limits, including unexpectedly long API names.
    embed.add_field(name=title[:256], value=(value or "Unavailable")[:1024], inline=inline)


def cache_note(result: CachedValue) -> str:
    if result.from_cache:
        return f"Shared cached data, {result.age_seconds}s old"
    return "Freshly retrieved data"


def profile_embed(title: str, player_name: str, profile: PlayerProfile, result: CachedValue) -> discord.Embed:
    return make_embed(f"{player_name} | {title}",
                      f"Profile: **{profile.name}** ({profile.mode})\n"
                      f"Available profiles: {', '.join(profile.available_names)}",
                      data_note=cache_note(result))


def level_summary(profile: PlayerProfile) -> str:
    level = get_skyblock_level(profile.member)
    if level is None:
        return "SkyBlock level data is unavailable."
    return (f"**Level {level.level}** | {level.total_xp:,} total SkyBlock XP\n"
            f"{level.xp_into_level}/100 XP into this level\n"
            f"**{level.xp_to_next} XP** to the next 100-XP threshold")


def skill_lines(skills: list[SkillProgress]) -> str:
    return "\n".join(
        f"**{skill.name}**: {skill.level}/{skill.cap}"
        + (f" ({skill.cap_note})" if skill.cap_note else "") for skill in skills
    ) or "Skill data is unavailable or hidden."


def collection_lines(entries) -> str:
    return "\n".join(f"**{item.name}**: {item.tier}/{item.max_tier} ({item.completion:.0%})"
                     for item in entries) or "No visible collection data."


def add_collection_fields(embed: discord.Embed, report: CollectionReport) -> None:
    if not report.entries:
        add_field(embed, "Collections", "Collection data or definitions are unavailable.")
        return
    add_field(embed, "Strongest collections" if report.complete_data else "Visible collection progress (lower bound)",
              collection_lines(strongest_collections(report)), True)
    add_field(embed, "Weakest collections", collection_lines(weakest_collections(report)) if report.complete_data else
              "Cannot rank reliably because some co-op members have hidden collection data.", True)
    add_field(embed, "Collection coverage", f"{report.visible_members}/{report.total_members} member(s) with visible collection data. "
              "Ranked by completed tier fraction using co-op totals; tiers are estimated from the resource thresholds.")


def add_missing_xp_fields(embed: discord.Embed, skills: list[SkillProgress], collections: CollectionReport) -> None:
    if skills:
        estimated_skill_xp = sum(skill.missing_skyblock_xp for skill in skills)
        add_field(embed, "Remaining skill SkyBlock XP (estimated)",
                  f"**{estimated_skill_xp:,} XP** within evaluated skill caps. "
                  "Hidden skills, cosmetic skills, and unverified cap increases are not included.")
        next_skills = sorted((skill for skill in skills if skill.next_level_reward and skill.next_level_cost is not None),
                             key=lambda skill: (skill.next_level_cost, -skill.next_level_reward))[:6]
        add_field(embed, "Next skill milestones (lowest skill XP first)", "\n".join(
            f"{skill.name} {skill.level + 1}: {skill.next_level_cost:,} skill XP -> **+{skill.next_level_reward} SB XP**"
            for skill in next_skills) or "No additional eligible skill milestones found.")
    else:
        add_field(embed, "Skills", "No usable skill data returned.")
    if collections.complete_data and collections.entries:
        estimated_collection_xp = sum(item.missing_skyblock_xp for item in collections.entries)
        add_field(embed, "Remaining collection SkyBlock XP (estimated)", f"**{estimated_collection_xp:,} XP** across public collection definitions.")
        next_collections = sorted((item for item in collections.entries if item.next_tier_cost is not None),
                                  key=lambda item: (item.next_tier_cost, item.name.casefold()))[:6]
        add_field(embed, "Next collection milestones (lowest item count first)", "\n".join(
            f"{item.name} {item.tier + 1}: {item.next_tier_cost:,} more items -> **+4 SB XP**"
            for item in next_collections) or "No incomplete collection milestones found.")
    else:
        add_field(embed, "Remaining collection XP", "Unavailable: incomplete co-op collection data or resource definitions.")
    add_field(embed, "Scope", "These are skill and collection estimates, not all missing SkyBlock XP. Museum, slayers, minions, and other sources are not evaluated. Item counts and skill XP are not time or cost estimates.")


def election_embed(result: CachedValue) -> discord.Embed:
    election = get_election_report(result.value)
    embed = make_embed("SkyBlock mayor and election", data_note=cache_note(result))
    add_field(embed, f"Current mayor: {election.mayor_name}", "\n".join(election.mayor_perks) or "No perk information returned.")
    if election.minister_name:
        add_field(embed, f"Current minister: {election.minister_name}", "\n".join(election.minister_perks) or "No perk information returned.")
    else:
        add_field(embed, "Current minister", "None reported by the API.")
    year = f"Year {election.election_year}" if election.election_year is not None else "Year not reported"
    if election.candidates:
        add_field(embed, f"Ongoing election | {year}", "Vote totals are visible." if election.votes_visible else "Vote totals are hidden or unavailable; no projected winner.")
        for index, candidate in enumerate(election.candidates):
            label = candidate.name
            if candidate.votes is not None and candidate.vote_share is not None:
                label += f" | {candidate.votes:,} votes ({candidate.vote_share:.1f}%)"
            add_field(embed, label, ", ".join(candidate.perks) or "No perk information returned.", True)
        if election.votes_visible:
            leader = election.candidates[0]
            tied = [candidate.name for candidate in election.candidates if candidate.votes == leader.votes]
            projection = f"**{leader.name}** leads on currently reported votes." if len(tied) == 1 else f"Reported vote tie: {', '.join(tied)}."
            add_field(embed, "Next term outlook", projection + " This is not a final result. Minister selection and future candidate lineups are not guaranteed.")
    else:
        add_field(embed, "Ongoing election", "No candidates are currently reported. Future lineups are not available until published by Hypixel.")
    return embed


class SkyBlockBot(discord.Client):
    def __init__(self, api_key: str, guild_id: int):
        # Slash commands do not require the privileged Message Content intent.
        super().__init__(intents=discord.Intents.default(), allowed_mentions=discord.AllowedMentions.none())
        self.api_key = api_key
        self.guild_id = guild_id
        self.tree = app_commands.CommandTree(self)
        self.http_session: aiohttp.ClientSession | None = None
        self.hypixel: HypixelApi

    async def setup_hook(self) -> None:
        self.http_session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12))
        self.hypixel = HypixelApi(self.http_session, self.api_key)
        # Register commands only in the private server, not globally.
        guild = discord.Object(id=self.guild_id)
        self.tree.copy_global_to(guild=guild)
        await self.tree.sync(guild=guild)
        LOGGER.info("Registered slash commands for configured Discord server.")

    async def on_ready(self) -> None:
        LOGGER.info("SkyBlock bot connected as %s", self.user)

    async def close(self) -> None:
        if self.http_session is not None:
            await self.http_session.close()
        await super().close()


def register_commands(bot: SkyBlockBot) -> None:
    async def run_command(interaction: discord.Interaction, operation: Callable) -> None:
        if interaction.guild_id != bot.guild_id:
            await interaction.response.send_message(embed=make_embed("Not available", "This bot is restricted to its configured private server.", error=True), ephemeral=True)
            return
        await interaction.response.defer(thinking=True)
        try:
            embed = await operation()
        except (ApiError, ValueError) as error:
            embed = make_embed("Could not complete the request", str(error), error=True)
        except Exception as error:
            # Do not dump API responses, HTTP headers or credentials into logs.
            LOGGER.error("Command failed: %s", type(error).__name__)
            embed = make_embed("Unexpected error", "Ask the bot owner to check the application logs.", error=True)
        await interaction.followup.send(embed=embed)

    async def load_profile(username: str, profile_name: str | None):
        account = await bot.hypixel.resolve_username(username)
        result = await bot.hypixel.get_profiles(account["id"])
        profile = select_profile(result.value, account["id"], profile_name)
        return account["name"], profile, result

    @bot.tree.command(name="skyblock", description="View a player's SkyBlock level, skills, and collection overview.")
    @app_commands.describe(username="Minecraft Java username", profile="Optional fruit profile name, e.g. Apple")
    async def skyblock(interaction: discord.Interaction, username: str, profile: str | None = None):
        async def operation():
            name, selected, result = await load_profile(username, profile)
            embed = profile_embed("SkyBlock overview", name, selected, result)
            add_field(embed, "SkyBlock level", level_summary(selected))
            # Do not discard the profile overview if a public resource is unavailable.
            try:
                skills = get_skill_progress(selected.member, (await bot.hypixel.get_skills()).value)
                add_field(embed, "Skill levels", skill_lines(skills))
            except ApiError as error:
                add_field(embed, "Skill levels", str(error))
            try:
                collections = get_collection_progress(selected, (await bot.hypixel.get_collections()).value)
                add_collection_fields(embed, collections)
            except ApiError as error:
                add_field(embed, "Collections", str(error))
            return embed
        await run_command(interaction, operation)

    @bot.tree.command(name="missingxp", description="Estimate missing SkyBlock XP from skills and collections.")
    @app_commands.describe(username="Minecraft Java username", profile="Optional fruit profile name")
    async def missingxp(interaction: discord.Interaction, username: str, profile: str | None = None):
        async def operation():
            name, selected, result = await load_profile(username, profile)
            embed = profile_embed("Missing SkyBlock XP", name, selected, result)
            add_field(embed, "Current level", level_summary(selected))
            skill_data, collection_data = await asyncio.gather(bot.hypixel.get_skills(), bot.hypixel.get_collections())
            skills = get_skill_progress(selected.member, skill_data.value)
            collections = get_collection_progress(selected, collection_data.value)
            add_missing_xp_fields(embed, skills, collections)
            return embed
        await run_command(interaction, operation)

    @bot.tree.command(name="skills", description="View skill levels and progress toward the next level.")
    @app_commands.describe(username="Minecraft Java username", profile="Optional fruit profile name")
    async def skills(interaction: discord.Interaction, username: str, profile: str | None = None):
        async def operation():
            name, selected, result = await load_profile(username, profile)
            embed = profile_embed("Skills", name, selected, result)
            entries = get_skill_progress(selected.member, (await bot.hypixel.get_skills()).value)
            for skill in entries[:20]:
                next_level = f"{skill.next_level_cost:,} skill XP to next level" if skill.next_level_cost is not None else "At evaluated cap"
                add_field(embed, f"{skill.name}: {skill.level}/{skill.cap}",
                          next_level + (f"\n{skill.cap_note}" if skill.cap_note else ""), True)
            if not entries:
                add_field(embed, "Skills", "Skill data is hidden or unavailable.")
            return embed
        await run_command(interaction, operation)

    @bot.tree.command(name="collections", description="View strongest and weakest co-op collection milestones.")
    @app_commands.describe(username="Minecraft Java username", profile="Optional fruit profile name")
    async def collections(interaction: discord.Interaction, username: str, profile: str | None = None):
        async def operation():
            name, selected, result = await load_profile(username, profile)
            embed = profile_embed("Collections", name, selected, result)
            report = get_collection_progress(selected, (await bot.hypixel.get_collections()).value)
            add_collection_fields(embed, report)
            return embed
        await run_command(interaction, operation)

    @bot.tree.command(name="election", description="Show the current mayor, perks, and the ongoing election outlook.")
    async def election(interaction: discord.Interaction):
        async def operation():
            return election_embed(await bot.hypixel.get_election())
        await run_command(interaction, operation)

    @bot.tree.error
    async def on_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
        LOGGER.warning("Discord command error: %s", type(error).__name__)
        embed = make_embed("Command error", "The command could not be completed.", error=True)
        if interaction.response.is_done():
            await interaction.followup.send(embed=embed, ephemeral=True)
        else:
            await interaction.response.send_message(embed=embed, ephemeral=True)


def main() -> None:
    load_dotenv()
    discord_token = os.getenv("DISCORD_TOKEN", "REPLACE-ME").strip()
    hypixel_api_key = os.getenv("HYPIXEL_API_KEY", "REPLACE-ME").strip()
    discord_guild_id = os.getenv("DISCORD_GUILD_ID", "REPLACE-ME").strip()
    if any(not value or value == "REPLACE-ME" for value in (discord_token, hypixel_api_key, discord_guild_id)):
        raise SystemExit("Copy .env.example to .env and replace all REPLACE-ME values before running the bot.")
    if not discord_guild_id.isdecimal() or int(discord_guild_id) <= 0:
        raise SystemExit("DISCORD_GUILD_ID must be the numeric ID of your private Discord server.")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    bot = SkyBlockBot(hypixel_api_key, int(discord_guild_id))
    register_commands(bot)
    bot.run(discord_token)


if __name__ == "__main__":
    main()

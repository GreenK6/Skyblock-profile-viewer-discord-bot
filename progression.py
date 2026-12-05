"""Pure SkyBlock calculations; no Discord or network access in this module."""

from dataclasses import dataclass
from math import isfinite, ceil
from typing import Any

# SkyBlock XP rewards are game rules, not skill XP. Keep these constants easy to
# update after game patches. Source: https://hypixelskyblock.minecraft.wiki/w/SkyBlock_Levels
COLLECTION_TIER_SKYBLOCK_XP = 4
XP_PER_SKYBLOCK_LEVEL = 100
XP_REWARD_SKILLS = frozenset({
    "FARMING", "MINING", "COMBAT", "FORAGING", "FISHING", "ENCHANTING",
    "ALCHEMY", "CARPENTRY", "TAMING", "HUNTING",
})


def mapping(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def number(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value) and value >= 0:
        return value
    return None


def name_from_key(key: str) -> str:
    return key.replace("_", " ").title()


@dataclass(frozen=True)
class PlayerProfile:
    name: str
    mode: str
    member: dict
    members: dict
    available_names: tuple[str, ...]


def select_profile(data: dict, player_uuid: str, profile_name: str | None = None) -> PlayerProfile:
    """Select the named fruit profile, or the currently selected profile."""
    player_uuid = player_uuid.replace("-", "").lower()
    profiles = []
    for profile in data.get("profiles") or []:
        if not isinstance(profile, dict):
            continue
        members = {key.replace("-", "").lower(): value for key, value in mapping(profile.get("members")).items()}
        if isinstance(members.get(player_uuid), dict):
            profiles.append((profile, members))
    if not profiles:
        raise ValueError("No accessible SkyBlock profiles were found for this player.")
    available_names = tuple(str(profile.get("cute_name", "Unknown")) for profile, _ in profiles)
    if profile_name and profile_name.strip():
        selected = next((entry for entry in profiles if str(entry[0].get("cute_name", "")).casefold() == profile_name.strip().casefold()), None)
        if selected is None:
            raise ValueError("Profile not found. Available profiles: " + ", ".join(available_names))
    else:
        selected = next((entry for entry in profiles if entry[0].get("selected") is True), None)
        if selected is None:
            if len(profiles) != 1:
                raise ValueError("Choose a profile: " + ", ".join(available_names))
            selected = profiles[0]
    profile, members = selected
    return PlayerProfile(str(profile.get("cute_name", "Unknown")), str(profile.get("game_mode") or "normal"), members[player_uuid], members, available_names)


@dataclass(frozen=True)
class LevelProgress:
    total_xp: int
    level: int
    xp_into_level: int
    xp_to_next: int


def get_skyblock_level(member: dict) -> LevelProgress | None:
    experience = number(mapping(member.get("leveling")).get("experience"))
    if experience is None:
        return None
    total_xp = int(experience)
    level, xp_into_level = divmod(total_xp, XP_PER_SKYBLOCK_LEVEL)
    return LevelProgress(total_xp, level, xp_into_level, XP_PER_SKYBLOCK_LEVEL - xp_into_level)


def skill_level_reward(level: int) -> int:
    if 1 <= level <= 10:
        return 5
    if 11 <= level <= 25:
        return 10
    if 26 <= level <= 50:
        return 20
    if 51 <= level <= 60:
        return 30
    return 0


@dataclass(frozen=True)
class SkillProgress:
    name: str
    key: str
    experience: float
    level: int
    cap: int
    next_level_cost: int | None
    next_level_reward: int
    missing_skyblock_xp: int
    cap_note: str = ""


def get_skill_progress(member: dict, resource: dict) -> list[SkillProgress]:
    # Modern profile format uses player_data.experience.SKILL_*.
    # Support older profile fixtures without making absent/hidden data into zero.
    experience_map = mapping(mapping(member.get("player_data")).get("experience"))
    skills = []
    for raw_key, definition in mapping(resource.get("skills")).items():
        if not isinstance(definition, dict):
            continue
        key = raw_key.upper().removeprefix("SKILL_")
        experience = number(experience_map.get("SKILL_" + key))
        if experience is None:
            experience = number(experience_map.get(key))
        if experience is None:
            experience = number(member.get("experience_skill_" + key.lower()))
        if experience is None:
            continue
        thresholds = sorted({
            (int(row["level"]), int(row["totalExpRequired"]))
            for row in definition.get("levels", [])
            if isinstance(row, dict) and number(row.get("level")) is not None
            and number(row.get("totalExpRequired")) is not None and row["level"] > 0
        })
        if not thresholds:
            continue
        advertised_cap = number(definition.get("maxLevel"))
        cap = min(int(advertised_cap) if advertised_cap else thresholds[-1][0], thresholds[-1][0])
        cap_note = ""
        if key == "FARMING":
            perks = mapping(mapping(member.get("jacobs_contest")).get("perks"))
            purchased = number(perks.get("farming_level_cap"))
            cap = min(cap, 50 + min(10, int(purchased or 0)))
            if purchased is None:
                cap_note = "base cap; extra levels not verified"
        elif key == "TAMING":
            # Do not guess pet-sacrifice unlocks from potentially incomplete data.
            cap = min(cap, 50)
            cap_note = "base cap; levels above 50 not evaluated"
        elif key == "RUNECRAFTING":
            cap_note = "XP-derived; rank restrictions not checked"
        elif key == "FORAGING":
            cap_note = "XP-derived; cap unlocks not checked"
        level = max((level for level, required in thresholds if level <= cap and experience >= required), default=0)
        next_required = next((required for target, required in thresholds if target == level + 1 and target <= cap), None)
        reward_eligible = key in XP_REWARD_SKILLS
        next_reward = skill_level_reward(level + 1) if reward_eligible and next_required is not None else 0
        remaining_reward = sum(skill_level_reward(target) for target, _ in thresholds if level < target <= cap) if reward_eligible else 0
        skills.append(SkillProgress(str(definition.get("name") or name_from_key(key)), key, experience, level, cap,
                                    max(0, ceil(next_required - experience)) if next_required is not None else None,
                                    next_reward, remaining_reward, cap_note))
    return sorted(skills, key=lambda skill: skill.name.casefold())


@dataclass(frozen=True)
class CollectionProgress:
    name: str
    item_key: str
    amount: int
    tier: int
    max_tier: int
    next_tier_cost: int | None

    @property
    def completion(self) -> float:
        return self.tier / self.max_tier

    @property
    def missing_skyblock_xp(self) -> int:
        return (self.max_tier - self.tier) * COLLECTION_TIER_SKYBLOCK_XP


@dataclass(frozen=True)
class CollectionReport:
    entries: tuple[CollectionProgress, ...]
    visible_members: int
    total_members: int

    @property
    def complete_data(self) -> bool:
        return self.total_members > 0 and self.visible_members == self.total_members


def get_collection_progress(profile: PlayerProfile, resource: dict) -> CollectionReport:
    # Collection milestones are based on the co-op's total contribution. If a
    # member's collection API is disabled, do not claim the missing tiers are real.
    visible_maps = [member["collection"] for member in profile.members.values()
                    if isinstance(member, dict) and isinstance(member.get("collection"), dict)]
    amounts: dict[str, int] = {}
    for collection_map in visible_maps:
        for item_key, value in collection_map.items():
            amount = number(value)
            if amount is not None:
                amounts[item_key] = amounts.get(item_key, 0) + int(amount)
    entries = []
    if visible_maps:
        for category in mapping(resource.get("collections")).values():
            for item_key, definition in mapping(mapping(category).get("items")).items():
                if not isinstance(definition, dict):
                    continue
                thresholds = sorted({(int(row["tier"]), int(row["amountRequired"]))
                    for row in definition.get("tiers", [])
                    if isinstance(row, dict) and number(row.get("tier")) is not None
                    and number(row.get("amountRequired")) is not None and row["tier"] > 0})
                if not thresholds:
                    continue
                max_tier = min(int(number(definition.get("maxTiers")) or thresholds[-1][0]), thresholds[-1][0])
                if max_tier < 1:
                    continue
                amount = amounts.get(item_key, 0)
                tier = max((tier for tier, required in thresholds if tier <= max_tier and amount >= required), default=0)
                next_required = next((required for target, required in thresholds if target == tier + 1 and target <= max_tier), None)
                entries.append(CollectionProgress(str(definition.get("name") or name_from_key(item_key)), item_key,
                                                  amount, tier, max_tier, max(0, next_required - amount) if next_required is not None else None))
    return CollectionReport(tuple(entries), len(visible_maps), len(profile.members))


def strongest_collections(report: CollectionReport, limit: int = 5) -> list[CollectionProgress]:
    return sorted(report.entries, key=lambda item: (-item.completion, -item.tier, item.name.casefold()))[:limit]


def weakest_collections(report: CollectionReport, limit: int = 5) -> list[CollectionProgress]:
    if not report.complete_data:
        return []
    return sorted(report.entries, key=lambda item: (item.completion, item.tier, item.name.casefold()))[:limit]


@dataclass(frozen=True)
class ElectionCandidate:
    name: str
    votes: int | None
    vote_share: float | None
    perks: tuple[str, ...]


@dataclass(frozen=True)
class ElectionReport:
    mayor_name: str
    mayor_perks: tuple[str, ...]
    minister_name: str | None
    minister_perks: tuple[str, ...]
    election_year: int | None
    candidates: tuple[ElectionCandidate, ...]
    votes_visible: bool


def perk_names(person: dict) -> tuple[str, ...]:
    return tuple(str(perk["name"]) for perk in (person.get("perks") or []) if isinstance(perk, dict) and perk.get("name"))


def get_election_report(data: dict) -> ElectionReport:
    mayor = mapping(data.get("mayor"))
    minister = mapping(mayor.get("minister")) or mapping(data.get("minister"))
    current = mapping(data.get("current"))
    candidates = [candidate for candidate in (current.get("candidates") or []) if isinstance(candidate, dict)]
    votes = [number(candidate.get("votes")) for candidate in candidates]
    # Hypixel may withhold vote counts; zero totals are not evidence of a tie.
    visible = bool(votes) and all(vote is not None for vote in votes) and sum(vote or 0 for vote in votes) > 0
    total_votes = sum(vote or 0 for vote in votes)
    result = [ElectionCandidate(str(candidate.get("name") or "Unknown"), int(vote) if visible and vote is not None else None,
                                100 * vote / total_votes if visible and vote is not None else None, perk_names(candidate))
              for candidate, vote in zip(candidates, votes)]
    if visible:
        result.sort(key=lambda candidate: -(candidate.votes or 0))
    year = number(current.get("year"))
    return ElectionReport(str(mayor.get("name") or "Unavailable"), perk_names(mayor),
                          str(minister["name"]) if minister.get("name") else None, perk_names(minister),
                          int(year) if year is not None else None, tuple(result), visible)

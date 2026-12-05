"""Network access, endpoint-specific caches, and conservative rate limits."""

import asyncio
import re
import time
from collections import deque
from typing import Any

import aiohttp

from cache import CachedValue, SharedCache

HYPIXEL_BASE_URL = "https://api.hypixel.net"
MOJANG_BASE_URL = "https://api.minecraftservices.com/minecraft/profile/lookup/name"
PROFILE_CACHE_SECONDS = 300
USERNAME_CACHE_SECONDS = 86400
RESOURCE_CACHE_SECONDS = 86400
ELECTION_CACHE_SECONDS = 300
# Local guardrail, NOT Hypixel's official allowance. One bot process is assumed.
MAX_AUTHENTICATED_REQUESTS = 15
REQUEST_WINDOW_SECONDS = 300


class ApiError(Exception):
    """An error message safe to show to Discord users."""


class HypixelApi:
    def __init__(self, session: aiohttp.ClientSession, api_key: str):
        self.session = session
        self.api_key = api_key
        self.profile_cache: SharedCache[dict] = SharedCache(PROFILE_CACHE_SECONDS)
        self.username_cache: SharedCache[dict] = SharedCache(USERNAME_CACHE_SECONDS)
        self.resource_cache: SharedCache[dict] = SharedCache(RESOURCE_CACHE_SECONDS)
        self.election_cache: SharedCache[dict] = SharedCache(ELECTION_CACHE_SECONDS)
        self.request_lock = asyncio.Lock()
        self.authenticated_request_times: deque[float] = deque()
        self.hypixel_blocked_until = 0.0
        self.last_hypixel_request = 0.0

    @staticmethod
    def _seconds(value: str | None, default: int = 0) -> int:
        try:
            return max(0, int(float(value))) if value is not None else default
        except (ValueError, OverflowError):
            return default

    async def _request_hypixel(
        self, path: str, *, params: dict | None = None, authenticated: bool = False
    ) -> dict[str, Any]:
        async with self.request_lock:
            now = time.monotonic()
            if now < self.hypixel_blocked_until:
                raise ApiError("Hypixel is rate limiting requests. Please try again later.")

            while (self.authenticated_request_times and
                   now - self.authenticated_request_times[0] >= REQUEST_WINDOW_SECONDS):
                self.authenticated_request_times.popleft()

            if authenticated and len(self.authenticated_request_times) >= MAX_AUTHENTICATED_REQUESTS:
                raise ApiError("The bot's API request budget is temporarily exhausted. Try again in a few minutes.")

            # Pace outgoing requests even when several users submit commands together.
            await asyncio.sleep(max(0, 0.5 - (now - self.last_hypixel_request)))
            self.last_hypixel_request = time.monotonic()
            if authenticated:
                self.authenticated_request_times.append(self.last_hypixel_request)
            headers = {"API-Key": self.api_key} if authenticated else {}
            try:
                async with self.session.get(
                    HYPIXEL_BASE_URL + path, params=params, headers=headers,
                    allow_redirects=False,
                ) as response:
                    if response.status == 429:
                        delay = max(60, self._seconds(response.headers.get("Retry-After")),
                                    self._seconds(response.headers.get("RateLimit-Reset")))
                        self.hypixel_blocked_until = time.monotonic() + delay
                        raise ApiError("Hypixel is rate limiting requests. Please try again later.")
                    if authenticated and response.headers.get("RateLimit-Remaining") == "0":
                        delay = max(1, self._seconds(response.headers.get("RateLimit-Reset"), 60))
                        self.hypixel_blocked_until = time.monotonic() + delay
                    if response.status == 403:
                        raise ApiError("Hypixel denied access. Ask the bot owner to check the API key.")
                    if response.status != 200:
                        raise ApiError(f"Hypixel returned HTTP {response.status}. Please try again later.")
                    data = await response.json()
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as error:
                raise ApiError("Could not read the Hypixel API response. Please try again later.") from error
            if not isinstance(data, dict) or data.get("success") is not True:
                raise ApiError("Hypixel did not return a successful response.")
            return data

    async def resolve_username(self, username: str) -> dict:
        username = username.strip()
        if not re.fullmatch(r"[A-Za-z0-9_]{1,16}", username):
            raise ApiError("Enter a valid Minecraft Java username (letters, numbers, underscores).")

        async def fetch() -> dict:
            try:
                async with self.session.get(f"{MOJANG_BASE_URL}/{username}", allow_redirects=False) as response:
                    if response.status in (204, 404):
                        return {"not_found": True}
                    if response.status != 200:
                        raise ApiError("Minecraft username lookup is temporarily unavailable.")
                    data = await response.json()
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as error:
                raise ApiError("Could not look up that Minecraft username.") from error
            if not isinstance(data, dict) or not re.fullmatch(r"[0-9a-fA-F]{32}", str(data.get("id", ""))):
                raise ApiError("Minecraft returned an invalid account identifier.")
            return {"id": data["id"].lower(), "name": data.get("name", username)}

        result = await self.username_cache.get_or_fetch(username.lower(), fetch)
        if result.value.get("not_found"):
            raise ApiError("No Minecraft account was found with that username.")
        return result.value

    async def get_profiles(self, player_uuid: str) -> CachedValue[dict]:
        # All commands and all users share this UUID-keyed cache. The API returns
        # every profile for that player, so switching profile names costs no request.
        player_uuid = player_uuid.replace("-", "").lower()
        if not re.fullmatch(r"[0-9a-f]{32}", player_uuid):
            raise ApiError("Invalid Minecraft account identifier.")
        return await self.profile_cache.get_or_fetch(
            player_uuid,
            lambda: self._request_hypixel("/v2/skyblock/profiles", params={"uuid": player_uuid}, authenticated=True),
        )

    async def get_skills(self) -> CachedValue[dict]:
        return await self.resource_cache.get_or_fetch(
            "skills", lambda: self._request_hypixel("/v2/resources/skyblock/skills")
        )

    async def get_collections(self) -> CachedValue[dict]:
        return await self.resource_cache.get_or_fetch(
            "collections", lambda: self._request_hypixel("/v2/resources/skyblock/collections")
        )

    async def get_election(self) -> CachedValue[dict]:
        return await self.election_cache.get_or_fetch(
            "election", lambda: self._request_hypixel("/v2/resources/skyblock/election")
        )

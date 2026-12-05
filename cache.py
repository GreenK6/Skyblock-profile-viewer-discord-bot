"""A shared, on-demand cache. No background refreshes or historical tracking."""

import asyncio
import time
from dataclasses import dataclass
from typing import Awaitable, Callable, Generic, TypeVar

T = TypeVar("T")


@dataclass(frozen=True)
class CachedValue(Generic[T]):
    value: T
    fetched_at: float
    from_cache: bool

    @property
    def age_seconds(self) -> int:
        return max(0, int(time.monotonic() - self.fetched_at))


class SharedCache(Generic[T]):
    def __init__(self, ttl_seconds: int):
        self.ttl_seconds = ttl_seconds
        self.entries: dict[str, CachedValue[T]] = {}
        self.lock = asyncio.Lock()

    async def get_or_fetch(
        self, key: str, fetch: Callable[[], Awaitable[T]]
    ) -> CachedValue[T]:
        # Holding the lock across the fetch prevents duplicate requests, including
        # requests that arrive at the same instant from different Discord users.
        # This deliberately serializes cache misses for this small private bot.
        async with self.lock:
            now = time.monotonic()
            self.entries = {
                name: entry for name, entry in self.entries.items()
                if now - entry.fetched_at < self.ttl_seconds
            }
            entry = self.entries.get(key)
            if entry is not None:
                return CachedValue(entry.value, entry.fetched_at, True)

            value = await fetch()
            entry = CachedValue(value, time.monotonic(), False)
            self.entries[key] = entry
            return entry

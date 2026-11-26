"""Cache of department statistics for the API, with explicit invalidation.

The statistics of a department change only when one of its employees is hired,
fired, gets another salary or moves to/from the department. The API calls
``invalidate()`` for every affected department after such a change, so a cached
value is never stale; ``ttl`` additionally limits how long an entry may live.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass


@dataclass
class CacheStats:
    hits: int = 0
    misses: int = 0
    invalidations: int = 0


class StatisticsCache:
    def __init__(self, ttl: float = 300.0, clock: Callable[[], float] = time.monotonic) -> None:
        self.ttl = ttl
        self._clock = clock
        self._items: dict[int, tuple[float, dict[str, object]]] = {}
        self._lock = threading.Lock()  # endpoints run in a thread pool
        self.stats = CacheStats()

    def get(
        self, department_id: int, compute: Callable[[], dict[str, object]]
    ) -> dict[str, object]:
        now = self._clock()
        with self._lock:
            item = self._items.get(department_id)
            if item is not None and now - item[0] < self.ttl:
                self.stats.hits += 1
                return item[1]
            self.stats.misses += 1
        value = compute()  # outside the lock: the DB query may be slow
        with self._lock:
            self._items[department_id] = (now, value)
        return value

    def invalidate(self, *department_ids: int | None) -> None:
        with self._lock:
            for department_id in department_ids:
                if department_id is not None and department_id in self._items:
                    del self._items[department_id]
                    self.stats.invalidations += 1

    def clear(self) -> None:
        with self._lock:
            self._items.clear()

    def __len__(self) -> int:
        return len(self._items)

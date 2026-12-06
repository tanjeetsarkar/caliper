import asyncio
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from app.core.cancellation import CancellationObservation


class InMemoryLRUCache[T]:
    def __init__(self, max_entries: int = 1024) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be positive")
        self._max_entries = max_entries
        self._items: OrderedDict[str, tuple[float, T]] = OrderedDict()
        self._lock = asyncio.Lock()

    async def get(self, key: str) -> T | None:
        async with self._lock:
            item = self._items.get(key)
            if item is None:
                return None
            expires_at, value = item
            if expires_at <= time.monotonic():
                del self._items[key]
                return None
            self._items.move_to_end(key)
            return value

    async def set(self, key: str, value: T, ttl_seconds: int) -> None:
        if ttl_seconds < 1:
            raise ValueError("ttl_seconds must be positive")
        async with self._lock:
            self._items[key] = (time.monotonic() + ttl_seconds, value)
            self._items.move_to_end(key)
            while len(self._items) > self._max_entries:
                self._items.popitem(last=False)


@dataclass
class _Flight[T]:
    task: asyncio.Task[T]
    waiters: int
    cancellation: CancellationObservation | None


class SingleFlight[T]:
    def __init__(self) -> None:
        self._flights: dict[str, _Flight[T]] = {}
        self._lock = asyncio.Lock()

    async def run(
        self,
        key: str,
        operation: Callable[[], Awaitable[T]],
        *,
        cancellation: CancellationObservation | None = None,
    ) -> tuple[T, bool]:
        async with self._lock:
            flight = self._flights.get(key)
            owner = flight is None
            if flight is None:

                async def execute() -> T:
                    return await operation()

                flight = _Flight(
                    asyncio.create_task(execute()), waiters=0, cancellation=cancellation
                )
                self._flights[key] = flight
            flight.waiters += 1

        try:
            return await asyncio.shield(flight.task), not owner
        finally:
            cancel_task: asyncio.Task[T] | None = None
            async with self._lock:
                flight.waiters -= 1
                if flight.waiters == 0 and self._flights.get(key) is flight:
                    del self._flights[key]
                    if not flight.task.done():
                        cancel_task = flight.task
            if cancel_task is not None:
                cancel_task.cancel()
                await asyncio.gather(cancel_task, return_exceptions=True)
                if cancellation is not None and flight.cancellation is not None:
                    cancellation.warehouse_interrupted = flight.cancellation.warehouse_interrupted

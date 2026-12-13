"""In-process event broker for server-sent events (arch 9 `GET /runs/{id}/events`).

Decisions and corrections publish "changed" events for a run; every open browser tab for
that run gets them and reloads the summary and rows. Several events in quick succession
are merged into one (debounce, PRF-04). This works within one server process; with
several processes a shared channel (e.g. PostgreSQL LISTEN/NOTIFY) replaces it.
"""

import asyncio
import threading
from collections import defaultdict
from typing import Any

Subscriber = tuple[asyncio.Queue[dict[str, Any]], asyncio.AbstractEventLoop]


class EventBroker:
    def __init__(self) -> None:
        self._subscribers: dict[int, list[Subscriber]] = defaultdict(list)
        self._lock = threading.Lock()

    def subscribe(self, run_id: int) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=100)
        with self._lock:
            self._subscribers[run_id].append((queue, asyncio.get_running_loop()))
        return queue

    def unsubscribe(self, run_id: int, queue: asyncio.Queue[dict[str, Any]]) -> None:
        with self._lock:
            self._subscribers[run_id] = [s for s in self._subscribers[run_id] if s[0] is not queue]
            if not self._subscribers[run_id]:
                del self._subscribers[run_id]

    def publish(self, run_id: int, event: dict[str, Any]) -> None:
        """Safe to call from any thread (sync endpoints run in a thread pool)."""
        with self._lock:
            subscribers = list(self._subscribers.get(run_id, []))
        for queue, loop in subscribers:
            loop.call_soon_threadsafe(_put_latest, queue, event)

    def subscriber_count(self, run_id: int) -> int:
        with self._lock:
            return len(self._subscribers.get(run_id, []))


def _put_latest(queue: asyncio.Queue[dict[str, Any]], event: dict[str, Any]) -> None:
    if queue.full():  # a slow client only needs the latest state
        queue.get_nowait()
    queue.put_nowait(event)


broker = EventBroker()

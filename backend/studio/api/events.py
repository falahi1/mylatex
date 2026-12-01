import asyncio
import threading
from datetime import datetime, timezone

QUEUE_SIZE = 1000


class Subscription:
    """One consumer's bounded queue. `get()` returns None once the hub overflowed it."""

    def __init__(self, hub: "EventHub", loop: asyncio.AbstractEventLoop):
        self._hub = hub
        self._loop = loop
        self._queue: asyncio.Queue = asyncio.Queue(maxsize=QUEUE_SIZE)
        self._overflowed = False

    def _put(self, event: dict) -> None:  # runs on the subscriber's loop
        if self._overflowed:
            return
        try:
            self._queue.put_nowait(event)
        except asyncio.QueueFull:
            # Clients refetch state on reconnect, so drop the backlog and signal close.
            self._overflowed = True
            while not self._queue.empty():
                self._queue.get_nowait()
            self._queue.put_nowait(None)

    async def get(self) -> dict | None:
        return await self._queue.get()

    def close(self) -> None:
        self._hub._unsubscribe(self)


class EventHub:
    def __init__(self):
        self._lock = threading.Lock()
        self._subs: set[Subscription] = set()
        self._seq = 0

    def subscribe(self) -> Subscription:
        """Must be called from a running event loop."""
        sub = Subscription(self, asyncio.get_running_loop())
        with self._lock:
            self._subs.add(sub)
        return sub

    def _unsubscribe(self, sub: Subscription) -> None:
        with self._lock:
            self._subs.discard(sub)

    def publish(self, type: str, payload: dict) -> None:
        """Thread-safe. Delivers to every current subscriber in publish order."""
        with self._lock:
            self._seq += 1
            event = {
                "type": type,
                "ts": datetime.now(timezone.utc).isoformat(),
                "seq": self._seq,
                **payload,
            }
            subs = list(self._subs)
            # Scheduling inside the lock keeps cross-thread order equal to seq order.
            for sub in subs:
                try:
                    sub._loop.call_soon_threadsafe(sub._put, event)
                except RuntimeError:
                    pass  # subscriber's loop already closed

import asyncio
import threading
import time

import pytest
from starlette.websockets import WebSocketDisconnect

from studio.api.events import EventHub

GOOD = {"origin": "http://127.0.0.1:8765"}
URL = "ws://127.0.0.1:8765/ws"


def test_ws_receives_events_with_seq(client, app):
    with client.websocket_connect(URL, headers=GOOD) as ws:
        app.state.hub.publish("file.tree_changed", {"project_id": "p1"})
        app.state.hub.publish("file.tree_changed", {"project_id": "p2"})
        a, b = ws.receive_json(), ws.receive_json()
    assert a["type"] == "file.tree_changed" and a["project_id"] == "p1" and "ts" in a
    assert b["seq"] == a["seq"] + 1


@pytest.mark.parametrize("headers", [
    {"origin": "https://evil.com"}, {}, {"origin": "http://127.0.0.1:9999"},
    {"origin": "http://127.0.0.1:8765", "host": "evil.com"},
])
def test_ws_refuses_bad_origin_or_host_with_valid_cookie(client, headers):
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(URL, headers=headers):
            pass


def test_ws_refuses_without_session(anon):
    with pytest.raises(WebSocketDisconnect):
        with anon.websocket_connect(URL, headers=GOOD):
            pass


def test_publish_from_another_thread(client, app):
    with client.websocket_connect(URL, headers=GOOD) as ws:
        t = threading.Thread(target=app.state.hub.publish, args=("t.x", {}))
        t.start()
        t.join()
        assert ws.receive_json()["type"] == "t.x"


def test_publish_from_thread_wakes_idle_loop_promptly():
    async def main():
        hub = EventHub()
        sub = hub.subscribe()
        threading.Timer(0.05, hub.publish, args=("t.x", {})).start()
        start = time.monotonic()
        event = await asyncio.wait_for(sub.get(), timeout=3)
        return event, time.monotonic() - start

    event, elapsed = asyncio.run(main())
    assert event["type"] == "t.x" and elapsed < 1.0


def test_concurrent_publishers_get_consecutive_seq_in_delivery_order():
    async def main():
        hub = EventHub()
        sub = hub.subscribe()
        threads = [
            threading.Thread(target=lambda: [hub.publish("t.x", {}) for _ in range(50)])
            for _ in range(8)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        return [(await asyncio.wait_for(sub.get(), timeout=3))["seq"] for _ in range(400)]

    assert asyncio.run(main()) == list(range(1, 401))


def test_overflow_of_1001_events_signals_close():
    async def main():
        hub = EventHub()
        sub = hub.subscribe()
        for _ in range(1001):
            hub.publish("t.x", {})
        return await asyncio.wait_for(sub.get(), timeout=3)

    assert asyncio.run(main()) is None


def test_exactly_1000_events_do_not_signal_close():
    async def main():
        hub = EventHub()
        sub = hub.subscribe()
        for _ in range(1000):
            hub.publish("t.x", {})
        return [await asyncio.wait_for(sub.get(), timeout=3) for _ in range(1000)]

    got = asyncio.run(main())
    assert all(e is not None for e in got) and [e["seq"] for e in got] == list(range(1, 1001))


def test_publish_with_no_subscribers_is_harmless(app):
    app.state.hub.publish("t.x", {})


def test_overflow_closes_with_1013_not_the_auth_refusal_code(client, app, monkeypatch):
    class Overflowed:  # what Subscription.get() yields once its queue overflowed
        async def get(self): return None
        def close(self): pass

    monkeypatch.setattr(app.state.hub, "subscribe", lambda: Overflowed())
    with pytest.raises(WebSocketDisconnect) as ei:
        with client.websocket_connect(URL, headers=GOOD) as ws:
            ws.receive_json()
    assert ei.value.code == 1013
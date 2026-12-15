import asyncio
import httpx
from starlette.responses import JSONResponse
from app import auth
from app.safety import DemoGuard


def signed_test_users(monkeypatch):
    monkeypatch.setattr(auth, "current_user", lambda request: {"id": int(request.headers["x-test-user"]), "login": "tester"})


def test_slow_chats_do_not_block_analysis(monkeypatch):
    signed_test_users(monkeypatch)

    async def run():
        release = asyncio.Event()
        all_started = asyncio.Event()
        started = 0

        async def app(scope, receive, send):
            nonlocal started
            if scope["path"] == "/api/chat":
                started += 1
                if started == 3:
                    all_started.set()
                await release.wait()
            await JSONResponse({"ok": True})(scope, receive, send)

        guard = DemoGuard(app)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=guard), base_url="https://testserver") as client:
            requests = [asyncio.create_task(client.post("/api/chat", headers={"x-test-user": str(i)}, json={})) for i in range(3)]
            await asyncio.wait_for(all_started.wait(), 1)
            busy = await client.post("/api/chat", headers={"x-test-user": "4"}, json={})
            assert busy.status_code == 503 and busy.headers["retry-after"] == "3"
            assert busy.json()["code"] == "demo_busy"
            analysis = await client.post("/api/analyze", headers={"x-test-user": "4"}, json={})
            assert analysis.status_code == 200
            release.set()
            assert all(r.status_code == 200 for r in await asyncio.gather(*requests))
            assert not any(guard.active.values()) and not guard.client_active

    asyncio.run(run())


def test_duplicate_signed_request_does_not_consume_another_slot(monkeypatch):
    signed_test_users(monkeypatch)

    async def run():
        started, release = asyncio.Event(), asyncio.Event()

        async def app(scope, receive, send):
            started.set()
            await release.wait()
            await JSONResponse({"ok": True})(scope, receive, send)

        guard = DemoGuard(app)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=guard), base_url="https://testserver") as client:
            first = asyncio.create_task(client.post("/api/chat", headers={"x-test-user": "1"}, json={}))
            await asyncio.wait_for(started.wait(), 1)
            duplicate = await client.post("/api/chat", headers={"x-test-user": "1"}, json={})
            assert duplicate.status_code == 429
            assert duplicate.json()["code"] == "request_in_progress"
            assert len(guard.events) == 1
            release.set()
            assert (await first).status_code == 200

    asyncio.run(run())


def test_quota_retry_after_tracks_remaining_window(monkeypatch):
    signed_test_users(monkeypatch)

    async def app(scope, receive, send):
        await JSONResponse({"ok": True})(scope, receive, send)

    async def run():
        guard = DemoGuard(app)
        clock = [100.0]
        guard.clock = lambda: clock[0]
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=guard), base_url="https://testserver") as client:
            for _ in range(12):
                assert (await client.post("/api/analyze", headers={"x-test-user": "1"}, json={})).status_code == 200
            clock[0] = 125.5
            limited = await client.post("/api/analyze", headers={"x-test-user": "1"}, json={})
            assert limited.status_code == 429 and limited.headers["retry-after"] == "35"
            assert limited.json()["retry_after"] == 35
            # One person's quota must not exhaust another signed-in user's quota.
            assert (await client.post("/api/analyze", headers={"x-test-user": "2"}, json={})).status_code == 200
            clock[0] = 160.0
            assert (await client.post("/api/analyze", headers={"x-test-user": "1"}, json={})).status_code == 200

    asyncio.run(run())


def test_application_timeout_is_not_misreported_as_body_timeout(monkeypatch):
    monkeypatch.setattr(auth, "current_user", lambda request: None)

    async def app(scope, receive, send):
        raise TimeoutError("upstream timeout")

    async def run():
        guard = DemoGuard(app)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=guard), base_url="https://testserver") as client:
            try:
                await client.post("/api/chat", json={})
            except TimeoutError as error:
                assert str(error) == "upstream timeout"
            else:
                raise AssertionError("The application timeout was swallowed")
            assert not any(guard.active.values()) and not guard.client_active

    asyncio.run(run())

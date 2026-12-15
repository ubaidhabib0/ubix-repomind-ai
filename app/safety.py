"""Bounded, single-worker quotas with separate analysis and chat capacity."""
import asyncio
import math
import time
from collections import Counter, deque
from starlette.requests import Request
from starlette.responses import JSONResponse
from app import auth


class DemoGuard:
    WINDOW = 60
    GLOBAL_LIMIT = 30
    CLIENT_LIMIT = 12
    LANE_LIMIT = 3
    BODY_TIMEOUT = 10

    def __init__(self, app):
        self.app = app
        self.clock = time.monotonic
        self.events = deque()
        self.clients = {}
        self.active = Counter()
        self.client_active = Counter()

    @staticmethod
    def limited(detail, code, retry_after, status=429):
        delay = max(1, math.ceil(retry_after))
        return JSONResponse(
            {"detail": detail, "code": code, "retry_after": delay},
            status,
            headers={"Retry-After": str(delay), "X-Error-Code": code, "Cache-Control": "no-store"},
        )

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "POST" or scope["path"] not in ("/api/analyze", "/api/chat"):
            return await self.app(scope, receive, send)
        headers = dict(scope.get("headers", []))
        if headers.get(b"sec-fetch-site") == b"cross-site":
            return await JSONResponse({"detail": "Cross-site request rejected."}, 403)(scope, receive, send)

        user = auth.current_user(Request(scope))
        # Only a verified session is a user identity. Forwarded-IP headers are not trusted.
        identity = ("user", user["id"]) if user else ("peer", (scope.get("client") or ("unknown",))[0])
        lane = scope["path"]
        client_key = (identity, lane)
        now = self.clock()
        while self.events and now - self.events[0] >= self.WINDOW:
            self.events.popleft()
        for key, events in list(self.clients.items()):
            while events and now - events[0] >= self.WINDOW:
                events.popleft()
            if not events:
                del self.clients[key]
        events = self.clients.get(identity, deque())

        if user and self.client_active[client_key]:
            response = self.limited("Your previous request is still running. Please wait for it to finish.", "request_in_progress", 2)
        elif len(events) >= self.CLIENT_LIMIT:
            response = self.limited("Your request limit has been reached. Wait for the countdown before trying again.", "request_rate_limit", self.WINDOW - (now - events[0]))
        elif len(self.events) >= self.GLOBAL_LIMIT:
            response = self.limited("The shared demo request limit has been reached. Please retry after the countdown.", "demo_rate_limit", self.WINDOW - (now - self.events[0]))
        elif self.active[lane] >= self.LANE_LIMIT:
            response = self.limited("All chat slots are busy. Please retry shortly." if lane == "/api/chat" else "Repository analysis is busy. Please retry shortly.", "demo_busy", 3, 503)
        else:
            response = None
        if response is not None:
            return await response(scope, receive, send)

        self.events.append(now)
        events.append(now)
        self.clients[identity] = events
        self.active[lane] += 1
        self.client_active[client_key] += 1
        try:
            body = bytearray()
            try:
                # Total body deadline, not a new ten-second allowance for each byte.
                async with asyncio.timeout(self.BODY_TIMEOUT):
                    while True:
                        event = await receive()
                        if event["type"] == "http.disconnect":
                            return
                        body.extend(event.get("body", b""))
                        if len(body) > 8192:
                            return await JSONResponse({"detail": "Request body exceeds 8 KiB."}, 413)(scope, receive, send)
                        if not event.get("more_body", False):
                            break
            except TimeoutError:
                return await JSONResponse({"detail": "Request body timeout."}, 408)(scope, receive, send)

            delivered = False
            async def replay():
                nonlocal delivered
                if delivered:
                    return await receive()
                delivered = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}

            return await self.app(scope, replay, send)
        finally:
            self.active[lane] -= 1
            self.client_active[client_key] -= 1
            if not self.client_active[client_key]:
                del self.client_active[client_key]

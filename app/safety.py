"""Bounded single-worker request guard for the public demo."""
import asyncio
import os
import time
from collections import deque
from starlette.responses import JSONResponse

class DemoGuard:
    def __init__(self, app):
        self.app=app
        self.events=deque()
        self.active=0

    async def __call__(self, scope, receive, send):
        if scope["type"]!="http" or scope["method"]!="POST" or scope["path"] not in ("/api/analyze","/api/chat"):
            return await self.app(scope,receive,send)
        headers=dict(scope.get("headers",[]))
        if headers.get(b"sec-fetch-site")==b"cross-site":
            return await JSONResponse({"detail":"Cross-site request rejected."},403)(scope,receive,send)
        now=time.monotonic()
        while self.events and now-self.events[0]>=60: self.events.popleft()
        # Global per-process budget avoids trusting spoofable forwarded IP headers.
        if len(self.events)>=30 or self.active>=3:
            return await JSONResponse({"detail":"Demo capacity reached. Try again shortly."},429,headers={"Retry-After":"60"})(scope,receive,send)
        self.events.append(now)
        self.active+=1
        try:
            body=bytearray()
            while True:
                event=await asyncio.wait_for(receive(),timeout=10)
                if event["type"]=="http.disconnect": return
                body.extend(event.get("body",b""))
                if len(body)>8192:
                    return await JSONResponse({"detail":"Request body exceeds 8 KiB."},413)(scope,receive,send)
                if not event.get("more_body",False): break
            delivered=False
            async def replay():
                nonlocal delivered
                if delivered: return await receive()
                delivered=True
                return {"type":"http.request","body":bytes(body),"more_body":False}
            return await self.app(scope,replay,send)
        except asyncio.TimeoutError:
            return await JSONResponse({"detail":"Request body timeout."},408)(scope,receive,send)
        finally:
            self.active-=1

"""Optional GitHub OAuth identity; never store provider access tokens."""
import hashlib
import hmac
import os
import secrets
from urllib.parse import urlencode, urlsplit
import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse, JSONResponse
from itsdangerous import URLSafeTimedSerializer, BadSignature

router = APIRouter(prefix="/api/auth")
COOKIE = "repomind_session"
STATE = "repomind_oauth"

def config():
    cid, secret, signing, callback = (os.getenv(k, "") for k in ("GITHUB_CLIENT_ID", "GITHUB_CLIENT_SECRET", "SESSION_SECRET", "GITHUB_CALLBACK_URL"))
    if not (cid and secret and len(signing) >= 32 and callback): return None
    parsed = urlsplit(callback)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path != "/api/auth/callback": return None
    return cid, secret, signing, callback

def serializer(cfg, salt):
    return URLSafeTimedSerializer(cfg[2], salt=salt, signer_kwargs={"digest_method":hashlib.sha256})

def current_user(request):
    cfg = config()
    if not cfg: return None
    try:
        user = serializer(cfg, "session-v1").loads(request.cookies.get(COOKIE,""), max_age=28800)
        return user if isinstance(user,dict) and isinstance(user.get("id"),int) and isinstance(user.get("login"),str) else None
    except BadSignature: return None

@router.get("/me")
def me(request: Request):
    return JSONResponse({"enabled":bool(config()),"user":current_user(request)},headers={"Cache-Control":"no-store"})

@router.get("/login")
def login():
    cfg = config()
    if not cfg: raise HTTPException(503,"GitHub sign-in is not configured.")
    state = secrets.token_urlsafe(32)
    response = RedirectResponse("https://github.com/login/oauth/authorize?"+urlencode({"client_id":cfg[0],"redirect_uri":cfg[3],"state":state}),status_code=303)
    response.set_cookie(STATE,serializer(cfg,"state-v1").dumps(state),max_age=600,secure=True,httponly=True,samesite="lax",path="/api/auth")
    response.headers["Cache-Control"]="no-store"
    return response

@router.get("/callback")
async def callback(request: Request, code: str="", state: str=""):
    cfg = config()
    if not cfg: raise HTTPException(503,"GitHub sign-in is not configured.")
    try:
        expected=serializer(cfg,"state-v1").loads(request.cookies.get(STATE,""),max_age=600)
        if not code or not state or not hmac.compare_digest(expected,state): raise ValueError()
    except (BadSignature,ValueError,TypeError):
        raise HTTPException(400,"Invalid or expired OAuth state. Restart sign-in.")
    try:
        async with httpx.AsyncClient(timeout=15,follow_redirects=False) as client:
            response=await client.post("https://github.com/login/oauth/access_token",data={"client_id":cfg[0],"client_secret":cfg[1],"code":code,"redirect_uri":cfg[3]},headers={"Accept":"application/json"})
            response.raise_for_status()
            token=response.json()["access_token"]
            response=await client.get("https://api.github.com/user",headers={"Authorization":"Bearer "+token,"Accept":"application/vnd.github+json","User-Agent":"UBIX-RepoMind"})
            response.raise_for_status()
            data=response.json()
            user={"id":int(data["id"]),"login":str(data["login"])}
    except (httpx.HTTPError,KeyError,ValueError,TypeError):
        raise HTTPException(502,"GitHub sign-in failed. Please restart sign-in.")
    result=RedirectResponse("/",status_code=303)
    result.delete_cookie(STATE,path="/api/auth",secure=True,httponly=True,samesite="lax")
    result.set_cookie(COOKIE,serializer(cfg,"session-v1").dumps(user),max_age=28800,secure=True,httponly=True,samesite="lax",path="/")
    result.headers["Cache-Control"]="no-store"
    return result

@router.post("/logout")
def logout(request: Request):
    if request.headers.get("sec-fetch-site") == "cross-site": raise HTTPException(403,"Cross-site request rejected.")
    response=JSONResponse({"ok":True},headers={"Cache-Control":"no-store"})
    response.delete_cookie(COOKIE,path="/",secure=True,httponly=True,samesite="lax")
    return response

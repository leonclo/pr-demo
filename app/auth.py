"""Google Sign-In (OIDC authorization-code flow) with an email allowlist and a signed session cookie.

- GET /auth/login -> Google's consent screen (openid email profile); GET /auth/callback verifies state, exchanges
  the code, verifies the ID token (signature, audience, issuer, expiry via google-auth) and requires a verified
  email in ALLOWED_EMAILS.
- Everything under /api (except /api/health) depends on `current_user`; unauthenticated calls get 401 and the
  frontend sends the browser to /auth/login.
- Sign-in is off when GOOGLE_OAUTH_CLIENT_ID is unset (local dev); APP_ENV=production refuses to start that way.
- In the public demo (DEMO_MODE) there is no sign-in: `current_user` is an anonymous visitor (app/demo/visitors.py).
"""

import logging
import secrets
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from app.config import get_settings

log = logging.getLogger(__name__)
router = APIRouter()

AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SCOPES = "openid email profile"
DEV_USER = {"email": "dev@localhost", "name": "local dev (sign-in off)"}


def _redirect_uri(request: Request) -> str:
    base = get_settings().public_base_url
    return f"{base.rstrip('/')}/auth/callback" if base else str(request.url_for("auth_callback"))


def verify_id_token(token: str, client_id: str) -> dict:
    """Signature, audience, issuer and expiry checks (Google's published keys)."""
    from google.auth.transport.requests import Request as GoogleRequest
    from google.oauth2 import id_token

    return id_token.verify_oauth2_token(token, GoogleRequest(), client_id)


def exchange_code(code: str, redirect_uri: str) -> dict:
    s = get_settings()
    r = httpx.post(TOKEN_URL, data={"code": code, "client_id": s.google_oauth_client_id,
                                     "client_secret": s.google_oauth_client_secret,
                                     "redirect_uri": redirect_uri, "grant_type": "authorization_code"}, timeout=20)
    r.raise_for_status()
    return r.json()


@router.get("/auth/login")
def login(request: Request, next: str = "/") -> RedirectResponse:
    s = get_settings()
    if not s.auth_enabled:
        return RedirectResponse("/")
    state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    request.session["oauth"] = {"state": state, "nonce": nonce, "next": next if next.startswith("/") else "/"}
    params = {"client_id": s.google_oauth_client_id, "response_type": "code", "scope": SCOPES,
              "redirect_uri": _redirect_uri(request), "state": state, "nonce": nonce, "prompt": "select_account"}
    return RedirectResponse(f"{AUTHORIZE_URL}?{urlencode(params)}")


@router.get("/auth/callback", name="auth_callback")
def callback(request: Request, code: str = "", state: str = "", error: str = "") -> RedirectResponse:
    s = get_settings()
    pending = request.session.pop("oauth", None)
    if error or not pending or not secrets.compare_digest(state, pending["state"]):
        raise HTTPException(400, f"sign-in failed: {error or 'state mismatch'}")
    tokens = exchange_code(code, _redirect_uri(request))
    claims = verify_id_token(tokens["id_token"], s.google_oauth_client_id)
    email = (claims.get("email") or "").lower()
    if claims.get("nonce") != pending["nonce"] or not claims.get("email_verified"):
        raise HTTPException(400, "sign-in failed: unverified token")
    if email not in s.allowed_email_set:
        log.warning("sign-in refused for %s (not in ALLOWED_EMAILS)", email)
        raise HTTPException(403, f"{email} is not allowed to use this app")
    request.session["user"] = {"email": email, "name": claims.get("name") or email}
    return RedirectResponse(pending["next"])


@router.post("/auth/logout")
def logout(request: Request) -> dict:
    request.session.clear()
    return {"ok": True}


def current_user(request: Request) -> dict:
    """FastAPI dependency for every /api route."""
    if get_settings().demo_mode:
        from app.demo.visitors import visitor

        return visitor(request)
    if not get_settings().auth_enabled:
        return DEV_USER
    user = request.session.get("user")
    if not user or user.get("email") not in get_settings().allowed_email_set:  # allowlist changes apply at once
        raise HTTPException(401, "sign in required")
    return user

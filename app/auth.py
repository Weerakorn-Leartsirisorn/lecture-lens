"""Sign in with Google (OAuth 2.0 authorization code flow), using only the standard library.

/api/auth/google/login redirects to Google with a random `state` that is also kept in a short-lived
cookie. Google redirects back to /api/auth/google/callback with a `code`; we check the state, swap
the code for an access token, and read the user's profile. The routes live in main.py."""

import json
import urllib.parse
import urllib.request
from dataclasses import dataclass

from . import config

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"


class GoogleError(Exception):
    pass


@dataclass(frozen=True)
class GoogleProfile:
    sub: str  # Google's stable account id
    email: str
    name: str
    picture: str


def authorize_url(redirect_uri: str, state: str) -> str:
    return AUTH_URL + "?" + urllib.parse.urlencode({
        "client_id": config.GOOGLE_CLIENT_ID,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "prompt": "select_account",
    })


def _json(req: urllib.request.Request) -> dict:
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.load(resp)
    except (OSError, ValueError) as e:  # URLError/HTTPError are OSErrors; bad JSON is a ValueError
        raise GoogleError(f"{req.full_url}: {e}") from e


def fetch_profile(code: str, redirect_uri: str) -> GoogleProfile:
    """Blocking: call it with asyncio.to_thread."""
    token = _json(urllib.request.Request(TOKEN_URL, data=urllib.parse.urlencode({
        "code": code,
        "client_id": config.GOOGLE_CLIENT_ID,
        "client_secret": config.GOOGLE_CLIENT_SECRET,
        "redirect_uri": redirect_uri,
        "grant_type": "authorization_code",
    }).encode()))
    if "access_token" not in token:
        raise GoogleError(f"no access token in reply: {sorted(token)}")
    info = _json(urllib.request.Request(USERINFO_URL, headers={"Authorization": f"Bearer {token['access_token']}"}))
    if not info.get("sub") or not info.get("email") or info.get("email_verified") is not True:
        raise GoogleError("Google account has no verified email")
    return GoogleProfile(sub=info["sub"], email=info["email"], name=info.get("name") or info["email"],
                         picture=info.get("picture") or "")

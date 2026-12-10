"""Clerk session-token verification for the FastAPI backend.

The frontend sends the Clerk session token as `Authorization: Bearer <jwt>`.
We verify the RS256 signature against Clerk's JWKS endpoint, then derive the
user id from the verified token. A user id supplied by the client is never
trusted.
"""

import base64
import os
import threading
from dataclasses import dataclass
from typing import Optional

import jwt
from fastapi import Header, HTTPException
from jwt import PyJWKClient


class AuthError(Exception):
    """Raised when a session token is missing, expired or invalid."""


def _frontend_api_from_publishable_key(key: str) -> Optional[str]:
    """Extract the Clerk frontend API host from a publishable key.

    A publishable key looks like `pk_test_<base64("host$")>`. The host is
    public information, so decoding it here is safe.
    """
    if not key or key.count("_") < 2:
        return None
    try:
        payload = key.split("_", 2)[2]
        payload += "=" * (-len(payload) % 4)
        host = base64.b64decode(payload).decode("utf-8").rstrip("$").strip()
        return host or None
    except Exception:
        return None


def _clean_env(value: Optional[str]) -> str:
    """Strip whitespace and one layer of surrounding quotes.

    Render (and other hosts) store env vars verbatim, so a value pasted from a
    quoted ``.env`` line keeps its quotes. python-dotenv strips them locally,
    which hides the difference. Normalize here so both paths agree.
    """
    value = (value or "").strip()
    if len(value) >= 2 and value[0] in "\"'" and value[-1] == value[0]:
        value = value[1:-1].strip()
    return value


PUBLISHABLE_KEY = _clean_env(os.getenv("CLERK_PUBLISHABLE_KEY", ""))
FRONTEND_API = (
    _clean_env(os.getenv("CLERK_FRONTEND_API", ""))
    or _frontend_api_from_publishable_key(PUBLISHABLE_KEY)
)
JWKS_URL = (
    _clean_env(os.getenv("CLERK_JWKS_URL", ""))
    or (f"https://{FRONTEND_API}/.well-known/jwks.json" if FRONTEND_API else "")
)
# Optional hardening: comma-separated list of origins allowed in the `azp` claim.
AUTHORIZED_PARTIES = [
    origin.strip().rstrip("/")
    for origin in _clean_env(os.getenv("CLERK_AUTHORIZED_PARTIES", "")).split(",")
    if origin.strip()
]

_jwk_client: Optional[PyJWKClient] = None
_jwk_lock = threading.Lock()


def _get_jwk_client() -> PyJWKClient:
    global _jwk_client
    with _jwk_lock:
        if _jwk_client is None:
            if not JWKS_URL:
                raise AuthError(
                    "Clerk is not configured: CLERK_PUBLISHABLE_KEY (or "
                    "CLERK_FRONTEND_API) is missing on the server."
                )
            _jwk_client = PyJWKClient(JWKS_URL, cache_keys=True, lifespan=300)
        return _jwk_client


@dataclass
class CurrentUser:
    """The authenticated caller, derived only from a verified token."""

    user_id: str
    session_id: Optional[str] = None
    claims: Optional[dict] = None


def verify_token(token: str) -> dict:
    """Verify a Clerk session token and return its claims."""
    try:
        signing_key = _get_jwk_client().get_signing_key_from_jwt(token)
    except AuthError:
        raise
    except Exception as exc:  # network problem, unknown key id, malformed token
        raise AuthError(f"Could not verify the session token: {exc}") from exc

    try:
        claims = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            options={"verify_aud": False, "require": ["exp", "sub"]},
            leeway=10,
        )
    except jwt.ExpiredSignatureError as exc:
        raise AuthError("The session token has expired.") from exc
    except jwt.InvalidTokenError as exc:
        raise AuthError("The session token is invalid.") from exc

    user_id = str(claims.get("sub") or "")
    if not user_id:
        raise AuthError("The session token has no subject.")

    if AUTHORIZED_PARTIES:
        azp = str(claims.get("azp") or "").rstrip("/")
        if azp not in AUTHORIZED_PARTIES:
            raise AuthError("The session token was issued for another origin.")

    return claims


async def get_current_user(
    authorization: Optional[str] = Header(default=None),
) -> CurrentUser:
    """FastAPI dependency: require a valid Clerk session token."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=401,
            detail="Sign in required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = authorization.split(" ", 1)[1].strip()
    try:
        claims = verify_token(token)
    except AuthError as exc:
        print(f"[auth] token rejected: {exc}")
        raise HTTPException(
            status_code=401,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    return CurrentUser(
        user_id=claims["sub"],
        session_id=claims.get("sid"),
        claims=claims,
    )

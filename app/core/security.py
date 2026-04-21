from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from passlib.context import CryptContext

from app.core.config import settings

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
bearer_scheme = HTTPBearer(auto_error=False)


# ── Password ──────────────────────────────────────────────────────────────────

def hash_password(plain: str) -> str:
    return pwd_context.hash(plain)

def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)


# ── Token creation ────────────────────────────────────────────────────────────

def create_access_token(subject: str, extra: dict | None = None) -> str:
    expire = datetime.now(timezone.utc) + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {"sub": subject, "exp": expire, "type": "access"}
    if extra:
        payload.update(extra)
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def create_refresh_token(subject: str) -> str:
    expire = datetime.now(timezone.utc) + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
    return jwt.encode(
        {"sub": subject, "exp": expire, "type": "refresh"},
        settings.SECRET_KEY, algorithm=settings.JWT_ALGORITHM,
    )


def create_lead_access_token(lead_id: str, tier: str, sector: str) -> str:
    """
    Short-lived token issued after chatbot completion.
    Encodes which data tier the lead has earned (trial / preview / blocked).
    Frontend stores this and sends it on subsequent search requests.
    """
    expire = datetime.now(timezone.utc) + timedelta(
        minutes=settings.LEAD_ACCESS_TOKEN_EXPIRE_MINUTES
    )
    return jwt.encode(
        {
            "sub": lead_id,
            "exp": expire,
            "type": "lead_access",   # distinguishes from subscriber JWT
            "tier": tier,
            "sector": sector,
        },
        settings.SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )


def decode_token(token: str) -> dict:
    try:
        return jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
    except JWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


# ── FastAPI dependencies ──────────────────────────────────────────────────────

async def get_current_user_id(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
) -> str:
    """Requires a valid subscriber JWT. Used on subscriber-only endpoints."""
    if not credentials:
        raise HTTPException(status_code=401, detail="Not authenticated")
    payload = decode_token(credentials.credentials)
    if payload.get("type") != "access":
        raise HTTPException(status_code=401, detail="Invalid token type")
    return payload["sub"]


def resolve_access_tier(authorization: Optional[str]) -> tuple[str, Optional[str]]:
    """
    Core gating function. Call this in every search/deal endpoint.

    Returns (tier, user_id):
      - tier    : "full" | "trial" | "preview" | "blocked"
      - user_id : str if subscriber JWT, None if lead token or anonymous

    Token type    → tier
    ─────────────────────────────────────────────────────
    No token      → "blocked"   (anonymous visitor)
    Lead token    → tier from token payload (trial/preview/blocked)
    Subscriber JWT → "full"     (paid subscriber)
    """
    if not authorization or not authorization.startswith("Bearer "):
        return "blocked", None

    token = authorization[7:]
    try:
        payload = decode_token(token)
    except HTTPException:
        return "blocked", None

    token_type = payload.get("type")

    if token_type == "lead_access":
        return payload.get("tier", "blocked"), None

    if token_type == "access":
        return "full", payload.get("sub")

    return "blocked", None

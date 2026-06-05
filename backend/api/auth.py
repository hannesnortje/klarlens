"""
Authentication primitives: password hashing, JWT issuance/verification, and the
FastAPI dependency that protects routes.

Use `Depends(get_current_user)` on a route (or `dependencies=[Depends(get_current_user)]`
on a router) to require a valid Bearer token. For WebSockets, use `authenticate_ws_token`
which validates a token passed as a query parameter during the handshake.
"""
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from lake.database import get_db
from lake.models import User

logger = logging.getLogger(__name__)

# tokenUrl is informational (used by the OpenAPI docs "Authorize" button).
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")


# --- Password hashing (bcrypt) ---

def hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode(), bcrypt.gensalt()).decode()


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode(), hashed.encode())
    except (ValueError, TypeError):
        return False


# --- JWT ---

def create_access_token(subject: str, extra: Optional[dict] = None) -> str:
    expire = datetime.now(timezone.utc) + timedelta(minutes=settings.access_token_expire_minutes)
    payload = {"sub": subject, "exp": expire, "iat": datetime.now(timezone.utc)}
    if extra:
        payload.update(extra)
    return jwt.encode(payload, settings.effective_jwt_secret(), algorithm=settings.jwt_algorithm)


def decode_token(token: str) -> dict:
    return jwt.decode(token, settings.effective_jwt_secret(), algorithms=[settings.jwt_algorithm])


CREDENTIALS_EXCEPTION = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Could not validate credentials",
    headers={"WWW-Authenticate": "Bearer"},
)


async def _user_from_token(token: str, db: AsyncSession) -> User:
    try:
        payload = decode_token(token)
        user_id = payload.get("sub")
        if not user_id:
            raise CREDENTIALS_EXCEPTION
    except jwt.PyJWTError:
        raise CREDENTIALS_EXCEPTION

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if user is None or not user.is_active:
        raise CREDENTIALS_EXCEPTION
    return user


async def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    """REST dependency: require a valid Bearer token and return the User."""
    return await _user_from_token(token, db)


async def authenticate_ws_token(token: Optional[str], db: AsyncSession) -> Optional[User]:
    """WebSocket handshake auth. Returns the User or None (caller closes the socket)."""
    if not token:
        return None
    try:
        return await _user_from_token(token, db)
    except HTTPException:
        return None

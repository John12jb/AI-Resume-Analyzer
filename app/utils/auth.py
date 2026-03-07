"""
utils/auth.py - JWT creation/verification, password hashing

FIX #4: datetime.utcnow() replaced with datetime.now(timezone.utc).
  utcnow() is deprecated in Python 3.12 and removed in 3.14.
  now(timezone.utc) produces a timezone-aware datetime which is what
  the jose JWT library expects for the 'exp' claim.

FIX #5 (partial): get_current_user() dependency unchanged — the PUT /auth/me
  fix is in routers/auth.py.
"""
from datetime import datetime, timedelta, timezone
from typing import Optional
from passlib.context import CryptContext
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas import TokenData

# CryptContext: safe at module level — pure Python, no network or env var reads
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")


def _settings():
    from app.config import get_settings
    return get_settings()


# ── Password ──────────────────────────────────────────────────────────────────

def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)


# ── JWT ───────────────────────────────────────────────────────────────────────

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    s = _settings()
    to_encode = data.copy()
    # FIX #4: use timezone-aware datetime — utcnow() deprecated in Python 3.12
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=s.access_token_expire_minutes)
    )
    to_encode.update({"exp": expire})
    from jose import jwt
    return jwt.encode(to_encode, s.secret_key, algorithm=s.algorithm)


def decode_access_token(token: str) -> Optional[TokenData]:
    s = _settings()
    try:
        from jose import JWTError, jwt
        payload = jwt.decode(token, s.secret_key, algorithms=[s.algorithm])
        user_id = payload.get("sub")
        if user_id is None:
            return None
        return TokenData(user_id=user_id)
    except Exception:
        return None


# ── FastAPI dependency ────────────────────────────────────────────────────────

def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
):
    from app.models.user import User
    exc = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    token_data = decode_access_token(token)
    if token_data is None:
        raise exc
    user = db.query(User).filter(User.id == token_data.user_id).first()
    if user is None or not user.is_active:
        raise exc
    return user

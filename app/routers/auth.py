"""
routers/auth.py — Register, login, profile endpoints.

FIX #5: PUT /auth/me now accepts a JSON body (ProfileUpdate schema) instead
  of a query string parameter.

  BEFORE (broken):
    PUT /auth/me?full_name=John   ← full_name: str treated as query param
    This is not idiomatic REST. Clients can't send a JSON body for a PUT.

  AFTER (correct):
    PUT /auth/me
    Body: {"full_name": "John"}

Uses the shared rate_limiter singleton — NOT a local Limiter() instance.
Creating two Limiter() objects crashes slowapi (see utils/rate_limiter.py).
"""
from fastapi import APIRouter, Body, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel
from sqlalchemy.orm import Session
from typing import Optional

from app.database import get_db
from app.models.user import User
from app.schemas import UserCreate, UserOut, Token
from app.utils.auth import hash_password, verify_password, create_access_token, get_current_user
from app.utils.rate_limiter import rate_limit

router = APIRouter(prefix="/auth", tags=["Authentication"])


# FIX #5: proper request body schema for PUT /auth/me
class ProfileUpdate(BaseModel):
    full_name: Optional[str] = None


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
@rate_limit("10/minute")
def register(request: Request, user_data: UserCreate, db: Session = Depends(get_db)):
    """
    Create a new account. Email must be unique. Password hashed with bcrypt.
    Rate limited: max 10 registrations per IP per minute.
    """
    existing = db.query(User).filter(User.email == user_data.email).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="An account with this email already exists",
        )
    user = User(
        email=user_data.email,
        password_hash=hash_password(user_data.password),
        full_name=user_data.full_name,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.post("/login", response_model=Token)
@rate_limit("20/minute")
def login(
    request: Request,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
):
    """
    Login with email + password → returns JWT Bearer token.
    The OAuth2 'username' field accepts the user's email address.
    Rate limited: max 20 attempts per IP per minute (brute-force protection).
    """
    user = db.query(User).filter(User.email == form_data.username).first()
    if not user or not verify_password(form_data.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account deactivated. Contact support.",
        )
    token = create_access_token(data={"sub": str(user.id)})
    return {"access_token": token, "token_type": "bearer"}


@router.get("/me", response_model=UserOut)
def get_me(current_user: User = Depends(get_current_user)):
    """Return the current user's profile."""
    return current_user


@router.put("/me", response_model=UserOut)
def update_me(
    update: ProfileUpdate,                           # FIX #5: JSON body, not query param
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Update the current user's profile.

    FIX #5: Accepts JSON body  {"full_name": "New Name"}
    Previously declared as  full_name: str  which FastAPI treated as a
    query string parameter: PUT /auth/me?full_name=New+Name — not REST.

    Example:
        PUT /auth/me
        Authorization: Bearer <token>
        Content-Type: application/json
        {"full_name": "Alice Smith"}
    """
    if update.full_name is not None:
        current_user.full_name = update.full_name
    db.commit()
    db.refresh(current_user)
    return current_user

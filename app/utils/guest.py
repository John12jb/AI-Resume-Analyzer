"""
app/utils/guest.py — Guest (no-auth) user dependency.

Auth has been removed from the public UI. All API calls are now unauthenticated.
Rather than ripping out the user_id FK columns from every table (a destructive
migration with no upside), we keep the schema intact and route everything through
a single fixed "guest" system user.

HOW IT WORKS
────────────
  • GUEST_USER_ID is a hard-coded UUID. It is deterministic and never changes.
  • On the first request that needs a user, _ensure_guest_user() creates the row
    if it doesn't already exist, then caches it in _guest_user_cache.
  • get_guest_user() is a drop-in replacement for get_current_user() in every
    router — same return type (User ORM object), same Depends() pattern.
  • All resumes, JDs, analyses, feedback, and analytics are owned by this one
    user, so every user of the app sees and shares the same data.

SECURITY IMPLICATIONS  (read before deploying)
──────────────────────────────────────────────
  1. NO ISOLATION — every visitor shares the same data. Anyone can see, use, or
     delete any resume or analysis. If you need per-visitor isolation without
     login, add a session-cookie approach (e.g. itsdangerous) and create one
     guest user per session instead of one global guest.

  2. NO RATE LIMIT PER USER — the rate limiter (slowapi) still works per-IP,
     which is the right granularity without user accounts.

  3. SERVER-SIDE ENDPOINTS — /auth/register and /auth/login still exist in the
     codebase but are NOT wired into the router (removed from app/main.py).
     They do no harm sitting there; delete app/routers/auth.py if you want a
     clean slate.

  4. SECRET_KEY — still used to sign the /setup admin endpoint. Keep it set.
"""

import uuid
import structlog
from sqlalchemy.orm import Session
from fastapi import Depends

from app.database import get_db

logger = structlog.get_logger()

# Fixed UUID — stable across restarts, deployments, and DB wipes+recreates.
# Change it only if you want to intentionally orphan all existing data.
GUEST_USER_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")

# Module-level cache so we only hit the DB once per process lifetime.
_guest_user_cache = None


def _ensure_guest_user(db: Session):
    """Create the guest user row if it doesn't exist. Idempotent."""
    from app.models.user import User

    user = db.query(User).filter(User.id == GUEST_USER_ID).first()
    if user is None:
        user = User(
            id=GUEST_USER_ID,
            email="guest@local",
            password_hash="*",          # unusable hash — login is disabled
            full_name="Guest",
            is_active=True,
        )
        db.add(user)
        try:
            db.commit()
            db.refresh(user)
            logger.info("Guest user created", id=str(GUEST_USER_ID))
        except Exception:
            db.rollback()
            # Race condition on first cold start — re-query
            user = db.query(User).filter(User.id == GUEST_USER_ID).first()
    return user


def get_guest_user(db: Session = Depends(get_db)):
    """
    FastAPI dependency — returns the shared guest User object.

    Drop-in replacement for get_current_user(). Every route that previously
    required a valid JWT now calls this instead and gets the same User type back.
    """
    global _guest_user_cache
    if _guest_user_cache is not None:
        # Re-attach the cached instance to the current session so SQLAlchemy
        # relationship access works correctly within this request.
        try:
            from app.models.user import User
            return db.merge(_guest_user_cache)
        except Exception:
            _guest_user_cache = None   # stale — fall through to re-fetch

    _guest_user_cache = _ensure_guest_user(db)
    return _guest_user_cache

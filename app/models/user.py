"""
models/user.py - User SQLAlchemy model

FIX #4: datetime.utcnow() replaced with datetime.now(timezone.utc).
  Python 3.12 (pinned in .python-version) emits DeprecationWarning for utcnow().
  Python 3.14 removes it entirely. timezone.utc is the correct modern approach
  because it produces timezone-aware datetimes instead of naive UTC datetimes.
"""
import uuid
from datetime import datetime, timezone
from sqlalchemy import Column, String, DateTime
from sqlalchemy import Boolean
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from app.database import Base


def _now():
    """Return current UTC time as a timezone-aware datetime. Replaces datetime.utcnow()."""
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id            = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email         = Column(String(255), unique=True, nullable=False, index=True)
    password_hash = Column(String, nullable=False)
    full_name     = Column(String(255), nullable=True)
    is_active     = Column(Boolean, default=True)
    created_at    = Column(DateTime(timezone=True), default=_now)
    updated_at    = Column(DateTime(timezone=True), default=_now, onupdate=_now)

    resumes           = relationship("Resume",          back_populates="user", cascade="all, delete-orphan")
    job_descriptions  = relationship("JobDescription",  back_populates="user", cascade="all, delete-orphan")

    def __repr__(self):
        return f"<User {self.email}>"

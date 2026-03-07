"""
models/resume.py - Resume, JD, embeddings, analysis, feedback, analytics models

FIX #4: datetime.utcnow() replaced with datetime.now(timezone.utc) throughout.
  Python 3.12 deprecates utcnow(); Python 3.14 removes it.
  timezone.utc produces timezone-aware datetimes — safer for Postgres
  columns declared with timezone=True.

pgvector guard: Vector type import wrapped so app doesn't crash if extension
  not yet enabled on the DB. Fallback to LargeBinary won't do vector search
  but prevents FUNCTION_INVOCATION_FAILED on cold start.
"""
import uuid
from datetime import datetime, timezone
from sqlalchemy import Column, String, Text, DateTime, ForeignKey, Float, ARRAY, Integer
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from app.database import Base


def _now():
    """Return current UTC time as a timezone-aware datetime."""
    return datetime.now(timezone.utc)


try:
    from pgvector.sqlalchemy import Vector
    _VECTOR = Vector(1536)
except ImportError:
    from sqlalchemy import LargeBinary
    _VECTOR = LargeBinary   # fallback — no vector search, but no crash


class Resume(Base):
    __tablename__ = "resumes"

    id             = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id        = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    filename       = Column(String(255), nullable=True)
    file_url       = Column(Text, nullable=True)
    extracted_text = Column(Text, nullable=True)
    created_at     = Column(DateTime(timezone=True), default=_now)

    user             = relationship("User", back_populates="resumes")
    embedding        = relationship("ResumeEmbedding", back_populates="resume", uselist=False, cascade="all, delete-orphan")
    analysis_results = relationship("AnalysisResult",  back_populates="resume",  cascade="all, delete-orphan")


class JobDescription(Base):
    __tablename__ = "job_descriptions"

    id         = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id    = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    title      = Column(String(255), nullable=True)
    company    = Column(String(255), nullable=True)
    text       = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), default=_now)

    user             = relationship("User", back_populates="job_descriptions")
    embedding        = relationship("JDEmbedding",     back_populates="job_description", uselist=False, cascade="all, delete-orphan")
    analysis_results = relationship("AnalysisResult",  back_populates="job_description", cascade="all, delete-orphan")


class ResumeEmbedding(Base):
    __tablename__ = "resume_embeddings"

    id         = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    resume_id  = Column(UUID(as_uuid=True), ForeignKey("resumes.id", ondelete="CASCADE"), unique=True)
    embedding  = Column(_VECTOR, nullable=False)
    created_at = Column(DateTime(timezone=True), default=_now)

    resume = relationship("Resume", back_populates="embedding")


class JDEmbedding(Base):
    __tablename__ = "jd_embeddings"

    id         = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    jd_id      = Column(UUID(as_uuid=True), ForeignKey("job_descriptions.id", ondelete="CASCADE"), unique=True)
    embedding  = Column(_VECTOR, nullable=False)
    created_at = Column(DateTime(timezone=True), default=_now)

    job_description = relationship("JobDescription", back_populates="embedding")


class AnalysisResult(Base):
    __tablename__ = "analysis_results"

    id                 = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    resume_id          = Column(UUID(as_uuid=True), ForeignKey("resumes.id",          ondelete="CASCADE"), nullable=False)
    jd_id              = Column(UUID(as_uuid=True), ForeignKey("job_descriptions.id", ondelete="CASCADE"), nullable=False)
    similarity_score   = Column(Float,          nullable=False)
    missing_skills     = Column(ARRAY(String),  nullable=True)
    suggestions        = Column(Text,           nullable=True)
    processing_time_ms = Column(Float,          nullable=True)
    created_at         = Column(DateTime(timezone=True), default=_now)

    resume          = relationship("Resume",         back_populates="analysis_results")
    job_description = relationship("JobDescription", back_populates="analysis_results")
    feedback        = relationship("Feedback",       back_populates="analysis", uselist=False, cascade="all, delete-orphan")


class Feedback(Base):
    __tablename__ = "feedback"

    id          = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    analysis_id = Column(UUID(as_uuid=True), ForeignKey("analysis_results.id", ondelete="CASCADE"), unique=True)
    rating      = Column(Float, nullable=False)
    comments    = Column(Text,  nullable=True)
    created_at  = Column(DateTime(timezone=True), default=_now)

    analysis = relationship("AnalysisResult", back_populates="feedback")


class Analytics(Base):
    __tablename__ = "analytics"

    id                 = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id            = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    similarity_score   = Column(Float, nullable=True)
    processing_time_ms = Column(Float, nullable=True)
    created_at         = Column(DateTime(timezone=True), default=_now)

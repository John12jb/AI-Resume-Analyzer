"""
schemas/ - Pydantic schemas for request/response validation
"""
from pydantic import BaseModel, EmailStr, Field
from typing import Optional, List
from uuid import UUID
from datetime import datetime


# ─── Auth ────────────────────────────────────────────────────────────────────

class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8)
    full_name: Optional[str] = None


class UserLogin(BaseModel):
    email: EmailStr
    password: str


class UserOut(BaseModel):
    id: UUID
    email: str
    full_name: Optional[str]
    created_at: datetime

    model_config = {"from_attributes": True}


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class TokenData(BaseModel):
    user_id: Optional[str] = None


# ─── Resume ──────────────────────────────────────────────────────────────────

class ResumeOut(BaseModel):
    id: UUID
    filename: Optional[str]
    file_url: Optional[str]
    created_at: datetime

    model_config = {"from_attributes": True}


# ─── Job Description ─────────────────────────────────────────────────────────

class JobDescriptionCreate(BaseModel):
    title: Optional[str] = None
    company: Optional[str] = None
    text: str = Field(min_length=50)


class JobDescriptionOut(BaseModel):
    id: UUID
    title: Optional[str]
    company: Optional[str]
    created_at: datetime

    model_config = {"from_attributes": True}


# ─── Analysis ────────────────────────────────────────────────────────────────

class AnalysisRequest(BaseModel):
    resume_id: UUID
    jd_id: UUID


class SuggestionDetail(BaseModel):
    skills_to_add: List[str]
    experience_improvements: List[str]
    action_verbs: List[str]
    quantification_tips: List[str]
    overall_summary: str


class AnalysisResultOut(BaseModel):
    id: UUID
    resume_id: UUID
    jd_id: UUID
    similarity_score: float
    similarity_percentage: float
    missing_skills: Optional[List[str]]
    suggestions: Optional[SuggestionDetail]
    processing_time_ms: Optional[float]
    created_at: datetime

    model_config = {"from_attributes": True}


class RankedResume(BaseModel):
    resume_id: UUID
    filename: Optional[str]
    similarity_score: float
    similarity_percentage: float


class RankingResponse(BaseModel):
    jd_id: UUID
    ranked_resumes: List[RankedResume]
    total_compared: int


# ─── Feedback ────────────────────────────────────────────────────────────────

class FeedbackCreate(BaseModel):
    analysis_id: UUID
    rating: float = Field(ge=1, le=5)
    comments: Optional[str] = None


class FeedbackOut(BaseModel):
    id: UUID
    rating: float
    comments: Optional[str]
    created_at: datetime

    model_config = {"from_attributes": True}


# ─── Analytics ───────────────────────────────────────────────────────────────

class AnalyticsSummary(BaseModel):
    total_analyses: int
    average_similarity: float
    top_missing_skills: List[dict]
    analyses_over_time: List[dict]

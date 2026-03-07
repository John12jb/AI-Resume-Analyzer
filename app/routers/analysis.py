"""
routers/analysis.py — Analysis, ranking, feedback, analytics.

FIXES APPLIED:
  #1 CRITICAL — compare_resume_to_jd() now saves embeddings to resume_embeddings /
                jd_embeddings tables after computing them. Without this, rank_resumes_by_jd()
                queries those empty tables and always returns 0 results — the Rank page
                was permanently broken.

  #7 LOW      — submit_feedback() now checks for existing feedback before INSERT,
                returns 409 Conflict instead of crashing with DB IntegrityError.

  #8 LOW      — analytics trend query now uses DATE(created_at AT TIME ZONE 'UTC')
                to make timezone handling explicit.
"""
import json
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session
from sqlalchemy import text
from typing import List
import structlog

from app.database import get_db
from app.models.user import User
from app.models.resume import (
    Resume, JobDescription, AnalysisResult, Feedback, Analytics,
    ResumeEmbedding, JDEmbedding,
)
from app.schemas import (
    AnalysisRequest, AnalysisResultOut, SuggestionDetail,
    RankingResponse, RankedResume, FeedbackCreate, FeedbackOut, AnalyticsSummary,
)
from app.utils.guest import get_guest_user
from app.services.embedding_service import generate_embedding
from app.services.similarity_service import cosine_similarity, rank_resumes_by_jd
from app.services.gap_service import run_gap_analysis

logger = structlog.get_logger()
router = APIRouter(prefix="/analysis", tags=["Analysis"])


# ── Sync comparison ──────────────────────────────────────────────────────────

@router.post("/compare", response_model=AnalysisResultOut)
def compare_resume_to_jd(
    request: AnalysisRequest,
    current_user: User = Depends(get_guest_user),
    db: Session = Depends(get_db),
):
    """
    Compare one resume to one job description.
    Returns full analysis synchronously (5–15 seconds).

    FIX #1: Embeddings are now saved to resume_embeddings / jd_embeddings after
    computation so that rank_resumes_by_jd() can find them via pgvector queries.
    Uses upsert pattern — safe to call multiple times on the same resume/JD.
    """
    import time
    start = time.time()

    resume = db.query(Resume).filter(
        Resume.id == request.resume_id,
        Resume.user_id == current_user.id,
    ).first()
    jd = db.query(JobDescription).filter(
        JobDescription.id == request.jd_id,
        JobDescription.user_id == current_user.id,
    ).first()

    if not resume:
        raise HTTPException(404, "Resume not found")
    if not jd:
        raise HTTPException(404, "Job description not found")
    if not resume.extracted_text:
        raise HTTPException(422, "Resume has no extracted text. Re-upload the file.")
    if not jd.text:
        raise HTTPException(422, "Job description is empty.")

    # Generate embeddings
    resume_emb = generate_embedding(resume.extracted_text)
    jd_emb = generate_embedding(jd.text)

    # ── FIX #1: Save embeddings so rank_resumes_by_jd() can find them ────────
    # Use upsert pattern: only insert if no row exists yet for this resume/JD.
    # This avoids a unique-constraint violation if analysis is run twice.
    existing_r_emb = db.query(ResumeEmbedding).filter(
        ResumeEmbedding.resume_id == resume.id
    ).first()
    if not existing_r_emb:
        db.add(ResumeEmbedding(resume_id=resume.id, embedding=resume_emb))
        logger.info("Saved resume embedding", resume_id=str(resume.id))

    existing_jd_emb = db.query(JDEmbedding).filter(
        JDEmbedding.jd_id == jd.id
    ).first()
    if not existing_jd_emb:
        db.add(JDEmbedding(jd_id=jd.id, embedding=jd_emb))
        logger.info("Saved JD embedding", jd_id=str(jd.id))
    # ─────────────────────────────────────────────────────────────────────────

    score = cosine_similarity(resume_emb, jd_emb)
    gap = run_gap_analysis(resume.extracted_text, jd.text, score)
    ms = (time.time() - start) * 1000

    result = AnalysisResult(
        resume_id=resume.id,
        jd_id=jd.id,
        similarity_score=score,
        missing_skills=gap["missing_skills"],
        suggestions=json.dumps(gap["suggestions"]),
        processing_time_ms=ms,
    )
    db.add(result)
    db.add(Analytics(user_id=current_user.id, similarity_score=score, processing_time_ms=ms))

    try:
        db.commit()
        db.refresh(result)
    except Exception as e:
        db.rollback()
        logger.error("Failed to save analysis", error=str(e))
        raise HTTPException(500, "Failed to save analysis result.")

    logger.info("Analysis complete", score=round(score, 3), ms=round(ms))
    return _format_result(result)


# ── Async comparison ──────────────────────────────────────────────────────────

@router.post("/compare/async")
def compare_async(
    request: AnalysisRequest,
    current_user: User = Depends(get_guest_user),
    db: Session = Depends(get_db),
):
    """Queue a background Celery task. Returns task_id to poll."""
    try:
        from app.celery_worker import analyze_resume_task
        task = analyze_resume_task.delay(
            str(request.resume_id), str(request.jd_id), str(current_user.id)
        )
        return {"task_id": task.id, "status": "queued"}
    except Exception:
        raise HTTPException(503, "Async processing unavailable. Use POST /analysis/compare.")


@router.get("/tasks/{task_id}")
def get_task_status(task_id: str):
    """Poll async task status: PENDING → PROGRESS → SUCCESS / FAILURE"""
    try:
        from celery.result import AsyncResult
        from app.celery_worker import celery
        result = AsyncResult(task_id, app=celery)
        resp = {"task_id": task_id, "status": result.state}
        if result.state == "PROGRESS":
            resp["step"] = result.info.get("step", "Processing")
        elif result.state == "SUCCESS":
            resp["result"] = result.result
        elif result.state == "FAILURE":
            resp["error"] = str(result.info)
        return resp
    except Exception:
        raise HTTPException(503, "Task queue unavailable.")


# ── Ranking ───────────────────────────────────────────────────────────────────

@router.get("/rank", response_model=RankingResponse)
def rank_all_resumes(
    jd_id: UUID = Query(..., description="Job description UUID to rank against"),
    limit: int = Query(10, ge=1, le=50),
    current_user: User = Depends(get_guest_user),
    db: Session = Depends(get_db),
):
    """
    Rank ALL of the user's resumes against one job description using pgvector.
    NOTE: Resumes only appear here after at least one /analysis/compare call,
    which now saves their embeddings automatically (FIX #1).
    """
    jd = db.query(JobDescription).filter(
        JobDescription.id == jd_id,
        JobDescription.user_id == current_user.id,
    ).first()
    if not jd:
        raise HTTPException(404, "Job description not found")

    jd_emb = generate_embedding(jd.text)
    ranked = rank_resumes_by_jd(db=db, jd_embedding=jd_emb, user_id=current_user.id, limit=limit)

    return RankingResponse(
        jd_id=jd_id,
        ranked_resumes=[RankedResume(**r) for r in ranked],
        total_compared=len(ranked),
    )


# ── History ───────────────────────────────────────────────────────────────────

@router.get("/history", response_model=List[AnalysisResultOut])
def get_analysis_history(
    limit: int = Query(20, ge=1, le=100),
    current_user: User = Depends(get_guest_user),
    db: Session = Depends(get_db),
):
    """Get the most recent analysis results for the current user."""
    results = (
        db.query(AnalysisResult)
        .join(Resume, AnalysisResult.resume_id == Resume.id)
        .filter(Resume.user_id == current_user.id)
        .order_by(AnalysisResult.created_at.desc())
        .limit(limit)
        .all()
    )
    return [_format_result(r) for r in results]


@router.get("/results/{result_id}", response_model=AnalysisResultOut)
def get_analysis_result(
    result_id: UUID,
    current_user: User = Depends(get_guest_user),
    db: Session = Depends(get_db),
):
    result = (
        db.query(AnalysisResult)
        .join(Resume)
        .filter(AnalysisResult.id == result_id, Resume.user_id == current_user.id)
        .first()
    )
    if not result:
        raise HTTPException(404, "Result not found")
    return _format_result(result)


# ── Feedback ──────────────────────────────────────────────────────────────────

@router.post("/feedback", response_model=FeedbackOut, status_code=status.HTTP_201_CREATED)
def submit_feedback(
    feedback_data: FeedbackCreate,
    current_user: User = Depends(get_guest_user),
    db: Session = Depends(get_db),
):
    """
    Submit a 1–5 star rating for an analysis result.

    FIX #7: Now checks for existing feedback before INSERT.
    Feedback.analysis_id has a unique constraint — a second INSERT would raise
    psycopg2.errors.UniqueViolation (IntegrityError) which previously propagated
    as an unhandled 500. Now returns 409 Conflict with a clear message.
    """
    result = (
        db.query(AnalysisResult)
        .join(Resume)
        .filter(
            AnalysisResult.id == feedback_data.analysis_id,
            Resume.user_id == current_user.id,
        )
        .first()
    )
    if not result:
        raise HTTPException(404, "Analysis result not found")

    # FIX #7: check for duplicate before INSERT
    existing = db.query(Feedback).filter(
        Feedback.analysis_id == feedback_data.analysis_id
    ).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Feedback already submitted for this analysis."
        )

    feedback = Feedback(
        analysis_id=feedback_data.analysis_id,
        rating=feedback_data.rating,
        comments=feedback_data.comments,
    )
    db.add(feedback)
    db.commit()
    db.refresh(feedback)
    return feedback


# ── Analytics ─────────────────────────────────────────────────────────────────

@router.get("/analytics/summary", response_model=AnalyticsSummary)
def get_analytics_summary(
    current_user: User = Depends(get_guest_user),
    db: Session = Depends(get_db),
):
    """Dashboard summary: total analyses, average score, top missing skills."""
    stats = db.execute(text("""
        SELECT COUNT(*) as total, AVG(similarity_score) as avg_score
        FROM analytics
        WHERE user_id = CAST(:uid AS uuid)
    """), {"uid": str(current_user.id)}).fetchone()

    top_skills = db.execute(text("""
        SELECT unnest(missing_skills) AS skill, COUNT(*) as count
        FROM analysis_results ar
        JOIN resumes r ON r.id = ar.resume_id
        WHERE r.user_id = CAST(:uid AS uuid)
          AND missing_skills IS NOT NULL
        GROUP BY skill
        ORDER BY count DESC
        LIMIT 10
    """), {"uid": str(current_user.id)}).fetchall()

    # FIX #8: explicit UTC timezone so DATE() grouping is consistent
    # regardless of the DB server's local timezone setting.
    trend = db.execute(text("""
        SELECT DATE(created_at AT TIME ZONE 'UTC') as date,
               AVG(similarity_score) as avg_score
        FROM analytics
        WHERE user_id = CAST(:uid AS uuid)
        GROUP BY DATE(created_at AT TIME ZONE 'UTC')
        ORDER BY date DESC
        LIMIT 30
    """), {"uid": str(current_user.id)}).fetchall()

    return AnalyticsSummary(
        total_analyses=stats.total or 0,
        average_similarity=round(float(stats.avg_score or 0) * 100, 1),
        top_missing_skills=[{"skill": r.skill, "count": r.count} for r in top_skills],
        analyses_over_time=[
            {"date": str(r.date), "avg_score": round(float(r.avg_score) * 100, 1)}
            for r in trend
        ],
    )


# ── Helper ────────────────────────────────────────────────────────────────────

def _format_result(result: AnalysisResult) -> AnalysisResultOut:
    suggestions = None
    if result.suggestions:
        try:
            raw = json.loads(result.suggestions)
            suggestions = SuggestionDetail(**raw)
        except Exception:
            pass

    return AnalysisResultOut(
        id=result.id,
        resume_id=result.resume_id,
        jd_id=result.jd_id,
        similarity_score=result.similarity_score,
        similarity_percentage=round(result.similarity_score * 100, 1),
        missing_skills=result.missing_skills or [],
        suggestions=suggestions,
        processing_time_ms=result.processing_time_ms,
        created_at=result.created_at,
    )

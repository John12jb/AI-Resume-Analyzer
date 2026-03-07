"""
celery_worker.py — Async Celery task queue (optional, Redis-backed).

Vercel-safe: if celery or redis is unavailable, silently sets
CELERY_AVAILABLE=False. All endpoints that need async work fall back
to raising HTTP 503 and directing clients to the sync endpoint.

Fix BUG #7: settings accessed inside the try block — if Celery IS
importable but Redis URL is malformed, Celery() constructor can raise
in unexpected ways. Now wrapped more tightly with explicit exception logging.
"""
import structlog

logger = structlog.get_logger()

celery = None
CELERY_AVAILABLE = False

try:
    from celery import Celery
    from app.config import get_settings

    _settings = get_settings()

    celery = Celery(
        "resume_tasks",
        broker=_settings.redis_url,
        backend=_settings.redis_url,
        include=["app.celery_worker"],
    )
    celery.conf.update(
        task_serializer="json",
        result_serializer="json",
        accept_content=["json"],
        result_expires=3600,
        task_track_started=True,
        worker_prefetch_multiplier=1,
        broker_connection_retry_on_startup=False,   # don't hang on startup
    )
    CELERY_AVAILABLE = True
    logger.info("Celery initialized", broker=_settings.redis_url)

except ImportError:
    logger.info("Celery not installed — async tasks disabled")
except Exception as e:
    logger.warning("Celery init failed — async tasks disabled", error=str(e))
    celery = None
    CELERY_AVAILABLE = False


def analyze_resume_task_sync(resume_id: str, jd_id: str, user_id: str) -> dict:
    """Synchronous fallback when Celery is unavailable."""
    import json, time
    from app.database import SessionLocal
    from app.models.resume import Resume, JobDescription, ResumeEmbedding, JDEmbedding, AnalysisResult
    from app.services.embedding_service import generate_embedding
    from app.services.similarity_service import cosine_similarity
    from app.services.gap_service import run_gap_analysis

    db = SessionLocal()
    start = time.time()
    try:
        resume = db.query(Resume).filter(Resume.id == resume_id).first()
        jd = db.query(JobDescription).filter(JobDescription.id == jd_id).first()
        if not resume or not jd:
            raise ValueError("Resume or JD not found")

        r_emb = generate_embedding(resume.extracted_text)
        j_emb = generate_embedding(jd.text)

        if not resume.embedding:
            db.add(ResumeEmbedding(resume_id=resume.id, embedding=r_emb))
        if not jd.embedding:
            db.add(JDEmbedding(jd_id=jd.id, embedding=j_emb))
        db.commit()

        score = cosine_similarity(r_emb, j_emb)
        gap = run_gap_analysis(resume.extracted_text, jd.text, score)
        ms = (time.time() - start) * 1000

        result = AnalysisResult(
            resume_id=resume.id, jd_id=jd.id,
            similarity_score=score,
            missing_skills=gap["missing_skills"],
            suggestions=json.dumps(gap["suggestions"]),
            processing_time_ms=ms,
        )
        db.add(result)
        db.commit()
        db.refresh(result)
        return {"analysis_id": str(result.id), "similarity_score": score}
    finally:
        db.close()


if CELERY_AVAILABLE and celery is not None:
    @celery.task(bind=True, name="analyze_resume")
    def analyze_resume_task(self, resume_id: str, jd_id: str, user_id: str):
        self.update_state(state="PROGRESS", meta={"step": "Starting analysis"})
        return analyze_resume_task_sync(resume_id, jd_id, user_id)

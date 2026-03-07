"""
routers/resume.py — Resume upload and Job Description CRUD.

Auth removed: get_current_user → get_guest_user (app/utils/guest.py).
All data is owned by the shared guest user. No Bearer token required.
"""
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, status
from sqlalchemy.orm import Session
from typing import List
import os
import structlog

from app.database import get_db
from app.models.user import User
from app.models.resume import Resume, JobDescription
from app.schemas import ResumeOut, JobDescriptionCreate, JobDescriptionOut
from app.utils.guest import get_guest_user
from app.services.parser_service import parse_resume_file
from app.services.storage_service import upload_file

logger = structlog.get_logger()
router = APIRouter(tags=["Resumes & Jobs"])

ALLOWED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".txt", ".tiff"}
ALLOWED_MIME_TYPES = {
    "application/pdf",
    "image/png", "image/jpeg", "image/jpg", "image/tiff",
    "text/plain",
    "application/octet-stream",
}


def _get_max_size() -> int:
    from app.config import get_settings
    return get_settings().max_upload_bytes


def _get_max_mb() -> int:
    from app.config import get_settings
    return get_settings().max_upload_size_mb


def _validate_file(file: UploadFile) -> str:
    _, ext = os.path.splitext((file.filename or "").lower())
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{ext}'. Accepted: PDF, PNG, JPG, TXT"
        )
    if file.content_type and file.content_type not in ALLOWED_MIME_TYPES:
        raise HTTPException(status_code=400, detail=f"Invalid content type: {file.content_type}")
    return ext


# ── Resume endpoints ──────────────────────────────────────────────────────────

@router.post("/resumes/upload", response_model=ResumeOut, status_code=status.HTTP_201_CREATED)
async def upload_resume(
    file: UploadFile = File(...),
    current_user: User = Depends(get_guest_user),
    db: Session = Depends(get_db),
):
    """Upload and parse a resume. Accepted: PDF, PNG, JPG, TXT (max 10 MB)."""
    _validate_file(file)

    max_size = _get_max_size()
    max_mb = _get_max_mb()
    chunks, total = [], 0

    while True:
        chunk = await file.read(65536)
        if not chunk:
            break
        total += len(chunk)
        if total > max_size:
            raise HTTPException(status_code=413, detail=f"File too large. Max {max_mb} MB.")
        chunks.append(chunk)

    file_bytes = b"".join(chunks)
    if not file_bytes:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    try:
        extracted_text = parse_resume_file(file_bytes, file.filename or "resume")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error("Text extraction failed", filename=file.filename, error=str(e))
        raise HTTPException(status_code=422, detail="Could not extract text from file.")

    if not extracted_text.strip():
        raise HTTPException(
            status_code=422,
            detail="No text found in the uploaded file. Try a text-based PDF."
        )

    try:
        file_url = upload_file(file_bytes, file.filename or "resume", str(current_user.id))
    except Exception as e:
        logger.warning("Storage upload failed — continuing without URL", error=str(e))
        file_url = None

    resume = Resume(
        user_id=current_user.id,
        filename=file.filename,
        file_url=file_url,
        extracted_text=extracted_text,
    )
    try:
        db.add(resume)
        db.commit()
        db.refresh(resume)
    except Exception as e:
        db.rollback()
        logger.error("DB save failed", error=str(e))
        raise HTTPException(status_code=500, detail="Failed to save resume.")

    logger.info("Resume uploaded", id=str(resume.id), chars=len(extracted_text))
    return resume


@router.get("/resumes", response_model=List[ResumeOut])
def list_resumes(
    current_user: User = Depends(get_guest_user),
    db: Session = Depends(get_db),
):
    return (
        db.query(Resume)
        .filter(Resume.user_id == current_user.id)
        .order_by(Resume.created_at.desc())
        .all()
    )


@router.get("/resumes/{resume_id}", response_model=ResumeOut)
def get_resume(
    resume_id: str,
    current_user: User = Depends(get_guest_user),
    db: Session = Depends(get_db),
):
    r = db.query(Resume).filter(
        Resume.id == resume_id, Resume.user_id == current_user.id
    ).first()
    if not r:
        raise HTTPException(404, "Resume not found")
    return r


@router.delete("/resumes/{resume_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_resume(
    resume_id: str,
    current_user: User = Depends(get_guest_user),
    db: Session = Depends(get_db),
):
    r = db.query(Resume).filter(
        Resume.id == resume_id, Resume.user_id == current_user.id
    ).first()
    if not r:
        raise HTTPException(404, "Resume not found")
    db.delete(r)
    db.commit()


# ── Job Description endpoints ─────────────────────────────────────────────────

@router.post("/jobs", response_model=JobDescriptionOut, status_code=status.HTTP_201_CREATED)
def create_job_description(
    jd_data: JobDescriptionCreate,
    current_user: User = Depends(get_guest_user),
    db: Session = Depends(get_db),
):
    jd = JobDescription(
        user_id=current_user.id,
        title=jd_data.title,
        company=jd_data.company,
        text=jd_data.text,
    )
    try:
        db.add(jd)
        db.commit()
        db.refresh(jd)
    except Exception as e:
        db.rollback()
        raise HTTPException(500, "Failed to save job description.")
    return jd


@router.get("/jobs", response_model=List[JobDescriptionOut])
def list_job_descriptions(
    current_user: User = Depends(get_guest_user),
    db: Session = Depends(get_db),
):
    return (
        db.query(JobDescription)
        .filter(JobDescription.user_id == current_user.id)
        .order_by(JobDescription.created_at.desc())
        .all()
    )


@router.delete("/jobs/{jd_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_job_description(
    jd_id: str,
    current_user: User = Depends(get_guest_user),
    db: Session = Depends(get_db),
):
    jd = db.query(JobDescription).filter(
        JobDescription.id == jd_id, JobDescription.user_id == current_user.id
    ).first()
    if not jd:
        raise HTTPException(404, "Job description not found")
    db.delete(jd)
    db.commit()

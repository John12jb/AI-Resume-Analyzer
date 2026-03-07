"""
services/similarity_service.py - Cosine similarity computation
Supports both: in-Python (numpy) and in-database (pgvector)
"""
import numpy as np
import structlog
from typing import Optional
from uuid import UUID
from sqlalchemy.orm import Session
from sqlalchemy import text

logger = structlog.get_logger()


def cosine_similarity(vec1: list[float], vec2: list[float]) -> float:
    """
    Compute cosine similarity between two embedding vectors.

    Formula: sim(A, B) = (A · B) / (||A|| × ||B||)

    Returns a value between 0 and 1:
    - 1.0 = identical
    - 0.9+ = highly similar
    - 0.7-0.9 = moderately similar
    - < 0.7 = low similarity

    This is more meaningful than Euclidean distance for text embeddings
    because it measures the angle between vectors, not their magnitude.
    """
    a = np.array(vec1, dtype=np.float32)
    b = np.array(vec2, dtype=np.float32)

    norm_a = np.linalg.norm(a)
    norm_b = np.linalg.norm(b)

    if norm_a == 0 or norm_b == 0:
        logger.warning("Zero-norm vector encountered in cosine similarity")
        return 0.0

    similarity = float(np.dot(a, b) / (norm_a * norm_b))

    # Clamp to [0, 1] range (floating point can give slight negatives)
    return max(0.0, min(1.0, similarity))


def similarity_to_percentage(score: float) -> float:
    """Convert 0-1 similarity score to a human-readable percentage."""
    return round(score * 100, 1)


def rank_resumes_by_jd(
    db: Session,
    jd_embedding: list[float],
    user_id: Optional[UUID] = None,
    limit: int = 10
) -> list[dict]:
    """
    Use pgvector's <=> cosine distance operator to rank all resumes
    against a job description embedding directly in PostgreSQL.

    This is MUCH faster than Python-side comparison for large datasets
    because:
    1. No data transfer of all embeddings from DB to Python
    2. PostgreSQL uses IVFFlat index for approximate nearest-neighbor
    3. Scales to millions of records

    Returns ranked list of {resume_id, similarity_score}
    """
    # Build embedding as PostgreSQL vector literal
    embedding_str = f"[{','.join(str(v) for v in jd_embedding)}]"

    # Base query using pgvector's <=> cosine distance
    # Note: <=> returns distance (0=identical), so we do 1 - distance for similarity
    query = text("""
        SELECT
            r.id AS resume_id,
            r.filename,
            r.user_id,
            1 - (re.embedding <=> CAST(:embedding AS vector)) AS similarity_score
        FROM resume_embeddings re
        JOIN resumes r ON r.id = re.resume_id
        WHERE (:user_id IS NULL OR r.user_id = CAST(:user_id AS uuid))
        ORDER BY re.embedding <=> CAST(:embedding AS vector)
        LIMIT :limit
    """)

    result = db.execute(query, {
        "embedding": embedding_str,
        "user_id": str(user_id) if user_id else None,
        "limit": limit
    })

    ranked = []
    for row in result:
        score = max(0.0, min(1.0, float(row.similarity_score)))
        ranked.append({
            "resume_id": row.resume_id,
            "filename": row.filename,
            "similarity_score": score,
            "similarity_percentage": similarity_to_percentage(score)
        })

    logger.info(f"Ranked {len(ranked)} resumes against JD")
    return ranked


def interpret_score(score: float) -> str:
    """
    Human-readable interpretation of a similarity score.
    Helps users understand what the number means.
    """
    if score >= 0.90:
        return "Excellent match — your resume closely aligns with this role"
    elif score >= 0.80:
        return "Strong match — minor gaps to address"
    elif score >= 0.70:
        return "Good match — some skill gaps present"
    elif score >= 0.60:
        return "Moderate match — significant improvements recommended"
    elif score >= 0.50:
        return "Weak match — major skill gaps to bridge"
    else:
        return "Poor match — consider whether this role aligns with your background"

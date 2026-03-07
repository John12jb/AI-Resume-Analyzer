"""
services/embedding_service.py - OpenAI embedding generation with Redis caching

Fix: OpenAI client is now lazy-initialized (_get_client()) instead of created
at module import time. This prevents FUNCTION_INVOCATION_FAILED on Vercel when
OPENAI_API_KEY hasn't been set yet in environment variables.
"""
import hashlib
import json
import structlog
from typing import Optional

logger = structlog.get_logger()

# ── Lazy clients ──────────────────────────────────────────────────────────────
# NEVER instantiate OpenAI() or read settings at module level.
# Vercel imports all modules before the first request. If any module-level
# code raises (missing API key, bad URL, etc.) the function crashes immediately.

_openai_client = None
_redis_client = None


def _get_client():
    """Return the OpenAI client, creating it on first call."""
    global _openai_client
    if _openai_client is not None:
        return _openai_client

    from openai import OpenAI
    from app.config import get_settings
    settings = get_settings()

    if not settings.openai_api_key:
        raise RuntimeError(
            "OPENAI_API_KEY is not set. "
            "Add it to your Vercel Environment Variables or .env file."
        )

    _openai_client = OpenAI(api_key=settings.openai_api_key)
    return _openai_client


def _get_redis():
    """Return Redis client, or None if unavailable (non-fatal)."""
    global _redis_client
    if _redis_client is not None:
        return _redis_client
    try:
        import redis
        from app.config import get_settings
        settings = get_settings()
        r = redis.from_url(settings.redis_url, decode_responses=True, socket_timeout=2)
        r.ping()
        _redis_client = r
        logger.info("Redis connected for embedding cache")
        return _redis_client
    except Exception as e:
        logger.warning("Redis unavailable — running without cache", error=str(e))
        return None


# ── Cache helpers ─────────────────────────────────────────────────────────────

def _cache_key(text: str) -> str:
    return f"emb:{hashlib.sha256(text.encode()).hexdigest()}"


def _get_cached_embedding(text: str) -> Optional[list[float]]:
    r = _get_redis()
    if r is None:
        return None
    try:
        cached = r.get(_cache_key(text))
        if cached:
            return json.loads(cached)
    except Exception as e:
        logger.warning("Cache read failed", error=str(e))
    return None


def _store_embedding_cache(text: str, embedding: list[float]) -> None:
    r = _get_redis()
    if r is None:
        return
    try:
        r.set(_cache_key(text), json.dumps(embedding), ex=86400)
    except Exception as e:
        logger.warning("Cache write failed", error=str(e))


# ── Public API ────────────────────────────────────────────────────────────────

def generate_embedding(text: str) -> list[float]:
    """
    Generate a 1536-dim embedding. Checks Redis cache first, calls OpenAI on miss.
    Raises RuntimeError with a clear message if OPENAI_API_KEY is missing.
    """
    if not text or not text.strip():
        raise ValueError("Cannot generate embedding for empty text")

    text = text[:32000]  # ~8k tokens max

    cached = _get_cached_embedding(text)
    if cached is not None:
        logger.info("Embedding cache hit")
        return cached

    client = _get_client()
    try:
        response = client.embeddings.create(
            model="text-embedding-3-small",
            input=text,
            encoding_format="float"
        )
        embedding = response.data[0].embedding
        _store_embedding_cache(text, embedding)
        logger.info("Embedding generated", dimensions=len(embedding))
        return embedding
    except Exception as e:
        logger.error("OpenAI embedding failed", error=str(e))
        raise RuntimeError(f"Failed to generate embedding: {str(e)}")


def generate_batch_embeddings(texts: list[str]) -> list[list[float]]:
    """Generate embeddings for multiple texts in one API call."""
    if not texts:
        return []

    results: list = [None] * len(texts)
    uncached_indices = []
    uncached_texts = []

    for i, text in enumerate(texts):
        cached = _get_cached_embedding(text)
        if cached is not None:
            results[i] = cached
        else:
            uncached_indices.append(i)
            uncached_texts.append(text[:32000])

    if uncached_texts:
        client = _get_client()
        try:
            response = client.embeddings.create(
                model="text-embedding-3-small",
                input=uncached_texts,
                encoding_format="float"
            )
            for idx, data in zip(uncached_indices, response.data):
                emb = data.embedding
                results[idx] = emb
                _store_embedding_cache(texts[idx], emb)
        except Exception as e:
            logger.error("Batch embedding failed", error=str(e))
            raise

    return results

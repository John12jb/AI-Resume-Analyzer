"""
database.py — SQLAlchemy engine, session factory, and table initialisation.

VERCEL SERVERLESS RULES (every point matters):

Rule 1 — NullPool, not connection pooling.
  Traditional servers keep a pool of N connections alive between requests.
  Vercel kills the Python process after every response (or after idle timeout).
  With pool_size=2 each invocation holds 2 open Postgres connections for its
  entire lifetime. At 50 concurrent invocations that's 100 held connections —
  Neon free tier limit. The next request hits "remaining connection slots are
  reserved for non-replication superuser connections" → FUNCTION_INVOCATION_FAILED.
  NullPool opens exactly ONE connection per request and closes it immediately.

Rule 2 — Lazy engine creation.
  _get_engine() is called the first time get_db() is called (i.e. on the first
  real request), not at import time. This keeps cold-start time fast.

Rule 3 — Auto-create tables on first engine creation.
  init_db() is called inside _get_engine() the first time the engine is built.
  This means tables are created automatically on first request if they don't
  exist yet (e.g. fresh Neon DB). It's idempotent — safe to run repeatedly.
  In production you'd use Alembic migrations instead, but for serverless
  convenience this "create if missing" approach prevents the "relation does
  not exist" error every user hits on a fresh deploy.
"""
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker, DeclarativeBase
from sqlalchemy.pool import NullPool          # ← key for serverless
import structlog

logger = structlog.get_logger()


class Base(DeclarativeBase):
    pass


_engine = None
_SessionLocal = None
_tables_initialised = False   # guard so init_db runs once per process


# ── URL normalisation ─────────────────────────────────────────────────────────

def _build_db_url(raw_url: str) -> str:
    """
    Normalise the DB URL for SQLAlchemy + Neon/Supabase/Railway.

    Issues fixed here:
    - "postgres://" prefix rejected by SQLAlchemy 2.x (requires "postgresql://")
    - Cloud DBs require SSL but raw Neon URLs often omit sslmode
    """
    if not raw_url:
        return raw_url

    url = raw_url.replace("postgres://", "postgresql://", 1)

    cloud_hosts = (
        "neon.tech", "supabase.com", "railway.app",
        "amazonaws.com", "azure.com", "render.com",
        "planetscale.com",
    )
    is_cloud = any(h in url for h in cloud_hosts)
    if is_cloud and "sslmode=" not in url:
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}sslmode=require"

    return url


# ── Engine ────────────────────────────────────────────────────────────────────

def _get_engine():
    global _engine, _tables_initialised

    if _engine is not None:
        return _engine

    from app.config import get_settings
    settings = get_settings()

    if not settings.database_url:
        raise RuntimeError(
            "DATABASE_URL is not set. "
            "Go to Vercel → your project → Settings → Environment Variables "
            "and add DATABASE_URL (get it from neon.tech for free)."
        )

    db_url = _build_db_url(settings.database_url)

    # NullPool: open connection → query → close. No pooling.
    # This is the ONLY correct pool strategy for serverless functions.
    _engine = create_engine(
        db_url,
        poolclass=NullPool,
        echo=settings.debug,
        connect_args={
            "connect_timeout": 10,   # fail fast on network issues
            "options": "-c statement_timeout=30000",  # 30s query timeout
        },
    )

    # Auto-create tables on first engine creation (once per process).
    # Idempotent — CREATE TABLE IF NOT EXISTS under the hood.
    if not _tables_initialised:
        _tables_initialised = True
        try:
            _init_db_once(_engine)
        except Exception as e:
            logger.warning(
                "Auto table-creation failed — tables may already exist or "
                "you may lack CREATE privilege. Run init_db() manually if needed.",
                error=str(e),
            )

    return _engine


def _init_db_once(engine) -> None:
    """
    Create pgvector extension and all SQLAlchemy-mapped tables.
    Called automatically on first engine creation. Safe to call multiple times.
    """
    # Import models so SQLAlchemy knows about all tables before create_all
    import app.models.user    # noqa: F401
    import app.models.resume  # noqa: F401

    with engine.connect() as conn:
        try:
            conn.execute(text('CREATE EXTENSION IF NOT EXISTS "uuid-ossp"'))
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            conn.commit()
            logger.info("DB extensions verified (uuid-ossp, vector)")
        except Exception as e:
            conn.rollback()
            logger.warning("Extension creation skipped (may need superuser)", error=str(e))

    Base.metadata.create_all(bind=engine)
    logger.info("DB tables verified / created")


# ── Public API ────────────────────────────────────────────────────────────────

def _get_session_factory():
    global _SessionLocal
    if _SessionLocal is None:
        _SessionLocal = sessionmaker(
            autocommit=False,
            autoflush=False,
            bind=_get_engine(),
        )
    return _SessionLocal


def get_db():
    """FastAPI dependency — yields a DB session, always closes on exit."""
    db = _get_session_factory()()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def SessionLocal():
    """Direct session factory for Celery workers and scripts."""
    return _get_session_factory()()


def init_db():
    """
    Public entry point to manually (re-)initialise tables.
    Useful from scripts or a /setup admin endpoint.
    """
    _init_db_once(_get_engine())

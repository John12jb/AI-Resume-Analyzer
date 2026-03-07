"""
app/main.py — FastAPI application factory.

All decisions explained inline. Key rules for Vercel serverless:
  1. lifespan must NEVER raise — any exception = FUNCTION_INVOCATION_FAILED
  2. Shared Limiter singleton (utils/rate_limiter.py)
  3. DB tables auto-created in database._get_engine() — no init_db() in lifespan
  4. /docs hidden in production, accessible in development
  5. /setup endpoint triggers manual DB initialisation if auto-creation failed
"""
import structlog
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import get_settings

logger = structlog.get_logger()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    App startup / shutdown hook.

    CRITICAL: Do NOT raise here. An exception in lifespan propagates to
    every request as FUNCTION_INVOCATION_FAILED. Log warnings instead.
    """
    settings = get_settings()

    if settings.secret_key == "changeme-at-least-32-chars-long!!":
        logger.critical(
            "INSECURE SECRET_KEY detected — tokens are forgeable! "
            "Set SECRET_KEY in Vercel → Settings → Environment Variables."
        )
    if not settings.database_url:
        logger.critical(
            "DATABASE_URL not set — all DB operations will fail. "
            "Add it in Vercel → Settings → Environment Variables."
        )
    if not settings.openai_api_key:
        logger.critical(
            "OPENAI_API_KEY not set — analysis endpoints will fail. "
            "Add it in Vercel → Settings → Environment Variables."
        )

    logger.info(
        "App started",
        name=settings.app_name,
        version=settings.app_version,
        env=settings.environment,
    )
    yield
    logger.info("App shutdown")


def create_app() -> FastAPI:
    settings = get_settings()
    is_prod = settings.environment == "production"

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=(
            "AI-powered resume analysis — FastAPI + OpenAI + pgvector.\n\n"
            "**Quick start:** POST /resumes/upload → POST /jobs → "
            "POST /resumes/upload → POST /jobs → POST /analysis/compare"
        ),
        lifespan=lifespan,
        docs_url=None if is_prod else "/docs",
        redoc_url=None if is_prod else "/redoc",
        openapi_url=None if is_prod else "/openapi.json",
    )

    # ── Security headers ──────────────────────────────────────────────────────
    @app.middleware("http")
    async def add_security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Strict-Transport-Security"] = (
            "max-age=31536000; includeSubDomains"
        )
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = (
            "camera=(), microphone=(), geolocation=()"
        )
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline'; "
            "style-src 'self' 'unsafe-inline'; "
            "font-src 'self' data:; "
            "img-src 'self' data: blob:; "
            "connect-src 'self'; "
            "frame-ancestors 'none';"
        )
        # MutableHeaders has no .pop() — use del with existence check instead
        for _h in ("server", "x-powered-by"):
            if _h in response.headers:
                del response.headers[_h]
        return response

    # ── Rate limiting ─────────────────────────────────────────────────────────
    # Shared singleton from utils/rate_limiter.py — see that file for full
    # explanation of why two separate Limiter() instances crash slowapi.
    from app.utils.rate_limiter import get_limiter
    limiter = get_limiter()
    if limiter is not None:
        try:
            from slowapi import _rate_limit_exceeded_handler
            from slowapi.errors import RateLimitExceeded
            app.state.limiter = limiter
            app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
            logger.info("Rate limiting enabled")
        except Exception as e:
            logger.warning("Rate limiting setup failed (non-fatal)", error=str(e))

    # ── CORS ──────────────────────────────────────────────────────────────────
    origins = settings.cors_origins
    wildcard = "*" in origins
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_origin_regex=(
            r"https://.*\.(vercel\.app|netlify\.app|railway\.app)$"
        ),
        allow_credentials=not wildcard,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Accept"],
        expose_headers=[
            "X-Request-ID", "X-RateLimit-Limit", "X-RateLimit-Remaining"
        ],
        max_age=600,
    )

    # ── Global exception handler ──────────────────────────────────────────────
    @app.exception_handler(Exception)
    async def global_exception_handler(request: Request, exc: Exception):
        logger.error(
            "Unhandled exception",
            path=str(request.url.path),
            error=str(exc),
            type=type(exc).__name__,
        )
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal server error. Check function logs."},
        )

    # ── Feature routers ───────────────────────────────────────────────────────
    # auth.router intentionally removed — login/register endpoints are disabled.
    # All requests are handled as the shared guest user (app/utils/guest.py).
    from app.routers import resume, analysis
    app.include_router(resume.router)
    app.include_router(analysis.router)

    # ── System endpoints ──────────────────────────────────────────────────────

    @app.get("/", include_in_schema=False)
    def root():
        return JSONResponse({
            "name": settings.app_name,
            "version": settings.app_version,
            "status": "ok",
            "docs": "disabled in production" if is_prod else "/docs",
            "health": "/health",
        })

    @app.get("/health", tags=["System"])
    def health_check():
        """Check DB connectivity and configuration status."""
        db_ok = False
        try:
            from app.database import _get_engine
            from sqlalchemy import text
            with _get_engine().connect() as conn:
                conn.execute(text("SELECT 1"))
            db_ok = True
        except Exception as e:
            logger.warning("Health check DB ping failed", error=str(e))

        return {
            "status": "healthy" if db_ok else "degraded",
            "version": settings.app_version,
            "environment": settings.environment,
            "db_configured": bool(settings.database_url),
            "db_connected": db_ok,
            "openai_configured": bool(settings.openai_api_key),
            "secret_key_set": (
                settings.secret_key != "changeme-at-least-32-chars-long!!"
            ),
        }

    @app.post("/setup", tags=["System"], include_in_schema=not is_prod)
    def setup_database():
        """
        Manually create DB tables and enable pgvector extension.

        Run this ONCE after a fresh deployment to a new database.
        It's idempotent — safe to call multiple times.
        Tables are also auto-created on the first request, but this
        endpoint lets you verify everything is set up correctly.
        """
        try:
            from app.database import init_db
            init_db()
            return {
                "status": "ok",
                "message": "Database tables created/verified successfully.",
            }
        except Exception as e:
            logger.error("Setup failed", error=str(e))
            return JSONResponse(
                status_code=500,
                content={
                    "status": "error",
                    "message": str(e),
                    "hint": (
                        "Check that DATABASE_URL is correct and your Neon/Supabase "
                        "database is reachable."
                    ),
                },
            )

    return app


app = create_app()

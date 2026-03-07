"""
utils/rate_limiter.py — Shared slowapi Limiter singleton.

IMPORTANT — SERVERLESS LIMITATION:
  In-memory rate limiting (the default) does NOT work on Vercel because:
  - Each cold start creates a fresh Python process with counter = 0
  - There is no shared memory between concurrent function invocations
  - A determined attacker simply triggers many cold starts

  For real serverless rate limiting you need a Redis-backed limiter:
    Limiter(key_func=get_remote_address, storage_uri="redis://...")
  
  Without Redis we still register slowapi to avoid crashes, but the
  limits are enforced only within a single process lifetime (~few minutes).
  This still blocks fast same-process bursts but not distributed attacks.

WHY A SINGLETON:
  slowapi requires the SAME Limiter instance to be both:
    1. app.state.limiter  (set in main.py)
    2. the decorator used on route functions (used in routers)
  
  If main.py and auth.py each create their own Limiter(), the decorator
  binds to instance A while slowapi checks app.state which holds instance B.
  → AttributeError on every rate-limited request.
  → FUNCTION_INVOCATION_FAILED

  This module holds the single shared instance. Both main.py and routers
  import from here. One object, everywhere.
"""

_limiter = None


def get_limiter():
    """Return the shared Limiter, creating it lazily on first call."""
    global _limiter
    if _limiter is not None:
        return _limiter

    try:
        from slowapi import Limiter
        from slowapi.util import get_remote_address
        from app.config import get_settings

        settings = get_settings()

        # Use Redis backend if available for cross-invocation rate limiting
        if settings.redis_url and "localhost" not in settings.redis_url:
            try:
                _limiter = Limiter(
                    key_func=get_remote_address,
                    default_limits=["200/minute"],
                    storage_uri=settings.redis_url,
                )
                return _limiter
            except Exception:
                pass  # fall through to in-memory

        # In-memory fallback (works within one process, not across invocations)
        _limiter = Limiter(
            key_func=get_remote_address,
            default_limits=["200/minute"],
        )

    except ImportError:
        _limiter = None

    return _limiter


def rate_limit(limit_string: str):
    """
    Returns a slowapi rate-limit decorator, or a transparent no-op if
    slowapi is not installed.

    Usage in routers:
        from app.utils.rate_limiter import rate_limit

        @router.post("/login")
        @rate_limit("20/minute")
        def login(request: Request, ...):   # <-- Request must be first param
    """
    limiter = get_limiter()
    if limiter is not None:
        return limiter.limit(limit_string)

    def noop(fn):
        return fn
    return noop

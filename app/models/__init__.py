# models/__init__.py — intentionally empty
#
# WHY THIS IS EMPTY:
# Importing models here (e.g. "from app.models.user import User") runs at
# module load time. On Vercel every cold start imports api/index.py which
# chains through app.main → routers → this file. If any model import fails
# (pgvector not yet enabled, DB not ready, etc.) the ENTIRE function crashes
# with FUNCTION_INVOCATION_FAILED before the first request is even processed.
#
# Instead, every file imports exactly what it needs directly:
#   from app.models.user import User
#   from app.models.resume import Resume, JobDescription
# This limits the blast radius of any single import failure.

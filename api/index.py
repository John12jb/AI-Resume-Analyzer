"""
api/index.py — Vercel serverless entrypoint.

Vercel looks for a variable named exactly `app` in this file.
Every request that matches the rewrites in vercel.json is routed here.

sys.path manipulation: Vercel runs this file from the /api/ subdirectory.
Without the path insert, `import app.main` would fail with ModuleNotFoundError
because Python can't find the `app` package from inside `/api/`.
"""
import sys
import os

# Add project root to path so `from app.main import app` resolves correctly
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.main import app  # noqa: F401  — Vercel requires the name `app`

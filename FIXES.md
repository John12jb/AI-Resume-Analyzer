# Bug Fixes & Changes

## Critical Bugs Fixed

### 1. Docker — Frontend can't reach API (blank screen / connection refused)
**Root cause:** `API_BASE_URL=http://api:8000` used the Docker-internal hostname.
The browser runs on the HOST machine and can't resolve `api` as a hostname.
**Fix:** Changed to `API_BASE_URL=http://localhost:8000` (the mapped port).

### 2. Login fails with 422 Unprocessable Entity
**Root cause:** Streamlit was posting JSON (`{"username":..., "password":...}`) but
FastAPI's `/auth/login` uses OAuth2PasswordRequestForm which expects
`application/x-www-form-urlencoded` form data.
**Fix:** Changed to `requests.post(..., data={...})` (form encoding, not JSON).

### 3. File upload fails / fluctuates
**Root cause (a):** MIME type validation rejected valid files — some browsers send
`application/octet-stream` regardless of actual file type.
**Fix:** Primary validation now uses file extension; MIME type is secondary.

**Root cause (b):** `await file.read()` read the entire file before size check,
causing memory spikes and timeouts on large files.
**Fix:** Chunked read (64KB blocks) with early size enforcement.

**Root cause (c):** Streamlit session_state not used — every rerun cleared the
uploaded file state, causing the "upload" UI to flicker/reset.
**Fix:** `upload_resume_id` and `upload_filename` stored in session_state.
Re-clicking "Analyze" reuses the already-uploaded resume instead of re-uploading.

### 4. CORS errors on Vercel / production
**Root cause:** `allow_origins=["*"]` + `allow_credentials=True` is rejected by
all modern browsers (CORS spec disallows this combination).
**Fix:** When `*` is used, `allow_credentials=False`. Auth uses Bearer tokens
in the Authorization header — credentials flag is not needed.
Also added `allow_origin_regex` to automatically allow `*.vercel.app` preview URLs.

### 5. App crashes on startup if DB not ready
**Root cause:** `init_db()` raised on DB connection failure and the exception
propagated, killing the container. This created a restart loop.
**Fix:** Errors in `init_db()` are logged but don't prevent startup.
Real DB errors surface on first request (with a clear 500 error).

### 6. Missing `__init__.py` files causing ImportError
**Root cause:** `app/routers/`, `app/utils/`, `app/services/` had no `__init__.py`.
Python couldn't resolve `from app.routers import auth`.
**Fix:** Added `__init__.py` to all subpackages.

### 7. OPENAI_API_KEY not passed to Celery worker
**Root cause:** `docker-compose.yml` only passed `OPENAI_API_KEY` via `env_file` to
`api` service, but not to `worker`. Worker would fail on all analysis tasks.
**Fix:** `env_file: .env` added to worker service; shared env vars use YAML anchor.

### 8. No Vercel deployment config
**Root cause:** No `vercel.json` or `api/index.py` — deploying to Vercel would fail.
**Fix:** Added `vercel.json` with Python runtime config and `api/index.py` entrypoint.

## Architecture Changes
- `config.py` uses `model_config` (Pydantic v2) instead of inner `Config` class
- All DB fields have defaults — `database_url` and `openai_api_key` are optional strings
- Global exception handler added to `main.py`
- Retry adapter (3 attempts, exponential backoff) on all API calls from frontend
- Docker healthcheck uses curl (now installed in Dockerfile)

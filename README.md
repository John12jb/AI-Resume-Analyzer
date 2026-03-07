# 🧠 AI Resume Analyzer

Production-ready AI-powered resume analysis system using OpenAI embeddings, GPT-4, FastAPI, and Streamlit.

## 🏗 Architecture

```
Frontend (Streamlit)
        ↓
FastAPI Backend (Azure App Service)
        ↓
┌────────────────────────────────────────┐
│  Embedding Service (OpenAI API)        │
│  Similarity Engine (pgvector/numpy)    │
│  Gap Analyzer (GPT-4 prompts)          │
└────────────────────────────────────────┘
        ↓
┌──────────────┐    ┌──────────────────┐
│  PostgreSQL  │    │   Redis Cache    │
│  + pgvector  │    │  (embeddings)    │
└──────────────┘    └──────────────────┘
        ↓
  Azure Blob Storage (resume files)
```

## 📁 Project Structure

```
ai-resume-analyzer/
├── app/
│   ├── main.py              # FastAPI entrypoint
│   ├── config.py            # Settings from .env
│   ├── database.py          # SQLAlchemy setup
│   ├── celery_worker.py     # Async task queue
│   │
│   ├── models/              # SQLAlchemy ORM models
│   │   ├── user.py
│   │   └── resume.py        # Resume, JD, Embeddings, Analysis, Feedback
│   │
│   ├── schemas/             # Pydantic request/response schemas
│   │   └── __init__.py
│   │
│   ├── routers/             # API endpoints
│   │   ├── auth.py          # Register, Login, Profile
│   │   ├── resume.py        # Upload, List, Delete
│   │   └── analysis.py      # Compare, Rank, History, Analytics
│   │
│   ├── services/            # Core business logic
│   │   ├── parser_service.py    # PDF/OCR text extraction
│   │   ├── embedding_service.py # OpenAI embeddings + Redis cache
│   │   ├── similarity_service.py # Cosine similarity + pgvector ranking
│   │   ├── gap_service.py       # GPT-4 skill gap analysis
│   │   └── storage_service.py   # Azure Blob / local file storage
│   │
│   └── utils/
│       └── auth.py          # JWT, bcrypt, FastAPI dependency
│
├── frontend/
│   └── streamlit_app.py     # Full Streamlit UI
│
├── .env.example             # Environment variables template
├── requirements.txt
├── Dockerfile               # Backend container
├── Dockerfile.frontend      # Frontend container
├── docker-compose.yml       # Local dev stack
└── azure-deploy.yml         # GitHub Actions CI/CD
```

## 🚀 Quick Start (Local)

### Option A: Docker Compose (Recommended)

```bash
# 1. Clone and configure
cp .env.example .env
# Edit .env with your OPENAI_API_KEY and SECRET_KEY

# 2. Start everything
docker compose up --build

# Services:
# API:      http://localhost:8000
# Docs:     http://localhost:8000/docs
# Frontend: http://localhost:8501
```

### Option B: Manual Setup

```bash
# 1. Create virtual environment
python -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. Install system deps
# macOS:
brew install tesseract poppler

# Ubuntu/Debian:
sudo apt-get install tesseract-ocr poppler-utils

# 4. Start PostgreSQL and Redis
# (via Docker or locally)

# 5. Configure environment
cp .env.example .env
# Fill in DATABASE_URL, OPENAI_API_KEY, SECRET_KEY

# 6. Start backend
uvicorn app.main:app --reload --port 8000

# 7. Start Celery worker (new terminal)
celery -A app.celery_worker.celery worker --loglevel=info

# 8. Start frontend (new terminal)
cd frontend
streamlit run streamlit_app.py
```

## ☁️ Azure Deployment

### Step 1: Create Azure Resources

```bash
# Resource Group
az group create --name resume-analyzer-rg --location eastus

# PostgreSQL (Flexible Server)
az postgres flexible-server create \
  --resource-group resume-analyzer-rg \
  --name resume-analyzer-db \
  --admin-user pgadmin \
  --admin-password <your-password> \
  --sku-name Standard_D2s_v3

# Enable pgvector extension
az postgres flexible-server parameter set \
  --resource-group resume-analyzer-rg \
  --server-name resume-analyzer-db \
  --name azure.extensions \
  --value vector

# Azure Cache for Redis
az redis create \
  --resource-group resume-analyzer-rg \
  --name resume-analyzer-redis \
  --sku Basic \
  --vm-size c1

# Azure Container Registry
az acr create \
  --resource-group resume-analyzer-rg \
  --name resumeanalyzerregistry \
  --sku Basic

# App Service Plan
az appservice plan create \
  --resource-group resume-analyzer-rg \
  --name resume-analyzer-plan \
  --is-linux \
  --sku P2v3

# API App Service
az webapp create \
  --resource-group resume-analyzer-rg \
  --plan resume-analyzer-plan \
  --name resume-analyzer-api \
  --deployment-container-image-name resumeanalyzerregistry.azurecr.io/resume-analyzer:latest

# Frontend App Service
az webapp create \
  --resource-group resume-analyzer-rg \
  --plan resume-analyzer-plan \
  --name resume-analyzer-ui \
  --deployment-container-image-name resumeanalyzerregistry.azurecr.io/resume-analyzer-frontend:latest
```

### Step 2: Set GitHub Secrets

In your GitHub repo Settings → Secrets:
- `AZURE_CREDENTIALS` - Service principal JSON
- `AZURE_REGISTRY` - ACR name (without .azurecr.io)
- `OPENAI_API_KEY`
- `DATABASE_URL`
- `SECRET_KEY`
- `REDIS_URL`
- `AZURE_STORAGE_CONNECTION_STRING`

### Step 3: Push to main branch

The GitHub Actions workflow (`azure-deploy.yml`) will automatically:
1. Build Docker images
2. Push to Azure Container Registry
3. Deploy to App Service

## 🔑 API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/auth/register` | Create account |
| POST | `/auth/login` | Login, get JWT |
| GET | `/auth/me` | Current user profile |
| POST | `/resumes/upload` | Upload resume file |
| GET | `/resumes` | List your resumes |
| DELETE | `/resumes/{id}` | Delete resume |
| POST | `/jobs` | Save job description |
| GET | `/jobs` | List your JDs |
| **POST** | **`/analysis/compare`** | **Run full analysis** |
| POST | `/analysis/compare/async` | Queue async analysis |
| GET | `/analysis/tasks/{id}` | Poll task status |
| POST | `/analysis/rank` | Rank all resumes vs JD |
| GET | `/analysis/history` | Analysis history |
| GET | `/analysis/results/{id}` | Get specific result |
| POST | `/analysis/feedback` | Rate suggestions |
| GET | `/analysis/analytics/summary` | Dashboard stats |

Interactive docs: `http://localhost:8000/docs`

## 🗄 Database Schema

```sql
users          → id, email, password_hash, full_name
resumes        → id, user_id, filename, file_url, extracted_text
job_descriptions → id, user_id, title, company, text
resume_embeddings → id, resume_id, embedding VECTOR(1536)
jd_embeddings  → id, jd_id, embedding VECTOR(1536)
analysis_results → id, resume_id, jd_id, similarity_score, missing_skills[], suggestions
feedback       → id, analysis_id, rating, comments
analytics      → id, user_id, similarity_score, processing_time_ms
```

## 🔐 Security

- JWT tokens (HS256, 24h expiry)
- bcrypt password hashing
- User data isolation (users can only access their own data)
- File type validation
- File size limits (10MB)
- CORS configuration
- Non-root Docker user

## 📊 How It Works

1. **Upload Resume** → PyPDF2 extracts text; Tesseract OCR for scanned images
2. **Generate Embedding** → OpenAI `text-embedding-3-small` (1536 dims), cached in Redis
3. **Compute Similarity** → Cosine similarity via numpy or pgvector's `<=>` operator
4. **Extract Skills** → GPT-4 parses both texts into skill lists
5. **Find Gaps** → Set difference: JD skills minus resume skills
6. **Generate Suggestions** → GPT-4 structured prompt returns JSON improvement plan
7. **Save & Display** → Stored in PostgreSQL, shown in Streamlit dashboard

## 📈 Scaling

- **Horizontal**: Azure App Service auto-scaling on CPU threshold
- **DB**: pgvector IVFFlat index for fast nearest-neighbor search
- **Caching**: Redis embedding cache (saves ~$0.02/call, returns in <5ms)
- **Async**: Celery workers handle slow analysis jobs in background
- **Workers**: Scale Celery workers independently from API

## 🧪 Testing

```bash
pytest tests/ -v
```

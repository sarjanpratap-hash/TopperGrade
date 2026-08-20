# TopperGrade

**AI-powered exam grading and paper generation for modern educators.**

TopperGrade helps teachers upload answer sheets, extract handwritten answers with OCR, grade with AI against rubrics, generate original question papers from a syllabus, and share results — all from one platform.

**Author:** [Sarjan Pratap,Sandeep tiwari](mailto:sarjanpratap@gmail.com)

---

## Features

| Area | What you get |
|------|----------------|
| **AI grading** | Rubric-aware scoring, feedback, and teacher review before publish |
| **OCR pipeline** | PDF / image answer sheets → structured text for evaluation |
| **Exam paper generator** | Syllabus-driven papers with blueprint, difficulty, and export |
| **Teacher dashboard** | Exams, evaluations, results, analytics, and exports |
| **Student view** | Results, feedback, and performance insights |
| **Subscriptions & admin** | Plans, usage, and admin analytics |
| **Auth** | Email/password + Google OAuth, JWT access & refresh tokens |

---

## Tech stack

| Layer | Stack |
|-------|--------|
| Frontend | Next.js 14, React 18, TypeScript, Tailwind CSS, TanStack Query |
| Backend | FastAPI, SQLAlchemy (async), Pydantic, Celery |
| Data | PostgreSQL 16, Redis |
| Infra | Docker Compose, Nginx |

---

## Project structure

```
TopperGrade/
├── frontend/          # Next.js app (UI, dashboards, landing)
├── backend/           # FastAPI API, services, workers, models
├── docker/            # Dockerfiles & Postgres init
├── nginx/             # Reverse proxy config
├── scripts/           # Backup / SSL helpers
├── docker-compose.yml
└── .env.example
```

---

## Prerequisites

- **Node.js** 20+
- **Python** 3.10+
- **Docker** & Docker Compose (recommended for Postgres + Redis)
- Optional for full OCR / grading: `poppler-utils`, Tesseract, Java (LanguageTool)

---

## Quick start

### 1. Clone and configure

```bash
git clone https://github.com/sarjanpratap-hash/TopperGrade.git
cd TopperGrade
cp .env.example .env
```

Edit `.env` and set at least:

- `SECRET_KEY` — generate with: `python -c "import secrets; print(secrets.token_hex(64))"`
- `POSTGRES_PASSWORD` / `DATABASE_URL`
- `REDIS_URL`
- `ALLOWED_ORIGINS` (e.g. `http://localhost:3000`)
- `NEXT_PUBLIC_API_URL` / `NEXT_PUBLIC_APP_URL` for local frontend

Never commit your `.env` file.

### 2. Start database services

```bash
docker run -d --name tg_postgres \
  -e POSTGRES_USER=toppergrade \
  -e POSTGRES_PASSWORD=your_password \
  -e POSTGRES_DB=toppergrade \
  -p 5433:5432 postgres:16-alpine

docker run -d --name tg_redis -p 6379:6379 redis:7-alpine
```

Point `DATABASE_URL` at Postgres, for example:

```text
postgresql+asyncpg://toppergrade:your_password@localhost:5433/toppergrade
```

### 3. Backend

```bash
cd backend
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

export PYTHONPATH=.
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

- API: http://localhost:8000  
- Swagger: http://localhost:8000/docs  
- Health: http://localhost:8000/health  

### 4. Frontend

```bash
cd frontend
npm install
NEXT_PUBLIC_API_URL=http://localhost:8000 \
NEXT_PUBLIC_APP_URL=http://localhost:3000 \
npm run dev
```

Open http://localhost:3000

---

## Docker Compose (full stack)

> Note: the included `docker-compose.yml` is oriented toward production (replicas + fixed container names). For local work, prefer the Quick start steps above, or adjust Compose so `container_name` and `deploy.replicas` are not both set on the same service.

```bash
cp .env.example .env
# fill secrets, then:
docker compose up --build
```

---

## Environment variables

See [`.env.example`](.env.example) for the full list. Important groups:

| Group | Examples |
|-------|----------|
| App / security | `ENVIRONMENT`, `SECRET_KEY`, `ALLOWED_ORIGINS` |
| Database | `DATABASE_URL`, `POSTGRES_*` |
| Cache / queue | `REDIS_URL`, Celery settings |
| Auth | `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` |
| Email | `RESEND_API_KEY`, SMTP `*` |
| Payments | `RAZORPAY_*` |
| Frontend | `NEXT_PUBLIC_API_URL`, `NEXT_PUBLIC_APP_URL` |

---

## API overview

Base path: `/api/v1`

| Module | Examples |
|--------|----------|
| Auth | `/auth/signup`, `/auth/login`, `/auth/refresh`, `/auth/me` |
| Exams & grading | exams, evaluations, OCR, manual evaluation |
| Papers | AI paper generator routes |
| Teacher / student | dashboards, results, exports |
| Billing | subscriptions, payments |
| Admin | users, analytics |

Interactive docs: **http://localhost:8000/docs**

---

## Scripts

| Script | Purpose |
|--------|---------|
| `scripts/backup.sh` | Database / volume backup helper |
| `scripts/ssl-init.sh` | SSL bootstrap |
| `scripts/ssl-renew.sh` | Certificate renewal |

---

## Development tips

- Keep `ENVIRONMENT=development` locally.
- Frontend talks to the API via `NEXT_PUBLIC_API_URL`.
- Backend creates / migrates tables on startup when connected to Postgres.
- Heavy OCR and ML packages (PaddleOCR, sentence-transformers, etc.) are listed in `backend/requirements.txt` — install only what you need for your machine if a full install is too large.

---

## License

Proprietary — All Rights Reserved.

---

## Contact

**Sarjan Pratap** — [sarjanpratap@gmail.com](mailto:sarjanpratap@gmail.com)

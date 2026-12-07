# TYCIA Foundation Blog & Editorial Platform

Application source code for the **TYCIA Foundation** ([tyciafoundation.org](https://tyciafoundation.org/)) publishing platform. See the root [`README.md`](../README.md) for platform screenshots, role definitions, and full repository documentation.

## Core Architecture

- **Backend (`backend/app/`):** FastAPI + SQLAlchemy (`SQLite` local / `PostgreSQL` production), JWT + Email OTP authentication, 5-role RBAC (`READER`, `AUTHOR`, `CONTENT_TEAM`, `CONTENT_ADMIN`, `CHIEF_ADMIN`), Knowledge Vault fact-checking, 5-pillar Quality Gate, image upload + Drive proxy, and SSR AEO routes (`/post/{slug}`, `/llms.txt`, `/sitemap.xml`, `/robots.txt`).
- **Frontend (`frontend/`):** Separated Public Reader View (`/`) and Role-Scoped Editorial Desk (`/portal`).
- **Tests (`backend/tests/`):** End-to-end `pytest` coverage across auth, RBAC locks, workflow transitions, media security, and AEO output.

## Local Run & Test

```bash
cd backend
pip install -r requirements.txt
python -m uvicorn app.main:app --reload --port 8000
```

```bash
cd backend
pytest tests/test_platform.py -v
```

For environment configuration, copy `backend/.env.example` to `backend/.env` and set your mail provider, database URL, `JWT_SECRET`, and `CORS_ORIGINS`.

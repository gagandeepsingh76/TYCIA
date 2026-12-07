# TYCIA Foundation Blog & Editorial Platform

An economical, end-to-end publishing and editorial governance platform built for **TYCIA Foundation** (`tyciafoundation.org`) using the same zero-cost/free-tier stack proven in the NHAI project (**FastAPI + Neon PostgreSQL + Brevo Transactional Email/OTP + Google Gemini Flash**).

## Key Features
- **4-Role Locked Authentication & Email OTP (Brevo):**
  - `AUTHOR` (Internal Staff / Fellows)
  - `CONTENT_TEAM` (Editorial Reviewers)
  - `CHIEF_ADMIN` (Leadership / Sole Publish Authority)
  - `READER` (Community Readers)
  - Supports **Registration via 6-digit Email OTP**, **Password Login**, **Passwordless Email OTP Login**, and **OTP Password Reset**.
- **5-Pillar Automated AI Pre-Flight Gate:**
  1. **Formatting & Readability** (headings, concise paragraphs, lists/tables, image alt text)
  2. **Language & TYCIA Style** (typos, sentence clarity, official program casing)
  3. **Fact-Checking & Knowledge Vault** (cross-checks against Chief-Admin-verified TYCIA facts + source citations + optional Gemini Flash semantic audit)
  4. **Beneficiary Privacy & Safety Guardrail** (blocks exposed phone numbers, Aadhaar-like IDs, unmasked inmate/minor names, and unconfirmed consent)
  5. **Answer Engine Optimization (AEO)** (40–60 word Direct Answer summary, question headings, structured FAQ pairs)
- **Strict Sequential Workflow & Automatic Emails:**
  `Topic` → `Draft` → `AI Check Gate` → `Content Team Review` → `Chief Admin Approval` → `Live Public Blog` (Brevo emails dispatched & logged at every transition).
- **AEO-Native Public Site:**
  - Interactive public blog + crawler-friendly SSR `/post/{slug}` pages
  - Auto-generated `BlogPosting`, `FAQPage`, `Person`, and `NGO` Schema.org JSON-LD
  - Dynamic `/robots.txt`, `/llms.txt`, and `/sitemap.xml`

---

## Run Locally (Zero Config)
```bash
cd backend
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```
Open `http://localhost:8000` in your browser.

### Demo Accounts (Local SQLite Dev)
Password for all starter accounts: `Tycia@2026`
- **Author:** `author@tyciafoundation.org`
- **Content Team:** `content@tyciafoundation.org`
- **Chief Admin:** `admin@tyciafoundation.org`
- **Reader:** `reader@tyciafoundation.org`

> Copy `backend/.env.example` to `backend/.env` and add your `BREVO_API_KEY`, `BREVO_SENDER_EMAIL`, `DATABASE_URL` (Neon), and optional `GEMINI_API_KEY` to enable live Gmail/Brevo OTP emails and cloud Postgres.

## Run Automated Tests
```bash
cd backend
pytest tests/test_platform.py -v
```

# TYCIA Foundation — Editorial Blog & Publishing Platform

A dedicated content governance and storytelling platform built **for TYCIA Foundation** ([tyciafoundation.org](https://tyciafoundation.org/)) to take field stories from topic assignment through structured quality verification and multi-stage editorial sign-off to public reading and search discovery.

## Platform Preview

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/images/public-reader-view.jpg" alt="TYCIA Public Reader Journal" width="100%" /><br/>
      <sub><strong>Public Reader Journal (<code>/</code>)</strong> — Clean stories, program overview, and domain filters without internal clutter</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/images/editorial-desk-view.jpg" alt="TYCIA Editorial & Content Admin Console" width="100%" /><br/>
      <sub><strong>Editorial Workspace (<code>/portal</code>)</strong> — Role-locked review queues, Knowledge Vault, and Published Blogs management</sub>
    </td>
  </tr>
</table>

---

## What This Platform Is For

- **Grassroots Impact Publishing:** Enables TYCIA teams across *Education*, *Criminal Justice*, *Youth Leadership*, *Livelihoods*, and *Disaster Relief* to publish verified field stories with direct file uploads or Google Drive cover images.
- **Role-Locked Editorial Governance:** Separates public reading (`/`) from internal staff operations (`/portal`) across **5 distinct roles**—ensuring no draft goes live without verified review.
- **Pre-Submission Quality & Privacy Gate:** Checks formatting, TYCIA style, verified facts against the internal Knowledge Vault, beneficiary privacy safety (redacting phone numbers, IDs, or unconsented names), and Answer Engine Optimization (AEO).
- **Search & AI Crawler Readiness (AEO):** Automatically serves `BlogPosting`, `FAQPage`, `Person`, and `NGO` Schema.org JSON-LD alongside `/post/{slug}`, `/llms.txt`, `/sitemap.xml`, and `/robots.txt`.

---

## Editorial Roles & Workflow

| Role | Responsibilities |
| :--- | :--- |
| **`READER`** | Public journal access (`/`), category filtering, and full story reading. Public self-registration is strictly locked to `READER`. |
| **`AUTHOR`** | Picks up assigned topics, drafts stories in Author Studio, uploads cover media, and runs the 5-pillar Quality Check before submitting. |
| **`CONTENT_TEAM`** | Assigns story topics to Authors, audits cleared drafts, requests revisions, or approves stories to Content Admin. |
| **`CONTENT_ADMIN`** | Final editorial sign-off to **Publish Live**, schedule stories, view **Published Blogs** with publish dates, delete published posts, and maintain the Knowledge Vault. |
| **`CHIEF_ADMIN`** | Full publishing rights plus technical governance: adding/promoting staff across all 5 roles, viewing email delivery logs, audit logs, AI scoring telemetry, and AEO/JSON-LD diagnostics. |

```text
Topic Assigned ─▶ Author Draft ─▶ 5-Pillar Quality Check ─▶ Content Team Review ─▶ Content Admin Publish ─▶ Live Journal (/)
```

---

## Quick Start (Local)

```bash
cd platform/backend
pip install -r requirements.txt
python -m uvicorn app.main:app --reload --port 8000
```

- **Public Reader Journal:** `http://localhost:8000/`
- **Editorial Staff Portal:** `http://localhost:8000/portal`
- **Automated Tests:** `cd platform/backend && pytest tests/test_platform.py -v`

> Copy `platform/backend/.env.example` to `platform/backend/.env` to configure database, transactional email/OTP credentials, `JWT_SECRET`, and `CORS_ORIGINS` before production deployment.

---

## Repository Contents

- [`platform/`](platform/) — FastAPI backend, frontend SPA (`HTML/CSS/JS`), Docker/Render deployment config, and E2E test suite
- [`TYCIA_Blog_Platform_POC_Walkthrough.mp4`](TYCIA_Blog_Platform_POC_Walkthrough.mp4) — End-to-end live walkthrough recording across all editorial stages
- [`01_TYCIA_Blog_Platform_Architecture.pdf`](01_TYCIA_Blog_Platform_Architecture.pdf) — System architecture & RBAC blueprint
- [`02_TYCIA_Competitive_Analysis_and_AEO_Strategy.pdf`](02_TYCIA_Competitive_Analysis_and_AEO_Strategy.pdf) — Competitive & AEO strategy report
- [`03_TYCIA_Cost_Breakdown_and_Deployment_Budget.pdf`](03_TYCIA_Cost_Breakdown_and_Deployment_Budget.pdf) — Infrastructure & deployment cost breakdown

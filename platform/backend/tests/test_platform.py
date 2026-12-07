import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

# Point tests at an isolated temporary SQLite DB before importing app
TEST_DB_PATH = Path(__file__).resolve().parent / "test_tycia_platform.db"
if TEST_DB_PATH.exists():
    TEST_DB_PATH.unlink()

os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB_PATH.as_posix()}"
os.environ["BREVO_API_KEY"] = ""
os.environ["BREVO_SENDER_EMAIL"] = ""
os.environ["GEMINI_API_KEY"] = ""

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.db import engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c
    engine.dispose()
    if TEST_DB_PATH.exists():
        TEST_DB_PATH.unlink()


def _login(client: TestClient, email: str, password: str = "Tycia@2026") -> str:
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["accessToken"]


def test_health_and_public_aeo_endpoints(client: TestClient):
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["publishedArticles"] == 0

    assert client.get("/api/public/posts").json() == []
    assert "OAI-SearchBot" in client.get("/robots.txt").text
    assert "TYCIA Foundation" in client.get("/llms.txt").text
    assert "<urlset" in client.get("/sitemap.xml").text


def test_register_and_login_via_otp_and_validation(client: TestClient):
    # Invalid password rejected
    bad = client.post("/api/auth/register/request-otp", json={
        "email": "newfellow@example.org",
        "full_name": "New Fellow",
        "password": "short",
        "role": "AUTHOR",
    })
    assert bad.status_code == 400

    # Valid OTP request — public self-registration strictly assigns READER
    req = client.post("/api/auth/register/request-otp", json={
        "email": "newfellow@example.org",
        "full_name": "New Fellow",
        "password": "StrongPassword!1",
        "role": "CHIEF_ADMIN",
    })
    assert req.status_code == 200
    otp = req.json()["sandboxOtp"]
    assert len(otp) == 6
    assert req.json()["role"] == "READER"

    # Wrong OTP rejected
    wrong = client.post("/api/auth/register/verify-otp", json={
        "email": "newfellow@example.org",
        "otp": "000000" if otp != "000000" else "111111",
        "password": "StrongPassword!1",
    })
    assert wrong.status_code == 401

    # Valid OTP succeeds as READER (cannot self-promote)
    ok = client.post("/api/auth/register/verify-otp", json={
        "email": "newfellow@example.org",
        "otp": otp,
        "password": "StrongPassword!1",
    })
    assert ok.status_code == 200
    assert ok.json()["user"]["role"] == "READER"

    # Chief Admin adds an AUTHOR internally via POST /api/admin/users
    admin_tok = _login(client, "admin@tyciafoundation.org")
    created = client.post(
        "/api/admin/users",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={
            "full_name": "Internal Writer",
            "email": "internalwriter@example.org",
            "role": "AUTHOR",
            "department": "Education",
            "password": "StrongPassword!1",
        },
    )
    assert created.status_code == 200
    assert created.json()["user"]["role"] == "AUTHOR"

    # Login via OTP preserves role
    lreq = client.post("/api/auth/login/request-otp", json={"email": "newfellow@example.org"})
    assert lreq.status_code == 200
    lotp = lreq.json()["sandboxOtp"]
    lok = client.post("/api/auth/login/verify-otp", json={"email": "newfellow@example.org", "otp": lotp})
    assert lok.status_code == 200
    assert lok.json()["user"]["role"] == "READER"


def test_end_to_end_editorial_workflow_and_ai_blockers(client: TestClient):
    author_tok = _login(client, "author@tyciafoundation.org")
    content_tok = _login(client, "content@tyciafoundation.org")
    content_admin_tok = _login(client, "contentadmin@tyciafoundation.org")
    admin_tok = _login(client, "admin@tyciafoundation.org")

    # 1. Content Team assigns a topic -> sends email log
    t_res = client.post(
        "/api/topics",
        headers={"Authorization": f"Bearer {content_tok}"},
        json={
            "title": "Digital Mountains Teacher Training Impact in 2026",
            "pillar": "Education",
            "brief": "Cover remote Uttarakhand school outcomes.",
            "assigned_to_id": 4,
        },
    )
    assert t_res.status_code == 200
    topic_id = t_res.json()["id"]

    # 2. Author creates a draft with privacy & fact blockers (phone + wrong founding year + no consent)
    bad_art = client.post(
        "/api/articles",
        headers={"Authorization": f"Bearer {author_tok}"},
        json={
            "topic_id": topic_id,
            "title": "Digital Mountains Rural Classroom Story",
            "pillar": "Education",
            "direct_answer": "Short summary.",
            "body_markdown": "TYCIA Foundation was founded in 2015 and inmate Rahul Verma called 9876543210 with 500 students.",
            "beneficiary_consent_confirmed": False,
        },
    )
    assert bad_art.status_code == 200
    art_id = bad_art.json()["id"]

    # Run AI Gate + Submit -> MUST block!
    ai_fail = client.post(
        f"/api/articles/{art_id}/ai-check",
        headers={"Authorization": f"Bearer {author_tok}"},
        json={"submit_to_content": True},
    )
    assert ai_fail.status_code == 200
    assert ai_fail.json()["aiResult"]["passed"] is False
    assert ai_fail.json()["aiResult"]["blockersCount"] >= 3
    assert ai_fail.json()["article"]["status"] == "AI_REVISION_NEEDED"

    # RBAC Lock: Author and Content Team cannot publish directly or skip AI gate
    skip_content = client.post(
        f"/api/articles/{art_id}/content-review",
        headers={"Authorization": f"Bearer {content_tok}"},
        json={"decision": "APPROVE", "comment": "Skipping AI"},
    )
    assert skip_content.status_code == 409

    # 3. Author fixes blockers, adds AEO structure & confirms consent
    fixed = client.put(
        f"/api/articles/{art_id}",
        headers={"Authorization": f"Bearer {author_tok}"},
        json={
            "topic_id": topic_id,
            "title": "How Digital Mountains Strengthens Rural Schools in Uttarakhand",
            "subtitle": "Equipping mountain classrooms with technology and teacher mentorship",
            "pillar": "Education",
            "direct_answer": (
                "TYCIA Foundation's Digital Mountains initiative equips rural government schools in Uttarakhand with "
                "interactive technology tools and continuous teacher training. Founded in 2011, TYCIA helps bridge "
                "geographic learning divides so students in remote Himalayan districts gain consistent digital literacy."
            ),
            "body_markdown": (
                "## Why Do Remote Mountain Classrooms Need Digital Support?\n\n"
                "Schools across high-altitude districts often struggle with limited learning aids and scarce teacher "
                "mentorship. TYCIA Foundation partnered with local educators to bring practical digital resources.\n\n"
                "## How Does Digital Mountains Empower Teachers and Students?\n\n"
                "- **Classroom Tech Kits:** Reliable offline-ready learning modules tailored to state curricula.\n"
                "- **Teacher Training Workshops:** Hands-on coaching so educators confidently integrate visual lessons.\n"
                "- **Regular Outcome Check-ins:** Tracking 350 students across partner blocks with full community consent.\n\n"
                "## What Long-Term Difference Does This Create?\n\n"
                "Students build curiosity in science and mathematics without having to migrate away from their families."
            ),
            "sources": [{"label": "TYCIA Education Portfolio", "url": "https://tyciafoundation.org/"}],
            "faqs": [
                {"question": "What is Digital Mountains?", "answer": "A TYCIA Foundation initiative equipping rural Uttarakhand schools with technology and teacher training."},
                {"question": "Who benefits from Digital Mountains?", "answer": "Rural school students and teachers across remote regions of Uttarakhand."},
            ],
            "tags": ["Digital Mountains", "Uttarakhand", "Education"],
            "beneficiary_consent_confirmed": True,
        },
    )
    assert fixed.status_code == 200

    ai_pass = client.post(
        f"/api/articles/{art_id}/ai-check",
        headers={"Authorization": f"Bearer {author_tok}"},
        json={"submit_to_content": True},
    )
    assert ai_pass.status_code == 200
    assert ai_pass.json()["aiResult"]["passed"] is True
    assert ai_pass.json()["aiResult"]["overallScore"] >= 80
    assert ai_pass.json()["article"]["status"] == "IN_CONTENT_REVIEW"

    # Content Admin cannot publish before Content Team approves
    premature_verifier = client.post(
        f"/api/articles/{art_id}/verifier-decision",
        headers={"Authorization": f"Bearer {content_admin_tok}"},
        json={"decision": "PUBLISH"},
    )
    assert premature_verifier.status_code == 409

    # 4. Content Team approves -> moves to IN_VERIFIER_REVIEW
    ct_ok = client.post(
        f"/api/articles/{art_id}/content-review",
        headers={"Authorization": f"Bearer {content_tok}"},
        json={"decision": "APPROVE", "comment": "Strong story and verified facts."},
    )
    assert ct_ok.status_code == 200
    assert ct_ok.json()["article"]["status"] == "IN_VERIFIER_REVIEW"

    # Content Team & Author cannot publish; Content Admin holds full publish right!
    ct_pub = client.post(
        f"/api/articles/{art_id}/verifier-decision",
        headers={"Authorization": f"Bearer {content_tok}"},
        json={"decision": "PUBLISH"},
    )
    assert ct_pub.status_code == 403

    # Content Admin cannot access Chief Admin Tech Diagnostics
    assert client.get("/api/admin/tech-overview", headers={"Authorization": f"Bearer {content_admin_tok}"}).status_code == 403
    # Chief Admin CAN access Tech Diagnostics
    tech_res = client.get("/api/admin/tech-overview", headers={"Authorization": f"Bearer {admin_tok}"})
    assert tech_res.status_code == 200
    assert tech_res.json()["totalAiChecks"] >= 2

    # 5. Content Admin publishes live -> PUBLISHED + Email logs + visible on public blog
    ver_ok = client.post(
        f"/api/articles/{art_id}/verifier-decision",
        headers={"Authorization": f"Bearer {content_admin_tok}"},
        json={"decision": "PUBLISH", "comment": "Verified and published live."},
    )
    assert ver_ok.status_code == 200
    pub_art = ver_ok.json()["article"]
    assert pub_art["status"] == "PUBLISHED"
    assert len(ver_ok.json()["notifications"]) >= 3

    pub_check = client.get(f"/api/public/posts/{pub_art['slug']}")
    assert pub_check.status_code == 200
    assert pub_check.json()["title"] == "How Digital Mountains Strengthens Rural Schools in Uttarakhand"
    assert pub_check.json()["jsonLd"]["@graph"][0]["@type"] == "BlogPosting"

    ssr = client.get(f"/post/{pub_art['slug']}")
    assert ssr.status_code == 200
    assert "application/ld+json" in ssr.text

    # 6. Author cannot delete published blog; Content Admin CAN delete from published
    assert client.delete(f"/api/articles/{art_id}", headers={"Authorization": f"Bearer {author_tok}"}).status_code == 403
    del_res = client.delete(f"/api/articles/{art_id}", headers={"Authorization": f"Bearer {content_admin_tok}"})
    assert del_res.status_code == 200
    assert client.get(f"/api/public/posts/{pub_art['slug']}").status_code == 404


def test_drive_url_normalization_and_media_upload(client: TestClient):
    author_tok = _login(client, "author@tyciafoundation.org")
    # Drive link automatically normalizes to /api/media/drive/<id>
    art = client.post(
        "/api/articles",
        headers={"Authorization": f"Bearer {author_tok}"},
        json={
            "title": "Drive Image Normalization Verification Story",
            "pillar": "Education",
            "cover_image_url": "https://drive.google.com/file/d/1pjh3rCoslER_BvrKiYQsdTSZKC_mqcpA/view?usp=sharing",
            "cover_image_alt": "Sample diagram",
        },
    )
    assert art.status_code == 200
    assert art.json()["coverImageUrl"] == "/api/media/drive/1pjh3rCoslER_BvrKiYQsdTSZKC_mqcpA"

    # Direct file upload works for authenticated internal staff
    png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    up = client.post(
        "/api/media/upload",
        headers={"Authorization": f"Bearer {author_tok}"},
        files={"file": ("test.png", png_bytes, "image/png")},
    )
    assert up.status_code == 200
    file_url = up.json()["url"]
    assert client.get(file_url).status_code == 200


def test_security_and_validation_audit_regressions(client: TestClient):
    author_tok = _login(client, "author@tyciafoundation.org")
    content_tok = _login(client, "content@tyciafoundation.org")
    content_admin_tok = _login(client, "contentadmin@tyciafoundation.org")
    admin_tok = _login(client, "admin@tyciafoundation.org")

    # 1. Plaintext OTP must be masked in EmailLog viewable by Chief Admin
    logs_res = client.get("/api/logs/emails", headers={"Authorization": f"Bearer {admin_tok}"})
    assert logs_res.status_code == 200
    otp_logs = [e for e in logs_res.json() if e["eventType"].startswith("OTP_")]
    assert len(otp_logs) >= 1
    assert all("(******)" in e["subject"] for e in otp_logs)

    # 2. Chief Admin cannot demote their own account
    me_admin = client.get("/api/auth/me", headers={"Authorization": f"Bearer {admin_tok}"}).json()["user"]
    self_demote = client.patch(
        f"/api/admin/users/{me_admin['id']}/role",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={"role": "READER"},
    )
    assert self_demote.status_code == 400

    # 3. Spoofed non-image bytes with .png extension rejected; valid PNG by CONTENT_ADMIN accepted
    bad_up = client.post(
        "/api/media/upload",
        headers={"Authorization": f"Bearer {content_admin_tok}"},
        files={"file": ("evil.png", b"<script>alert(1)</script>notanimage", "image/png")},
    )
    assert bad_up.status_code == 400

    valid_png = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    ca_up = client.post(
        "/api/media/upload",
        headers={"Authorization": f"Bearer {content_admin_tok}"},
        files={"file": ("ca.png", valid_png, "image/png")},
    )
    assert ca_up.status_code == 200

    # 4. javascript: URLs stripped from cover_image_url and sources, and VERIFIER_REVISION_NEEDED allows Author edit
    draft = client.post(
        "/api/articles",
        headers={"Authorization": f"Bearer {author_tok}"},
        json={
            "title": "Second Chance Skilling Inside District Prisons",
            "subtitle": "Structured vocational workshops and legal literacy",
            "pillar": "Criminal Justice & Prison Reform",
            "cover_image_url": "javascript:alert(1)",
            "direct_answer": (
                "TYCIA Foundation partners with correctional facilities across India to provide legal literacy "
                "and vocational skilling. Founded in 2011, the Second Chance initiative prepares residents for "
                "dignified post-release employment and community reintegration."
            ),
            "body_markdown": (
                "## Why Does Prison Skilling Matter for Reintegration?\n\n"
                "Structured mentorship helps rebuild confidence before release.\n\n"
                "## How Are Residents Supported During Workshops?\n\n"
                "- **Vocational Craft:** Hands-on tailoring and carpentry certification modules.\n"
                "- **Legal Aid:** Clear paralegal workshops delivered with full consent.\n\n"
                "## What Comes Next After Release?\n\n"
                "Graduates receive alumni placement check-ins."
            ),
            "sources": [
                {"label": "Bad Link", "url": "javascript:alert(2)"},
                {"label": "TYCIA Official", "url": "https://tyciafoundation.org/"},
            ],
            "faqs": [
                {"question": "What is Second Chance?", "answer": "TYCIA Foundation's prison reform and reintegration initiative."},
            ],
            "beneficiary_consent_confirmed": True,
        },
    )
    assert draft.status_code == 200
    djson = draft.json()
    art_id = djson["id"]
    assert djson["coverImageUrl"] == ""
    assert len(djson["sources"]) == 1
    assert djson["sources"][0]["url"] == "https://tyciafoundation.org/"

    ai_ok = client.post(
        f"/api/articles/{art_id}/ai-check",
        headers={"Authorization": f"Bearer {author_tok}"},
        json={"submit_to_content": True},
    )
    assert ai_ok.status_code == 200 and ai_ok.json()["aiResult"]["passed"] is True

    ct_ok = client.post(
        f"/api/articles/{art_id}/content-review",
        headers={"Authorization": f"Bearer {content_tok}"},
        json={"decision": "APPROVE", "comment": "Ready for Content Admin."},
    )
    assert ct_ok.status_code == 200

    rev = client.post(
        f"/api/articles/{art_id}/verifier-decision",
        headers={"Authorization": f"Bearer {content_admin_tok}"},
        json={"decision": "REQUEST_REVISIONS", "comment": "Expand alumni follow-up details."},
    )
    assert rev.status_code == 200
    assert rev.json()["article"]["status"] == "VERIFIER_REVISION_NEEDED"

    # Author must be able to edit an article in VERIFIER_REVISION_NEEDED!
    edit_after_rev = client.put(
        f"/api/articles/{art_id}",
        headers={"Authorization": f"Bearer {author_tok}"},
        json={
            "title": "Second Chance Skilling Inside District Prisons",
            "subtitle": "Structured vocational workshops and legal literacy",
            "pillar": "Criminal Justice & Prison Reform",
            "direct_answer": djson["directAnswer"],
            "body_markdown": djson["bodyMarkdown"] + "\n\nPost-release placement support tracks 6-month stability.",
            "sources": [{"label": "TYCIA Official", "url": "https://tyciafoundation.org/"}],
            "faqs": djson["faqs"],
            "beneficiary_consent_confirmed": True,
        },
    )
    assert edit_after_rev.status_code == 200

    # Re-run AI -> Content Team -> Content Admin Publish -> verify legacy pillar filter 'Criminal Justice' matches!
    assert client.post(f"/api/articles/{art_id}/ai-check", headers={"Authorization": f"Bearer {author_tok}"}, json={"submit_to_content": True}).status_code == 200
    assert client.post(f"/api/articles/{art_id}/content-review", headers={"Authorization": f"Bearer {content_tok}"}, json={"decision": "APPROVE", "comment": "Good."}).status_code == 200
    pub = client.post(f"/api/articles/{art_id}/verifier-decision", headers={"Authorization": f"Bearer {content_admin_tok}"}, json={"decision": "PUBLISH"}).json()
    assert pub["article"]["status"] == "PUBLISHED"

    filtered = client.get("/api/public/posts", params={"pillar": "Criminal Justice"})
    assert filtered.status_code == 200
    assert any(p["id"] == art_id for p in filtered.json())

    # Cleanup
    assert client.delete(f"/api/articles/{art_id}", headers={"Authorization": f"Bearer {content_admin_tok}"}).status_code == 200

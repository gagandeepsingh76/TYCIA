import html as html_lib
import os
import re
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
import secrets
from typing import Any, Dict, List, Optional

import httpx
from fastapi import Depends, FastAPI, File, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .aeo import (
    build_article_json_ld,
    build_llms_txt,
    build_robots_txt,
    build_sitemap_xml,
    json_ld_pretty,
)
from .ai_checker import run_ai_check_gate
from .auth import (
    ROLE_LABELS,
    VALID_ROLES,
    build_otp_email_html,
    create_access_token,
    dispatch_workflow_email,
    generate_otp,
    get_optional_user,
    hash_otp,
    hash_password,
    require_roles,
    send_brevo_email,
    serialize_user,
    verify_password,
)
from .db import DATABASE_URL, SessionLocal, get_db, run_idempotent_migrations
from .models import (
    AiCheckReport,
    Article,
    AuditLog,
    EmailLog,
    KnowledgeFact,
    OtpToken,
    ReviewComment,
    Topic,
    User,
)
from .seed import seed_initial_data

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
VALID_PILLARS = {
    "Education",
    "Criminal Justice",
    "Criminal Justice & Prison Reform",
    "Youth Leadership",
    "Youth Leadership & Livelihoods",
    "Livelihoods",
    "Disaster Relief",
    "Disaster Relief & Health",
}

FRONTEND_DIR = Path(__file__).resolve().parent.parent.parent / "frontend"
UPLOAD_DIR = Path(__file__).resolve().parent.parent / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

DRIVE_FILE_RE = re.compile(
    r"(?:drive\.google\.com/(?:file/d/|open\?id=|uc\?(?:[^#]*&)?id=|thumbnail\?id=)|lh3\.googleusercontent\.com/d/)([A-Za-z0-9_-]{10,})"
)


PILLAR_FILTER_ALIASES = {
    "Criminal Justice": {"Criminal Justice", "Criminal Justice & Prison Reform"},
    "Youth Leadership": {"Youth Leadership", "Youth Leadership & Livelihoods"},
    "Livelihoods": {"Livelihoods", "Youth Leadership & Livelihoods"},
    "Disaster Relief": {"Disaster Relief", "Disaster Relief & Health"},
}

def _is_safe_http_url(url: str) -> bool:
    clean = (url or "").strip().lower()
    return clean.startswith("https://") or clean.startswith("http://")


def _has_valid_image_magic(data: bytes, ext: str) -> bool:
    if len(data) < 12:
        return False
    if ext == ".png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if ext in {".jpg", ".jpeg"}:
        return data.startswith(b"\xff\xd8\xff")
    if ext == ".gif":
        return data.startswith((b"GIF87a", b"GIF89a"))
    if ext == ".webp":
        return data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return False


def normalize_cover_image_url(url: str) -> str:
    clean = (url or "").strip()
    if not clean:
        return ""
    m = DRIVE_FILE_RE.search(clean)
    if m:
        return f"/api/media/drive/{m.group(1)}"
    if clean.startswith("/api/media/") or _is_safe_http_url(clean):
        return clean
    return ""


@asynccontextmanager
async def lifespan(app: FastAPI):
    run_idempotent_migrations()
    db = SessionLocal()
    try:
        seed_initial_data(db)
    finally:
        db.close()
    yield


app = FastAPI(
    title="TYCIA Foundation Blog & Editorial Platform API",
    version="1.0.0",
    description="Role-locked editorial workflow with Email OTP, 5-pillar quality verification gate, Knowledge Vault, and public publishing.",
    lifespan=lifespan,
)

cors_origins = [o.strip() for o in (os.getenv("CORS_ORIGINS") or "*").split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins if cors_origins != ["*"] else ["*"],
    allow_credentials=bool(cors_origins != ["*"]),
    allow_methods=["*"],
    allow_headers=["*"],
)


def _base_url() -> str:
    return (os.getenv("PUBLIC_BASE_URL") or "http://localhost:8000").strip().rstrip("/")


def _slugify(title: str, db: Session, exclude_id: Optional[int] = None) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", (title or "").lower()).strip("-")[:180] or "tycia-story"
    candidate = base
    n = 2
    while True:
        q = db.query(Article).filter(Article.slug == candidate)
        if exclude_id:
            q = q.filter(Article.id != exclude_id)
        if not q.first():
            return candidate
        candidate = f"{base}-{n}"
        n += 1


def _reading_time(markdown: str) -> int:
    words = len(re.findall(r"\b\w+\b", markdown or ""))
    return max(1, round(words / 180))


def _record_audit(
    db: Session,
    *,
    article_id: Optional[int],
    actor: Optional[User],
    action: str,
    from_status: str = "",
    to_status: str = "",
    details: str = "",
) -> None:
    db.add(AuditLog(
        article_id=article_id,
        actor_id=actor.id if actor else None,
        actor_email=actor.email if actor else "system@tyciafoundation.org",
        actor_role=actor.role if actor else "SYSTEM",
        action=action,
        from_status=from_status,
        to_status=to_status,
        details=details,
    ))


def _serialize_article(art: Article, db: Session, include_details: bool = False) -> Dict[str, Any]:
    author = db.query(User).filter(User.id == art.author_id).first()
    content_rev = db.query(User).filter(User.id == art.content_reviewer_id).first() if art.content_reviewer_id else None
    admin_rev = db.query(User).filter(User.id == art.chief_admin_id).first() if art.chief_admin_id else None
    data: Dict[str, Any] = {
        "id": art.id,
        "slug": art.slug,
        "topicId": art.topic_id,
        "title": art.title,
        "subtitle": art.subtitle or "",
        "pillar": art.pillar,
        "directAnswer": art.direct_answer or "",
        "bodyMarkdown": art.body_markdown or "",
        "coverImageUrl": normalize_cover_image_url(art.cover_image_url or ""),
        "rawCoverImageUrl": art.cover_image_url or "",
        "coverImageAlt": art.cover_image_alt or "",
        "sources": art.sources_json or [],
        "faqs": art.faqs_json or [],
        "impactTable": art.impact_table_json or [],
        "tags": art.tags_json or [],
        "beneficiaryConsentConfirmed": bool(art.beneficiary_consent_confirmed),
        "status": art.status,
        "latestAiScore": art.latest_ai_score or 0,
        "latestAiPassed": bool(art.latest_ai_passed),
        "scheduledFor": art.scheduled_for or "",
        "readingTimeMin": art.reading_time_min or 3,
        "author": {
            "id": author.id,
            "fullName": author.full_name,
            "email": author.email,
            "department": author.department,
        } if author else None,
        "contentReviewer": content_rev.full_name if content_rev else "",
        "chiefAdmin": admin_rev.full_name if admin_rev else "",
        "publishedAt": art.published_at.isoformat() if art.published_at else "",
        "updatedAt": art.updated_at.isoformat() if art.updated_at else "",
        "createdAt": art.created_at.isoformat() if art.created_at else "",
    }
    if include_details:
        latest_report = (
            db.query(AiCheckReport)
            .filter(AiCheckReport.article_id == art.id)
            .order_by(AiCheckReport.id.desc())
            .first()
        )
        comments = (
            db.query(ReviewComment)
            .filter(ReviewComment.article_id == art.id)
            .order_by(ReviewComment.id.desc())
            .all()
        )
        audits = (
            db.query(AuditLog)
            .filter(AuditLog.article_id == art.id)
            .order_by(AuditLog.id.desc())
            .limit(20)
            .all()
        )
        emails = (
            db.query(EmailLog)
            .filter(EmailLog.article_id == art.id)
            .order_by(EmailLog.id.desc())
            .limit(20)
            .all()
        )
        data["aiReport"] = {
            "id": latest_report.id,
            "overallScore": latest_report.overall_score,
            "passed": latest_report.passed,
            "blockersCount": latest_report.blockers_count,
            "warningsCount": latest_report.warnings_count,
            "engineUsed": latest_report.engine_used,
            "formatting": latest_report.formatting_json,
            "language": latest_report.language_json,
            "factCheck": latest_report.fact_check_json,
            "privacy": latest_report.privacy_json,
            "aeo": latest_report.aeo_json,
            "summary": latest_report.summary,
            "createdAt": latest_report.created_at.isoformat() if latest_report.created_at else "",
        } if latest_report else None
        data["comments"] = [
            {
                "id": c.id,
                "stage": c.stage,
                "decision": c.decision,
                "comment": c.comment,
                "reviewerName": (db.query(User).filter(User.id == c.reviewer_id).first() or User(full_name="Reviewer")).full_name,
                "createdAt": c.created_at.isoformat() if c.created_at else "",
            }
            for c in comments
        ]
        data["auditLogs"] = [
            {
                "id": a.id,
                "actorEmail": a.actor_email,
                "actorRole": a.actor_role,
                "action": a.action,
                "fromStatus": a.from_status,
                "toStatus": a.to_status,
                "details": a.details,
                "createdAt": a.created_at.isoformat() if a.created_at else "",
            }
            for a in audits
        ]
        data["emailLogs"] = [
            {
                "id": e.id,
                "eventType": e.event_type,
                "recipientEmail": e.recipient_email,
                "recipientRole": e.recipient_role,
                "subject": e.subject,
                "deliveryStatus": e.delivery_status,
                "provider": e.provider,
                "createdAt": e.created_at.isoformat() if e.created_at else "",
            }
            for e in emails
        ]
    return data


# ==================== SCHEMAS ====================
class RegisterOtpRequest(BaseModel):
    email: str
    full_name: str
    password: str
    department: str = "Community"


class AdminCreateUserPayload(BaseModel):
    full_name: str
    email: str
    role: str
    department: str = "Editorial"
    password: str


class RegisterOtpVerify(BaseModel):
    email: str
    otp: str
    password: str


class PasswordLoginPayload(BaseModel):
    email: str
    password: str


class LoginOtpRequest(BaseModel):
    email: str


class LoginOtpVerify(BaseModel):
    email: str
    otp: str


class ForgotPasswordOtpRequest(BaseModel):
    email: str


class ForgotPasswordResetPayload(BaseModel):
    email: str
    otp: str
    new_password: str


class RoleUpdatePayload(BaseModel):
    role: str


class TopicCreatePayload(BaseModel):
    title: str
    pillar: str
    brief: str = ""
    target_keywords: str = ""
    due_date: str = ""
    assigned_to_id: Optional[int] = None


class SourceItem(BaseModel):
    label: str
    url: str


class FaqItem(BaseModel):
    question: str
    answer: str


class ImpactRow(BaseModel):
    program: str
    metric: str
    value: str


class ArticleUpsertPayload(BaseModel):
    topic_id: Optional[int] = None
    title: str
    subtitle: str = ""
    pillar: str
    direct_answer: str = ""
    body_markdown: str = ""
    cover_image_url: str = ""
    cover_image_alt: str = ""
    sources: List[SourceItem] = Field(default_factory=list)
    faqs: List[FaqItem] = Field(default_factory=list)
    impact_table: List[ImpactRow] = Field(default_factory=list)
    tags: List[str] = Field(default_factory=list)
    beneficiary_consent_confirmed: bool = False


class AiCheckTriggerPayload(BaseModel):
    submit_to_content: bool = False


class ContentReviewPayload(BaseModel):
    decision: str  # APPROVE | REQUEST_REVISIONS
    comment: str = ""


class AdminDecisionPayload(BaseModel):
    decision: str  # PUBLISH | SCHEDULE | REQUEST_REVISIONS
    comment: str = ""
    scheduled_for: str = ""


class VaultFactPayload(BaseModel):
    program_name: str
    pillar: str
    fact_key: str
    verified_value: str
    source_reference: str = "TYCIA Foundation Official Records"


# ==================== HEALTH ====================
@app.get("/api/health")
def health(db: Session = Depends(get_db)):
    pub_count = db.query(Article).filter(Article.status == "PUBLISHED").count()
    return {
        "status": "ok",
        "service": "TYCIA Foundation Blog Platform",
        "database": "postgresql" if "postgresql" in DATABASE_URL else "sqlite",
        "emailConfigured": bool((os.getenv("BREVO_API_KEY") or "").strip() and (os.getenv("BREVO_SENDER_EMAIL") or "").strip()),
        "aiEnhancementConfigured": bool((os.getenv("GEMINI_API_KEY") or "").strip()),
        "publishedArticles": pub_count,
    }


# ==================== AUTHENTICATION & BREVO EMAIL OTP ====================
async def _issue_otp(
    db: Session,
    *,
    email: str,
    full_name: str,
    role: str,
    department: str,
    auth_mode: str,
) -> dict:
    # 30-second rate limit per email + mode
    recent = (
        db.query(OtpToken)
        .filter(OtpToken.email == email, OtpToken.auth_mode == auth_mode, OtpToken.used == False)
        .order_by(OtpToken.id.desc())
        .first()
    )
    if recent and recent.created_at:
        created = recent.created_at if recent.created_at.tzinfo else recent.created_at.replace(tzinfo=timezone.utc)
        elapsed = (datetime.now(timezone.utc) - created).total_seconds()
        if elapsed < 30:
            wait = max(1, int(30 - elapsed))
            raise HTTPException(status_code=429, detail=f"Please wait {wait}s before requesting another OTP.")

    otp = generate_otp()
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=10)
    db.query(OtpToken).filter(OtpToken.email == email, OtpToken.used == False).update({"used": True})
    db.add(OtpToken(
        email=email,
        auth_mode=auth_mode,
        requested_name=full_name,
        requested_role=role,
        requested_department=department,
        otp_hash=hash_otp(email, otp),
        attempts=0,
        used=False,
        expires_at=expires_at,
    ))
    db.commit()

    html = build_otp_email_html(otp=otp, role=role, recipient_name=full_name, mode=auth_mode)
    if auth_mode == "register":
        subject = f"TYCIA Blog Platform — Registration OTP ({otp})"
    elif auth_mode == "reset":
        subject = f"TYCIA Blog Platform — Password Reset OTP ({otp})"
    else:
        subject = f"TYCIA Blog Platform — Login OTP ({otp})"

    delivery = await send_brevo_email(to_email=email, to_name=full_name, subject=subject, html_content=html)
    delivery_status = (
        "SENT"
        if delivery.get("sent")
        else "FAILED"
        if delivery.get("provider") == "brevo_error"
        else "LOGGED_SANDBOX"
    )
    masked_subject = re.sub(r"\(\d{6}\)", "(******)", subject)
    db.add(EmailLog(
        article_id=None,
        event_type=f"OTP_{auth_mode.upper()}",
        recipient_email=email,
        recipient_role=role,
        subject=masked_subject,
        provider=str(delivery.get("provider") or "brevo_sandbox"),
        delivery_status=delivery_status,
        message_id=str(delivery.get("messageId") or ""),
        preview_text=(str(delivery.get("reason") or "") or f"6-digit {auth_mode} OTP issued (valid 10 mins).").strip()[:400],
    ))
    db.commit()

    if delivery.get("sent"):
        return {
            "status": "sent",
            "provider": "brevo",
            "mode": auth_mode,
            "email": email,
            "role": role,
            "roleLabel": ROLE_LABELS.get(role, role),
            "expiresInMinutes": 10,
            "cooldownSeconds": 30,
            "message": f"6-digit verification OTP sent to {email}. Check your inbox (and spam folder).",
        }

    if delivery.get("provider") == "brevo_error":
        raise HTTPException(
            status_code=502,
            detail=f"Could not deliver OTP email to {email}. Please verify the email address and try again.",
        )

    return {
        "status": "sandbox",
        "provider": str(delivery.get("provider") or "brevo_sandbox"),
        "mode": auth_mode,
        "email": email,
        "role": role,
        "roleLabel": ROLE_LABELS.get(role, role),
        "sandboxOtp": otp,
        "expiresInMinutes": 10,
        "cooldownSeconds": 30,
        "message": "Email service is in local test mode — use the verification code shown below.",
    }


def _validate_otp_row(db: Session, email: str, otp: str, auth_mode: str) -> OtpToken:
    if len(otp) != 6 or not otp.isdigit():
        raise HTTPException(status_code=400, detail="Enter the 6-digit numeric OTP.")
    token_row = (
        db.query(OtpToken)
        .filter(OtpToken.email == email, OtpToken.used == False, OtpToken.auth_mode == auth_mode)
        .order_by(OtpToken.id.desc())
        .first()
    )
    if not token_row:
        raise HTTPException(status_code=400, detail=f"No active {auth_mode} OTP found. Please request a fresh OTP.")

    now = datetime.now(timezone.utc)
    exp = token_row.expires_at if token_row.expires_at.tzinfo else token_row.expires_at.replace(tzinfo=timezone.utc)
    if now > exp:
        token_row.used = True
        db.commit()
        raise HTTPException(status_code=400, detail="OTP has expired (10 min limit). Request a new OTP.")

    if token_row.attempts >= 5:
        token_row.used = True
        db.commit()
        raise HTTPException(status_code=429, detail="Too many failed OTP attempts. Request a new OTP.")

    if token_row.otp_hash != hash_otp(email, otp):
        token_row.attempts += 1
        db.commit()
        raise HTTPException(status_code=401, detail="Invalid 6-digit OTP. Please check and retry.")

    return token_row


@app.post("/api/auth/register/request-otp")
async def register_request_otp(payload: RegisterOtpRequest, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    if not EMAIL_RE.match(email):
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(status_code=409, detail="This email is already registered. Please switch to Log In.")

    full_name = payload.full_name.strip()
    if len(full_name) < 2:
        raise HTTPException(status_code=400, detail="Full name must be at least 2 characters.")

    password = payload.password or ""
    if len(password) < 8 or len(password) > 128:
        raise HTTPException(status_code=400, detail="Password must be between 8 and 128 characters.")

    # Public self-registration strictly creates READER accounts; editorial roles are assigned internally by Chief Admin.
    return await _issue_otp(
        db,
        email=email,
        full_name=full_name,
        role="READER",
        department=(payload.department or "Community").strip() or "Community",
        auth_mode="register",
    )


@app.post("/api/auth/register/verify-otp")
def register_verify_otp(payload: RegisterOtpVerify, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    if not EMAIL_RE.match(email):
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")
    if len(payload.password or "") < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters.")
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(status_code=409, detail="Account already exists. Please Log In.")

    token_row = _validate_otp_row(db, email, (payload.otp or "").strip(), "register")
    now = datetime.now(timezone.utc)
    token_row.used = True
    user = User(
        email=email,
        full_name=token_row.requested_name or email.split("@")[0].title(),
        role="READER",
        department=token_row.requested_department or "Community",
        password_hash=hash_password(payload.password),
        is_verified=True,
        last_login_at=now,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return {
        "accessToken": create_access_token(user),
        "tokenType": "bearer",
        "user": serialize_user(user),
    }


@app.post("/api/auth/login")
def login_with_password(payload: PasswordLoginPayload, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    if not EMAIL_RE.match(email):
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")
    user = db.query(User).filter(User.email == email).first()
    if not user:
        raise HTTPException(status_code=404, detail="No account found for this email. Please Register with OTP first.")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="This account has been deactivated by Chief Admin.")
    if not verify_password(payload.password or "", user.password_hash):
        raise HTTPException(status_code=401, detail="Incorrect password. Retry or sign in using Email OTP.")

    user.last_login_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(user)
    return {
        "accessToken": create_access_token(user),
        "tokenType": "bearer",
        "user": serialize_user(user),
    }


@app.post("/api/auth/login/request-otp")
async def login_request_otp(payload: LoginOtpRequest, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    if not EMAIL_RE.match(email):
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")
    user = db.query(User).filter(User.email == email).first()
    if not user:
        raise HTTPException(status_code=404, detail="No account found for this email. Please Register first.")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="This account has been deactivated by Chief Admin.")
    return await _issue_otp(
        db,
        email=email,
        full_name=user.full_name,
        role=user.role,
        department=user.department,
        auth_mode="login",
    )


@app.post("/api/auth/login/verify-otp")
def login_verify_otp(payload: LoginOtpVerify, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    if not EMAIL_RE.match(email):
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")
    token_row = _validate_otp_row(db, email, (payload.otp or "").strip(), "login")
    user = db.query(User).filter(User.email == email).first()
    if not user:
        raise HTTPException(status_code=404, detail="Account not found.")
    token_row.used = True
    user.is_verified = True
    user.last_login_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(user)
    return {
        "accessToken": create_access_token(user),
        "tokenType": "bearer",
        "user": serialize_user(user),
    }


@app.post("/api/auth/forgot-password/request-otp")
async def forgot_password_request_otp(payload: ForgotPasswordOtpRequest, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    if not EMAIL_RE.match(email):
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")
    user = db.query(User).filter(User.email == email).first()
    if not user:
        raise HTTPException(status_code=404, detail="No account found for this email.")
    return await _issue_otp(
        db,
        email=email,
        full_name=user.full_name,
        role=user.role,
        department=user.department,
        auth_mode="reset",
    )


@app.post("/api/auth/forgot-password/reset")
def forgot_password_reset(payload: ForgotPasswordResetPayload, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    if len(payload.new_password or "") < 8 or len(payload.new_password or "") > 128:
        raise HTTPException(status_code=400, detail="New password must be 8–128 characters.")
    token_row = _validate_otp_row(db, email, (payload.otp or "").strip(), "reset")
    user = db.query(User).filter(User.email == email).first()
    if not user:
        raise HTTPException(status_code=404, detail="Account not found.")
    token_row.used = True
    user.password_hash = hash_password(payload.new_password)
    user.is_verified = True
    user.last_login_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(user)
    return {
        "accessToken": create_access_token(user),
        "tokenType": "bearer",
        "user": serialize_user(user),
        "message": "Password reset successfully.",
    }


@app.get("/api/auth/me")
def get_me(user: Optional[User] = Depends(get_optional_user)):
    if not user:
        return {"authenticated": False, "user": None}
    return {"authenticated": True, "user": serialize_user(user)}


# ==================== TOPICS & ASSIGNMENTS ====================
@app.get("/api/topics")
def list_topics(
    user: User = Depends(require_roles({"AUTHOR", "CONTENT_TEAM", "CONTENT_ADMIN", "CONTENT_VERIFIER", "CHIEF_ADMIN"})),
    db: Session = Depends(get_db),
):
    topics = db.query(Topic).order_by(Topic.id.desc()).all()
    out = []
    for t in topics:
        assignee = db.query(User).filter(User.id == t.assigned_to_id).first() if t.assigned_to_id else None
        out.append({
            "id": t.id,
            "title": t.title,
            "pillar": t.pillar,
            "brief": t.brief,
            "targetKeywords": t.target_keywords,
            "dueDate": t.due_date,
            "status": t.status,
            "assignedTo": {"id": assignee.id, "fullName": assignee.full_name, "email": assignee.email} if assignee else None,
            "createdAt": t.created_at.isoformat() if t.created_at else "",
        })
    return out


@app.post("/api/topics")
async def create_topic(
    payload: TopicCreatePayload,
    user: User = Depends(require_roles({"CONTENT_TEAM", "CONTENT_ADMIN", "CONTENT_VERIFIER", "CHIEF_ADMIN"})),
    db: Session = Depends(get_db),
):
    title = payload.title.strip()
    if len(title) < 8:
        raise HTTPException(status_code=400, detail="Topic title must be at least 8 characters.")
    if payload.pillar not in VALID_PILLARS:
        raise HTTPException(status_code=400, detail=f"Choose a valid TYCIA pillar: {', '.join(sorted(VALID_PILLARS))}")

    assignee = None
    if payload.assigned_to_id:
        assignee = db.query(User).filter(User.id == payload.assigned_to_id).first()
        if not assignee:
            raise HTTPException(status_code=404, detail="Assigned author not found.")

    topic = Topic(
        title=title,
        pillar=payload.pillar,
        brief=payload.brief.strip(),
        target_keywords=payload.target_keywords.strip(),
        due_date=payload.due_date.strip(),
        assigned_to_id=assignee.id if assignee else None,
        created_by_id=user.id,
        status="OPEN",
    )
    db.add(topic)
    db.flush()

    email_result = None
    if assignee:
        email_result = await dispatch_workflow_email(
            db,
            article_id=None,
            event_type="TOPIC_ASSIGNED",
            recipient_email=assignee.email,
            recipient_name=assignee.full_name,
            recipient_role=assignee.role,
            subject=f"[New Topic Assigned] {title}",
            headline=f"New Story Topic Assigned: {title}",
            badge_text=f"Topic · {payload.pillar}",
            badge_color="#1E293B",
            summary_html=(
                f"<strong>Assigned by:</strong> {html_lib.escape(user.full_name)}<br/>"
                f"<strong>Pillar:</strong> {html_lib.escape(payload.pillar)}<br/>"
                f"<strong>Due Date:</strong> {html_lib.escape(payload.due_date or 'Flexible')}<br/>"
                f"<strong>Editorial Brief:</strong> {html_lib.escape(payload.brief or 'Write an AEO-ready field story.')}"
            ),
            cta_label="Open Author Studio",
            cta_url=f"{_base_url()}/portal",
            preview_text=f"Topic assigned to {assignee.full_name}: {title}",
        )
    db.commit()
    db.refresh(topic)
    return {"id": topic.id, "title": topic.title, "emailNotification": email_result}


@app.get("/api/authors")
def list_authors(
    user: User = Depends(require_roles({"CONTENT_TEAM", "CONTENT_ADMIN", "CONTENT_VERIFIER", "CHIEF_ADMIN"})),
    db: Session = Depends(get_db),
):
    authors = db.query(User).filter(
        User.role.in_(["AUTHOR", "CONTENT_TEAM", "CONTENT_ADMIN", "CONTENT_VERIFIER", "CHIEF_ADMIN"]),
        User.is_active == True,
    ).all()
    return [{"id": a.id, "fullName": a.full_name, "email": a.email, "role": a.role} for a in authors]


# ==================== EDITORIAL ARTICLES & LOCKED WORKFLOW ====================
@app.get("/api/articles")
def list_articles(
    status: Optional[str] = Query(default=None),
    user: User = Depends(require_roles({"AUTHOR", "CONTENT_TEAM", "CONTENT_ADMIN", "CONTENT_VERIFIER", "CHIEF_ADMIN"})),
    db: Session = Depends(get_db),
):
    q = db.query(Article)
    if user.role == "AUTHOR":
        q = q.filter(Article.author_id == user.id)
    if status:
        q = q.filter(Article.status == status.strip().upper())
    articles = q.order_by(Article.updated_at.desc(), Article.id.desc()).all()
    return [_serialize_article(a, db) for a in articles]


@app.get("/api/articles/{article_id}")
def get_article_detail(
    article_id: int,
    user: User = Depends(require_roles({"AUTHOR", "CONTENT_TEAM", "CONTENT_ADMIN", "CONTENT_VERIFIER", "CHIEF_ADMIN"})),
    db: Session = Depends(get_db),
):
    art = db.query(Article).filter(Article.id == article_id).first()
    if not art:
        raise HTTPException(status_code=404, detail="Article not found.")
    if user.role == "AUTHOR" and art.author_id != user.id:
        raise HTTPException(status_code=403, detail="Authors can only inspect their own drafts.")
    return _serialize_article(art, db, include_details=True)


@app.post("/api/articles")
def create_article(
    payload: ArticleUpsertPayload,
    user: User = Depends(require_roles({"AUTHOR", "CONTENT_TEAM", "CONTENT_ADMIN", "CONTENT_VERIFIER", "CHIEF_ADMIN"})),
    db: Session = Depends(get_db),
):
    title = payload.title.strip()
    if len(title) < 10:
        raise HTTPException(status_code=400, detail="Article headline must be at least 10 characters.")
    if payload.pillar not in VALID_PILLARS:
        raise HTTPException(status_code=400, detail=f"Invalid pillar. Choose from: {', '.join(sorted(VALID_PILLARS))}")

    slug = _slugify(title, db)
    art = Article(
        slug=slug,
        topic_id=payload.topic_id,
        author_id=user.id,
        title=title,
        subtitle=payload.subtitle.strip(),
        pillar=payload.pillar,
        direct_answer=payload.direct_answer.strip(),
        body_markdown=payload.body_markdown.strip(),
        cover_image_url=normalize_cover_image_url(payload.cover_image_url),
        cover_image_alt=payload.cover_image_alt.strip(),
        sources_json=[s.model_dump() for s in payload.sources if s.label.strip() and _is_safe_http_url(s.url)],
        faqs_json=[f.model_dump() for f in payload.faqs if f.question.strip() and f.answer.strip()],
        impact_table_json=[r.model_dump() for r in payload.impact_table if r.program.strip()],
        tags_json=[t.strip() for t in payload.tags if t.strip()],
        beneficiary_consent_confirmed=bool(payload.beneficiary_consent_confirmed),
        status="DRAFT",
        reading_time_min=_reading_time(payload.body_markdown),
    )
    db.add(art)
    db.flush()
    if payload.topic_id:
        topic = db.query(Topic).filter(Topic.id == payload.topic_id).first()
        if topic and topic.status == "OPEN":
            topic.status = "IN_PROGRESS"

    _record_audit(
        db,
        article_id=art.id,
        actor=user,
        action="DRAFT_CREATED",
        from_status="",
        to_status="DRAFT",
        details=f"Draft created under {art.pillar}.",
    )
    db.commit()
    db.refresh(art)
    return _serialize_article(art, db, include_details=True)


@app.put("/api/articles/{article_id}")
def update_article(
    article_id: int,
    payload: ArticleUpsertPayload,
    user: User = Depends(require_roles({"AUTHOR", "CONTENT_TEAM", "CONTENT_ADMIN", "CONTENT_VERIFIER", "CHIEF_ADMIN"})),
    db: Session = Depends(get_db),
):
    art = db.query(Article).filter(Article.id == article_id).first()
    if not art:
        raise HTTPException(status_code=404, detail="Article not found.")
    if user.role == "AUTHOR" and art.author_id != user.id:
        raise HTTPException(status_code=403, detail="You can only edit your own articles.")
    if user.role == "AUTHOR" and art.status not in {
        "DRAFT",
        "AI_REVISION_NEEDED",
        "CONTENT_REVISION_NEEDED",
        "VERIFIER_REVISION_NEEDED",
        "ADMIN_REVISION_NEEDED",
    }:
        raise HTTPException(status_code=409, detail=f"Article is currently locked in {art.status} stage and cannot be edited by Author.")
    if user.role == "CONTENT_TEAM" and art.status == "PUBLISHED":
        raise HTTPException(status_code=409, detail="Published stories cannot be edited by Content Team. Contact Content Admin.")
    if payload.pillar not in VALID_PILLARS:
        raise HTTPException(status_code=400, detail="Invalid pillar selected.")
    if len(payload.title.strip()) < 10:
        raise HTTPException(status_code=400, detail="Article headline must be at least 10 characters.")

    art.title = payload.title.strip()
    art.subtitle = payload.subtitle.strip()
    art.pillar = payload.pillar
    art.direct_answer = payload.direct_answer.strip()
    art.body_markdown = payload.body_markdown.strip()
    art.cover_image_url = normalize_cover_image_url(payload.cover_image_url)
    art.cover_image_alt = payload.cover_image_alt.strip()
    art.sources_json = [s.model_dump() for s in payload.sources if s.label.strip() and s.url.strip()]
    art.faqs_json = [f.model_dump() for f in payload.faqs if f.question.strip() and f.answer.strip()]
    art.impact_table_json = [r.model_dump() for r in payload.impact_table if r.program.strip()]
    art.tags_json = [t.strip() for t in payload.tags if t.strip()]
    art.beneficiary_consent_confirmed = bool(payload.beneficiary_consent_confirmed)
    art.reading_time_min = _reading_time(payload.body_markdown)
    if art.status != "PUBLISHED":
        art.slug = _slugify(art.title, db, exclude_id=art.id)
    art.updated_at = datetime.now(timezone.utc)

    _record_audit(
        db,
        article_id=art.id,
        actor=user,
        action="DRAFT_UPDATED",
        from_status=art.status,
        to_status=art.status,
        details="Article content updated.",
    )
    db.commit()
    db.refresh(art)
    return _serialize_article(art, db, include_details=True)


@app.post("/api/articles/{article_id}/ai-check")
async def trigger_ai_check(
    article_id: int,
    payload: AiCheckTriggerPayload,
    user: User = Depends(require_roles({"AUTHOR", "CONTENT_TEAM", "CONTENT_ADMIN", "CONTENT_VERIFIER", "CHIEF_ADMIN"})),
    db: Session = Depends(get_db),
):
    art = db.query(Article).filter(Article.id == article_id).first()
    if not art:
        raise HTTPException(status_code=404, detail="Article not found.")
    if user.role == "AUTHOR" and art.author_id != user.id:
        raise HTTPException(status_code=403, detail="You can only run AI Check on your own articles.")
    if art.status == "PUBLISHED":
        raise HTTPException(status_code=409, detail="Published articles cannot be re-submitted through draft AI gate.")

    vault_facts = db.query(KnowledgeFact).all()
    result = await run_ai_check_gate(art, vault_facts)

    report = AiCheckReport(
        article_id=art.id,
        overall_score=result["overallScore"],
        passed=result["passed"],
        blockers_count=result["blockersCount"],
        warnings_count=result["warningsCount"],
        engine_used=result["engineUsed"],
        formatting_json=result["formatting"],
        language_json=result["language"],
        fact_check_json=result["factCheck"],
        privacy_json=result["privacy"],
        aeo_json=result["aeo"],
        summary=result["summary"],
    )
    db.add(report)
    db.flush()

    prev_status = art.status
    art.latest_ai_score = result["overallScore"]
    art.latest_ai_passed = result["passed"]
    art.latest_ai_report_id = report.id

    notifications_sent: List[dict] = []
    author = db.query(User).filter(User.id == art.author_id).first()

    if payload.submit_to_content:
        if result["passed"]:
            art.status = "IN_CONTENT_REVIEW"
            _record_audit(
                db,
                article_id=art.id,
                actor=user,
                action="AI_CHECK_PASSED_SUBMITTED",
                from_status=prev_status,
                to_status="IN_CONTENT_REVIEW",
                details=f"AI Score {result['overallScore']}/100 ({result['engineUsed']}). Sent to Content Team.",
            )
            content_team = db.query(User).filter(User.role == "CONTENT_TEAM", User.is_active == True).all()
            for ct in content_team:
                notifications_sent.append(await dispatch_workflow_email(
                    db,
                    article_id=art.id,
                    event_type="AI_CHECK_PASSED",
                    recipient_email=ct.email,
                    recipient_name=ct.full_name,
                    recipient_role=ct.role,
                    subject=f"[Ready for Content Review] {art.title} (AI Score: {result['overallScore']}/100)",
                    headline=f"Article Passed AI Check: {art.title}",
                    badge_text="Stage 2 · Content Team Review",
                    badge_color="#0F766E",
                    summary_html=(
                        f"<strong>Author:</strong> {html_lib.escape(author.full_name if author else 'Staff Writer')}<br/>"
                        f"<strong>AI Quality Score:</strong> {result['overallScore']}/100<br/>"
                        f"<strong>Facts &amp; Privacy Gate:</strong> Passed (0 blockers)<br/>"
                        f"<strong>Summary:</strong> {html_lib.escape(result['summary'])}"
                    ),
                    cta_label="Open Content Team Desk",
                    cta_url=f"{_base_url()}/portal",
                    preview_text=f"AI Check passed ({result['overallScore']}/100); sent to Content Team.",
                ))
            if author:
                notifications_sent.append(await dispatch_workflow_email(
                    db,
                    article_id=art.id,
                    event_type="AUTHOR_AI_PASSED_CC",
                    recipient_email=author.email,
                    recipient_name=author.full_name,
                    recipient_role=author.role,
                    subject=f"[Submitted] '{art.title}' Passed AI Check ({result['overallScore']}/100)",
                    headline="Your Draft Passed the AI Check Gate",
                    badge_text="AI Check Passed",
                    badge_color="#0F766E",
                    summary_html=(
                        f"Your article <strong>{html_lib.escape(art.title)}</strong> scored "
                        f"<strong>{result['overallScore']}/100</strong> and has been forwarded to the Content Team."
                    ),
                    cta_label="Track Status",
                    cta_url=f"{_base_url()}/portal",
                    preview_text=f"Author CC: Passed AI Check ({result['overallScore']}/100).",
                ))
        else:
            art.status = "AI_REVISION_NEEDED"
            _record_audit(
                db,
                article_id=art.id,
                actor=user,
                action="AI_CHECK_BLOCKED",
                from_status=prev_status,
                to_status="AI_REVISION_NEEDED",
                details=f"AI Score {result['overallScore']}/100 with {result['blockersCount']} blocker(s).",
            )
            if author:
                blocker_lines = "".join(f"<li>{html_lib.escape(b)}</li>" for b in result["blockers"][:5])
                notifications_sent.append(await dispatch_workflow_email(
                    db,
                    article_id=art.id,
                    event_type="AI_CHECK_NEEDS_FIXES",
                    recipient_email=author.email,
                    recipient_name=author.full_name,
                    recipient_role=author.role,
                    subject=f"[AI Check Needs Fixes] {art.title} (Score: {result['overallScore']}/100)",
                    headline="Action Needed Before Content Team Review",
                    badge_text="AI Check Flagged Items",
                    badge_color="#D95D24",
                    summary_html=(
                        f"<strong>AI Score:</strong> {result['overallScore']}/100<br/>"
                        f"<strong>Blockers Found ({result['blockersCount']}):</strong><ul>{blocker_lines or '<li>Score below 70/100 threshold.</li>'}</ul>"
                    ),
                    cta_label="Fix & Re-Run AI Check",
                    cta_url=f"{_base_url()}/portal",
                    preview_text=f"AI Check flagged {result['blockersCount']} blocker(s).",
                ))
    else:
        _record_audit(
            db,
            article_id=art.id,
            actor=user,
            action="AI_PRECHECK_RUN",
            from_status=prev_status,
            to_status=art.status,
            details=f"Preview AI Check scored {result['overallScore']}/100.",
        )

    db.commit()
    db.refresh(art)
    return {
        "article": _serialize_article(art, db, include_details=True),
        "aiResult": result,
        "notifications": notifications_sent,
    }


@app.post("/api/articles/{article_id}/content-review")
async def content_team_review(
    article_id: int,
    payload: ContentReviewPayload,
    user: User = Depends(require_roles({"CONTENT_TEAM", "CONTENT_ADMIN", "CONTENT_VERIFIER", "CHIEF_ADMIN"})),
    db: Session = Depends(get_db),
):
    art = db.query(Article).filter(Article.id == article_id).first()
    if not art:
        raise HTTPException(status_code=404, detail="Article not found.")
    if art.status != "IN_CONTENT_REVIEW":
        raise HTTPException(
            status_code=409,
            detail=f"Workflow Lock: Content Team can only review articles in IN_CONTENT_REVIEW (current: {art.status}).",
        )

    decision = payload.decision.strip().upper()
    if decision not in {"APPROVE", "REQUEST_REVISIONS"}:
        raise HTTPException(status_code=400, detail="Decision must be APPROVE or REQUEST_REVISIONS.")

    comment = payload.comment.strip()
    if decision == "REQUEST_REVISIONS" and len(comment) < 8:
        raise HTTPException(status_code=400, detail="Please write a clear revision note (at least 8 characters) for the Author.")

    author = db.query(User).filter(User.id == art.author_id).first()
    notifications: List[dict] = []
    prev_status = art.status

    db.add(ReviewComment(
        article_id=art.id,
        reviewer_id=user.id,
        stage="CONTENT_TEAM",
        decision=decision,
        comment=comment or "Approved by Content Team.",
    ))

    if decision == "REQUEST_REVISIONS":
        art.status = "CONTENT_REVISION_NEEDED"
        _record_audit(
            db,
            article_id=art.id,
            actor=user,
            action="CONTENT_REQUESTED_REVISIONS",
            from_status=prev_status,
            to_status="CONTENT_REVISION_NEEDED",
            details=comment,
        )
        if author:
            notifications.append(await dispatch_workflow_email(
                db,
                article_id=art.id,
                event_type="CONTENT_REVISION_NEEDED",
                recipient_email=author.email,
                recipient_name=author.full_name,
                recipient_role=author.role,
                subject=f"[Edits Requested] {art.title}",
                headline="Content Team Requested Revisions",
                badge_text="Content Team Feedback",
                badge_color="#D95D24",
                summary_html=(
                    f"<strong>Reviewer:</strong> {html_lib.escape(user.full_name)}<br/>"
                    f"<strong>Feedback:</strong> {html_lib.escape(comment)}"
                ),
                cta_label="Revise Draft in Studio",
                cta_url=f"{_base_url()}/portal",
                preview_text=f"Content Team requested revisions: {comment[:120]}",
            ))
    else:
        art.status = "IN_VERIFIER_REVIEW"
        art.content_reviewer_id = user.id
        art.content_reviewed_at = datetime.now(timezone.utc)
        _record_audit(
            db,
            article_id=art.id,
            actor=user,
            action="CONTENT_APPROVED",
            from_status=prev_status,
            to_status="IN_VERIFIER_REVIEW",
            details=comment or "Approved for Content Admin publication sign-off.",
        )
        content_admins = db.query(User).filter(User.role.in_(["CONTENT_ADMIN", "CONTENT_VERIFIER"]), User.is_active == True).all()
        if not content_admins:
            content_admins = db.query(User).filter(User.role == "CHIEF_ADMIN", User.is_active == True).all()
        for ver in content_admins:
            notifications.append(await dispatch_workflow_email(
                db,
                article_id=art.id,
                event_type="CONTENT_APPROVED_TO_CONTENT_ADMIN",
                recipient_email=ver.email,
                recipient_name=ver.full_name,
                recipient_role=ver.role,
                subject=f"[Final Sign-Off Needed] {art.title}",
                headline=f"Ready for Content Admin Approval: {art.title}",
                badge_text="Stage 3 · Content Admin Gate",
                badge_color="#1E293B",
                summary_html=(
                    f"<strong>Author:</strong> {html_lib.escape(author.full_name if author else 'Staff')}<br/>"
                    f"<strong>Content Reviewer:</strong> {html_lib.escape(user.full_name)}<br/>"
                    f"<strong>Quality Check Score:</strong> {art.latest_ai_score}/100<br/>"
                    f"<strong>Editor Note:</strong> {html_lib.escape(comment or 'Verified and ready for live publication.')}"
                ),
                cta_label="Final Review & Publish",
                cta_url=f"{_base_url()}/portal",
                preview_text=f"Content Team approved '{art.title}' for Content Admin sign-off.",
            ))

    db.commit()
    db.refresh(art)
    return {"article": _serialize_article(art, db, include_details=True), "notifications": notifications}


@app.post("/api/articles/{article_id}/verifier-decision")
@app.post("/api/articles/{article_id}/admin-decision")
async def final_publish_decision(
    article_id: int,
    payload: AdminDecisionPayload,
    user: User = Depends(require_roles({"CONTENT_ADMIN", "CONTENT_VERIFIER", "CHIEF_ADMIN"})),
    db: Session = Depends(get_db),
):
    art = db.query(Article).filter(Article.id == article_id).first()
    if not art:
        raise HTTPException(status_code=404, detail="Article not found.")
    if art.status not in {"IN_VERIFIER_REVIEW", "IN_ADMIN_REVIEW", "SCHEDULED"}:
        raise HTTPException(
            status_code=409,
            detail=f"Workflow Lock: Content Verifier / Chief Admin can only decide articles approved by Content Team (current: {art.status}).",
        )

    decision = payload.decision.strip().upper()
    if decision not in {"PUBLISH", "SCHEDULE", "REQUEST_REVISIONS"}:
        raise HTTPException(status_code=400, detail="Decision must be PUBLISH, SCHEDULE, or REQUEST_REVISIONS.")

    comment = payload.comment.strip()
    if decision == "REQUEST_REVISIONS" and len(comment) < 8:
        raise HTTPException(status_code=400, detail="Provide a revision note (at least 8 characters).")
    if decision == "SCHEDULE" and not payload.scheduled_for.strip():
        raise HTTPException(status_code=400, detail="Select a scheduled date/time.")

    prev_status = art.status
    author = db.query(User).filter(User.id == art.author_id).first()
    content_team = db.query(User).filter(User.role == "CONTENT_TEAM", User.is_active == True).all()
    notifications: List[dict] = []

    db.add(ReviewComment(
        article_id=art.id,
        reviewer_id=user.id,
        stage="CONTENT_VERIFIER",
        decision=decision,
        comment=comment or f"Verification decision: {decision}",
    ))

    if decision == "REQUEST_REVISIONS":
        art.status = "VERIFIER_REVISION_NEEDED"
        _record_audit(
            db,
            article_id=art.id,
            actor=user,
            action="VERIFIER_REQUESTED_REVISIONS",
            from_status=prev_status,
            to_status="VERIFIER_REVISION_NEEDED",
            details=comment,
        )
        if author:
            notifications.append(await dispatch_workflow_email(
                db,
                article_id=art.id,
                event_type="VERIFIER_REVISION_NEEDED",
                recipient_email=author.email,
                recipient_name=author.full_name,
                recipient_role=author.role,
                subject=f"[Edits Requested] {art.title}",
                headline="Content Verifier Requested Final Adjustments",
                badge_text="Content Verifier Feedback",
                badge_color="#D95D24",
                summary_html=f"<strong>Note:</strong> {html_lib.escape(comment)}",
                cta_label="Open Draft",
                cta_url=f"{_base_url()}/portal",
                preview_text=f"Content Verifier requested revisions: {comment[:120]}",
            ))
    elif decision == "SCHEDULE":
        art.status = "SCHEDULED"
        art.chief_admin_id = user.id
        art.scheduled_for = payload.scheduled_for.strip()
        _record_audit(
            db,
            article_id=art.id,
            actor=user,
            action="SCHEDULED_FOR_PUBLISH",
            from_status=prev_status,
            to_status="SCHEDULED",
            details=f"Scheduled for {art.scheduled_for}.",
        )
        if author:
            notifications.append(await dispatch_workflow_email(
                db,
                article_id=art.id,
                event_type="ARTICLE_SCHEDULED",
                recipient_email=author.email,
                recipient_name=author.full_name,
                recipient_role=author.role,
                subject=f"[Scheduled] {art.title} — {art.scheduled_for}",
                headline="Your Story Is Approved & Scheduled",
                badge_text="Scheduled for Publication",
                badge_color="#0F766E",
                summary_html=f"Approved by {html_lib.escape(user.full_name)} for <strong>{html_lib.escape(art.scheduled_for)}</strong>.",
                cta_label="Open Portal",
                cta_url=f"{_base_url()}/portal",
                preview_text=f"Scheduled for {art.scheduled_for}.",
            ))
    else:
        now = datetime.now(timezone.utc)
        art.status = "PUBLISHED"
        art.chief_admin_id = user.id
        art.published_at = now
        if art.topic_id:
            topic = db.query(Topic).filter(Topic.id == art.topic_id).first()
            if topic:
                topic.status = "COMPLETED"
        _record_audit(
            db,
            article_id=art.id,
            actor=user,
            action="PUBLISHED_LIVE",
            from_status=prev_status,
            to_status="PUBLISHED",
            details=f"Published live at /post/{art.slug} by {user.full_name} ({user.role}).",
        )

        live_url = f"{_base_url()}/post/{art.slug}"
        recipients = []
        if author:
            recipients.append(author)
        recipients.extend(content_team)
        recipients.append(user)
        seen_emails = set()
        for rec in recipients:
            if rec.email in seen_emails:
                continue
            seen_emails.add(rec.email)
            notifications.append(await dispatch_workflow_email(
                db,
                article_id=art.id,
                event_type="ARTICLE_PUBLISHED_LIVE",
                recipient_email=rec.email,
                recipient_name=rec.full_name,
                recipient_role=rec.role,
                subject=f"[Published Live] {art.title}",
                headline=f"Live on TYCIA Journal: {art.title}",
                badge_text="Published Live",
                badge_color="#15803D",
                summary_html=(
                    f"<strong>Published by:</strong> {html_lib.escape(user.full_name)}<br/>"
                    f"<strong>Domain:</strong> {html_lib.escape(art.pillar)}<br/>"
                    f"Your story is now live on the TYCIA Foundation Journal."
                ),
                cta_label="Read Live Story",
                cta_url=live_url,
                preview_text=f"Published live at {live_url}",
            ))

    db.commit()
    db.refresh(art)
    return {"article": _serialize_article(art, db, include_details=True), "notifications": notifications}


@app.delete("/api/articles/{article_id}")
def delete_article(
    article_id: int,
    user: User = Depends(require_roles({"CONTENT_ADMIN", "CONTENT_VERIFIER", "CHIEF_ADMIN"})),
    db: Session = Depends(get_db),
):
    art = db.query(Article).filter(Article.id == article_id).first()
    if not art:
        raise HTTPException(status_code=404, detail="Article not found.")
    title = art.title
    slug = art.slug
    prev_status = art.status

    db.query(AiCheckReport).filter(AiCheckReport.article_id == art.id).delete()
    db.query(ReviewComment).filter(ReviewComment.article_id == art.id).delete()
    db.query(AuditLog).filter(AuditLog.article_id == art.id).update({"article_id": None})
    db.query(EmailLog).filter(EmailLog.article_id == art.id).update({"article_id": None})
    db.flush()

    db.delete(art)
    _record_audit(
        db,
        article_id=None,
        actor=user,
        action="PUBLISHED_ARTICLE_DELETED",
        from_status=prev_status,
        to_status="DELETED",
        details=f"Deleted '{title}' (/post/{slug}) by {user.full_name} ({user.role}).",
    )
    db.commit()
    return {"deleted": True, "id": article_id, "title": title}


# ==================== KNOWLEDGE VAULT & ADMIN LOGS ====================
@app.get("/api/vault")
def list_vault(
    user: User = Depends(require_roles({"AUTHOR", "CONTENT_TEAM", "CONTENT_ADMIN", "CONTENT_VERIFIER", "CHIEF_ADMIN"})),
    db: Session = Depends(get_db),
):
    rows = db.query(KnowledgeFact).order_by(KnowledgeFact.id.asc()).all()
    return [
        {
            "id": f.id,
            "programName": f.program_name,
            "pillar": f.pillar,
            "factKey": f.fact_key,
            "verifiedValue": f.verified_value,
            "sourceReference": f.source_reference,
        }
        for f in rows
    ]


@app.post("/api/vault")
def create_vault_fact(
    payload: VaultFactPayload,
    user: User = Depends(require_roles({"CONTENT_ADMIN", "CONTENT_VERIFIER", "CHIEF_ADMIN"})),
    db: Session = Depends(get_db),
):
    if not payload.program_name.strip() or not payload.verified_value.strip():
        raise HTTPException(status_code=400, detail="Program name and verified fact value are required.")
    fact = KnowledgeFact(
        program_name=payload.program_name.strip(),
        pillar=payload.pillar.strip() or "Education",
        fact_key=payload.fact_key.strip() or "program_scope",
        verified_value=payload.verified_value.strip(),
        source_reference=payload.source_reference.strip(),
        updated_by_id=user.id,
    )
    db.add(fact)
    db.commit()
    db.refresh(fact)
    return {"id": fact.id, "programName": fact.program_name}


@app.delete("/api/vault/{fact_id}")
def delete_vault_fact(
    fact_id: int,
    user: User = Depends(require_roles({"CONTENT_ADMIN", "CONTENT_VERIFIER", "CHIEF_ADMIN"})),
    db: Session = Depends(get_db),
):
    fact = db.query(KnowledgeFact).filter(KnowledgeFact.id == fact_id).first()
    if not fact:
        raise HTTPException(status_code=404, detail="Vault entry not found.")
    db.delete(fact)
    db.commit()
    return {"deleted": True}


@app.get("/api/admin/users")
def admin_list_users(
    user: User = Depends(require_roles({"CHIEF_ADMIN"})),
    db: Session = Depends(get_db),
):
    users = db.query(User).order_by(User.id.asc()).all()
    return [serialize_user(u) for u in users]


@app.post("/api/admin/users")
async def admin_create_user(
    payload: AdminCreateUserPayload,
    admin: User = Depends(require_roles({"CHIEF_ADMIN"})),
    db: Session = Depends(get_db),
):
    email = payload.email.strip().lower()
    if not EMAIL_RE.match(email):
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(status_code=409, detail="A user with this email already exists. Update their role below instead.")
    full_name = payload.full_name.strip()
    if len(full_name) < 2:
        raise HTTPException(status_code=400, detail="Full name must be at least 2 characters.")
    role = payload.role.strip().upper()
    if role not in VALID_ROLES:
        raise HTTPException(status_code=400, detail="Invalid role.")
    if len(payload.password or "") < 8:
        raise HTTPException(status_code=400, detail="Initial password must be at least 8 characters.")

    now = datetime.now(timezone.utc)
    new_user = User(
        email=email,
        full_name=full_name,
        role=role,
        department=(payload.department or "Editorial").strip() or "Editorial",
        password_hash=hash_password(payload.password),
        is_verified=True,
        created_at=now,
    )
    db.add(new_user)
    db.flush()
    _record_audit(
        db,
        article_id=None,
        actor=admin,
        action="USER_ADDED_INTERNALLY",
        from_status="",
        to_status=role,
        details=f"Chief Admin added {email} with role {role}.",
    )
    email_res = await dispatch_workflow_email(
        db,
        article_id=None,
        event_type="STAFF_ACCOUNT_CREATED",
        recipient_email=email,
        recipient_name=full_name,
        recipient_role=role,
        subject="TYCIA Foundation Editorial Portal — Your Account Is Ready",
        headline="Welcome to the TYCIA Editorial Portal",
        badge_text=f"Role · {ROLE_LABELS.get(role, role)}",
        badge_color="#0F766E",
        summary_html=(
            f"<strong>Added by:</strong> {html_lib.escape(admin.full_name)}<br/>"
            f"<strong>Assigned Role:</strong> {html_lib.escape(ROLE_LABELS.get(role, role))}<br/>"
            f"<strong>Login Email:</strong> {html_lib.escape(email)}<br/>"
            "Sign in at the TYCIA Editorial Portal using the password shared by your Chief Admin (you can change it anytime via Forgot Password)."
        ),
        cta_label="Open Editorial Portal",
        cta_url=f"{_base_url()}/portal",
        preview_text=f"Internal staff account created for {email} ({role}).",
    )
    db.commit()
    db.refresh(new_user)
    return {"user": serialize_user(new_user), "emailNotification": email_res}


@app.patch("/api/admin/users/{user_id}/role")
def admin_update_role(
    user_id: int,
    payload: RoleUpdatePayload,
    admin: User = Depends(require_roles({"CHIEF_ADMIN"})),
    db: Session = Depends(get_db),
):
    new_role = payload.role.strip().upper()
    if new_role not in VALID_ROLES:
        raise HTTPException(status_code=400, detail="Invalid role.")
    target = db.query(User).filter(User.id == user_id).first()
    if not target:
        raise HTTPException(status_code=404, detail="User not found.")
    if target.id == admin.id and new_role != "CHIEF_ADMIN":
        raise HTTPException(status_code=400, detail="You cannot demote your own Chief Admin account.")
    old_role = target.role
    target.role = new_role
    _record_audit(
        db,
        article_id=None,
        actor=admin,
        action="USER_ROLE_CHANGED",
        from_status=old_role,
        to_status=new_role,
        details=f"Updated {target.email} role from {old_role} to {new_role}.",
    )
    db.commit()
    return serialize_user(target)


class TestEmailPayload(BaseModel):
    to_email: str


@app.post("/api/admin/test-email")
async def admin_send_test_email(
    payload: TestEmailPayload,
    admin: User = Depends(require_roles({"CHIEF_ADMIN"})),
    db: Session = Depends(get_db),
):
    target_email = payload.to_email.strip().lower()
    if not EMAIL_RE.match(target_email):
        raise HTTPException(status_code=400, detail="Enter a valid recipient email.")
    res = await dispatch_workflow_email(
        db,
        article_id=None,
        event_type="ADMIN_TEST_EMAIL",
        recipient_email=target_email,
        recipient_name=target_email.split("@")[0],
        recipient_role="TEST",
        subject="TYCIA Foundation Blog Platform — Email Delivery Test",
        headline="Automatic Email Delivery Verified",
        badge_text="System Health Check",
        badge_color="#0F766E",
        summary_html=(
            f"Triggered by <strong>{html_lib.escape(admin.full_name)}</strong>. "
            "Your automated email notification system is active and ready for verification codes and editorial alerts."
        ),
        cta_label="Open Platform",
        cta_url=_base_url(),
        preview_text="Test email verified.",
    )
    db.commit()
    if res["status"] != "SENT":
        raise HTTPException(status_code=502, detail="Email delivery failed. Please check mail configuration.")
    return res


@app.get("/api/logs/emails")
def list_email_logs(
    user: User = Depends(require_roles({"CHIEF_ADMIN"})),
    db: Session = Depends(get_db),
):
    rows = db.query(EmailLog).order_by(EmailLog.id.desc()).limit(60).all()
    return [
        {
            "id": r.id,
            "articleId": r.article_id,
            "eventType": r.event_type,
            "recipientEmail": r.recipient_email,
            "recipientRole": r.recipient_role,
            "subject": r.subject,
            "provider": r.provider,
            "deliveryStatus": r.delivery_status,
            "previewText": r.preview_text,
            "createdAt": r.created_at.isoformat() if r.created_at else "",
        }
        for r in rows
    ]


@app.get("/api/logs/audit")
def list_audit_logs(
    user: User = Depends(require_roles({"CHIEF_ADMIN"})),
    db: Session = Depends(get_db),
):
    rows = db.query(AuditLog).order_by(AuditLog.id.desc()).limit(60).all()
    return [
        {
            "id": r.id,
            "articleId": r.article_id,
            "actorEmail": r.actor_email,
            "actorRole": r.actor_role,
            "action": r.action,
            "fromStatus": r.from_status,
            "toStatus": r.to_status,
            "details": r.details,
            "createdAt": r.created_at.isoformat() if r.created_at else "",
        }
        for r in rows
    ]


@app.get("/api/admin/tech-overview")
def admin_tech_overview(
    user: User = Depends(require_roles({"CHIEF_ADMIN"})),
    db: Session = Depends(get_db),
):
    reports = db.query(AiCheckReport).all()
    avg_score = round(sum(r.overall_score for r in reports) / len(reports), 1) if reports else 0
    passed_reports = sum(1 for r in reports if r.passed)
    emails_total = db.query(EmailLog).count()
    emails_sent = db.query(EmailLog).filter(EmailLog.delivery_status == "SENT").count()
    emails_failed = db.query(EmailLog).filter(EmailLog.delivery_status == "FAILED").count()
    using_default_jwt = not bool((os.getenv("JWT_SECRET") or "").strip())
    security_warnings = []
    if using_default_jwt:
        security_warnings.append("Set a custom JWT_SECRET in backend .env before public deployment.")
    if cors_origins == ["*"]:
        security_warnings.append("Restrict CORS_ORIGINS in backend .env to your production domain before go-live.")
    return {
        "databaseEngine": "PostgreSQL" if "postgresql" in DATABASE_URL else "SQLite",
        "emailConfigured": bool((os.getenv("BREVO_API_KEY") or "").strip() and (os.getenv("BREVO_SENDER_EMAIL") or "").strip()),
        "aiEnhancementConfigured": bool((os.getenv("GEMINI_API_KEY") or "").strip()),
        "totalAiChecks": len(reports),
        "passedAiChecks": passed_reports,
        "averageAiScore": avg_score,
        "totalEmailNotifications": emails_total,
        "sentEmailNotifications": emails_sent,
        "failedEmailNotifications": emails_failed,
        "publishedCount": db.query(Article).filter(Article.status == "PUBLISHED").count(),
        "auditEventsCount": db.query(AuditLog).count(),
        "securityWarnings": security_warnings,
    }


# ==================== MEDIA UPLOAD & GOOGLE DRIVE IMAGE PROXY ====================
ALLOWED_IMAGE_EXTS = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif"}
MAX_DRIVE_IMAGE_BYTES = 8 * 1024 * 1024


@app.post("/api/media/upload")
async def upload_media_image(
    file: UploadFile = File(...),
    user: User = Depends(require_roles({"AUTHOR", "CONTENT_TEAM", "CONTENT_ADMIN", "CONTENT_VERIFIER", "CHIEF_ADMIN"})),
):
    ext = Path(file.filename or "").suffix.lower()
    if ext not in ALLOWED_IMAGE_EXTS:
        raise HTTPException(status_code=400, detail="Unsupported image format. Upload PNG, JPG, WEBP, or GIF.")
    data = await file.read()
    if len(data) > 5 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Image size must be 5 MB or smaller.")
    if not _has_valid_image_magic(data, ext):
        raise HTTPException(status_code=400, detail="Uploaded file contents do not match a valid PNG, JPG, WEBP, or GIF image.")
    filename = f"upload_{secrets.token_hex(10)}{ext}"
    (UPLOAD_DIR / filename).write_bytes(data)
    return {"url": f"/api/media/files/{filename}", "filename": filename}


@app.get("/api/media/files/{filename}")
def serve_uploaded_media(filename: str):
    if "/" in filename or "\\" in filename or ".." in filename:
        raise HTTPException(status_code=400, detail="Invalid filename.")
    path = UPLOAD_DIR / filename
    if not path.exists():
        raise HTTPException(status_code=404, detail="Media file not found.")
    return FileResponse(path)


@app.get("/api/media/drive/{file_id}")
async def proxy_google_drive_image(file_id: str):
    if not re.fullmatch(r"[A-Za-z0-9_-]{10,80}", file_id):
        raise HTTPException(status_code=400, detail="Invalid Google Drive file ID.")

    for cached in UPLOAD_DIR.glob(f"drive_{file_id}.*"):
        ext = cached.suffix.lower()
        return FileResponse(cached, media_type=ALLOWED_IMAGE_EXTS.get(ext, "image/jpeg"))

    candidates = [
        f"https://drive.google.com/thumbnail?id={file_id}&sz=w1600",
        f"https://drive.google.com/uc?export=download&id={file_id}",
    ]
    async with httpx.AsyncClient(follow_redirects=True, timeout=15.0) as client:
        for url in candidates:
            try:
                resp = await client.get(url)
                ctype = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
                if resp.status_code == 200 and ctype.startswith("image/") and 100 < len(resp.content) <= MAX_DRIVE_IMAGE_BYTES:
                    ext = ".png" if "png" in ctype else ".webp" if "webp" in ctype else ".gif" if "gif" in ctype else ".jpg"
                    (UPLOAD_DIR / f"drive_{file_id}{ext}").write_bytes(resp.content)
                    return Response(content=resp.content, media_type=ctype)
            except Exception:
                continue

    raise HTTPException(
        status_code=404,
        detail="Could not fetch Google Drive image. Ensure link sharing is set to 'Anyone with the link can view'.",
    )


# ==================== PUBLIC BLOG & AEO DISCOVERY ====================
@app.get("/api/public/posts")
def public_posts(
    pillar: Optional[str] = Query(default=None),
    q: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    query = db.query(Article).filter(Article.status == "PUBLISHED")
    if pillar and pillar != "All":
        matched_pillars = PILLAR_FILTER_ALIASES.get(pillar, {pillar})
        query = query.filter(Article.pillar.in_(matched_pillars))
    posts = query.order_by(Article.published_at.desc(), Article.id.desc()).all()
    if q and q.strip():
        needle = q.strip().lower()
        posts = [
            p for p in posts
            if needle in p.title.lower()
            or needle in (p.direct_answer or "").lower()
            or needle in (p.body_markdown or "").lower()
        ]
    return [_serialize_article(p, db) for p in posts]


@app.get("/api/public/posts/{slug}")
def public_post_detail(slug: str, db: Session = Depends(get_db)):
    art = db.query(Article).filter(Article.slug == slug, Article.status == "PUBLISHED").first()
    if not art:
        raise HTTPException(status_code=404, detail="Published article not found.")
    author = db.query(User).filter(User.id == art.author_id).first()
    data = _serialize_article(art, db)
    data["jsonLd"] = build_article_json_ld(art, author, _base_url())
    return data


@app.get("/post/{slug}", response_class=HTMLResponse)
def public_post_ssr_page(slug: str, db: Session = Depends(get_db)):
    """Server-rendered AEO article page with embedded Schema.org JSON-LD for Google, ChatGPT & Perplexity."""
    art = db.query(Article).filter(Article.slug == slug, Article.status == "PUBLISHED").first()
    if not art:
        raise HTTPException(status_code=404, detail="Published article not found.")
    author = db.query(User).filter(User.id == art.author_id).first()
    json_ld = json_ld_pretty(build_article_json_ld(art, author, _base_url()))

    body_html = "".join(
        f"<h2>{html_lib.escape(line[3:].strip())}</h2>"
        if line.startswith("## ")
        else f"<li>{html_lib.escape(line[2:].strip())}</li>"
        if line.startswith("- ")
        else f"<p>{html_lib.escape(line)}</p>"
        for line in (art.body_markdown or "").splitlines()
        if line.strip()
    )
    faq_html = "".join(
        f"<div class='faq'><h3>{html_lib.escape(f['question'])}</h3><p>{html_lib.escape(f['answer'])}</p></div>"
        for f in (art.faqs_json or [])
        if f.get("question") and f.get("answer")
    )
    return HTMLResponse(
        content=f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{html_lib.escape(art.title)} | TYCIA Foundation Blog</title>
  <meta name="description" content="{html_lib.escape((art.direct_answer or art.subtitle or art.title)[:160])}" />
  <link rel="canonical" href="{html_lib.escape(_base_url())}/post/{html_lib.escape(art.slug)}" />
  <script type="application/ld+json">{json_ld}</script>
  <style>
    body {{ font-family:Georgia, 'Times New Roman', serif; max-width:740px; margin:36px auto; padding:0 20px; color:#18181B; line-height:1.72; background:#FBF9F5; }}
    .card {{ background:#fff; border:1px solid #E5E0D8; padding:36px 40px; }}
    .pillar {{ font-family:'Segoe UI',sans-serif; font-size:12px; font-weight:700; text-transform:uppercase; letter-spacing:0.06em; color:#B44816; }}
    .meta {{ font-family:'Segoe UI',sans-serif; font-size:13px; color:#57534E; margin-bottom:20px; }}
    .cover {{ width:100%; max-height:400px; object-fit:cover; border-radius:4px; margin-bottom:16px; }}
    .answer {{ font-family:'Segoe UI',sans-serif; background:#FBF9F5; border:1px solid #E5E0D8; padding:16px 18px; margin:20px 0; font-size:15px; line-height:1.6; }}
    .faq {{ font-family:'Segoe UI',sans-serif; border-top:1px solid #E5E0D8; padding:14px 0; }}
    a.back {{ font-family:'Segoe UI',sans-serif; color:#18181B; font-size:13px; font-weight:600; text-decoration:none; }}
  </style>
</head>
<body>
  <p><a class="back" href="/?post={html_lib.escape(art.slug)}">← Back to TYCIA Foundation Journal</a></p>
  <article class="card">
    <div class="pillar">{html_lib.escape(art.pillar)}</div>
    <h1 style="font-size:32px; line-height:1.2; margin:10px 0 12px;">{html_lib.escape(art.title)}</h1>
    <div class="meta">By <strong>{html_lib.escape(author.full_name if author else 'TYCIA Editorial')}</strong> · {art.reading_time_min} min read</div>
    {f'<img class="cover" src="{html_lib.escape(normalize_cover_image_url(art.cover_image_url))}" alt="{html_lib.escape(art.cover_image_alt or art.title)}" />' if (art.cover_image_url or '').strip() else ''}
    <div class="answer"><strong>Overview:</strong> {html_lib.escape(art.direct_answer)}</div>
    {body_html}
    {"<h2 style='font-family:Segoe UI,sans-serif;margin-top:28px;'>Frequently Asked Questions</h2>" + faq_html if faq_html else ""}
  </article>
</body>
</html>"""
    )


@app.get("/robots.txt", response_class=PlainTextResponse)
def robots_txt():
    return build_robots_txt(_base_url())


@app.get("/llms.txt", response_class=PlainTextResponse)
def llms_txt(db: Session = Depends(get_db)):
    posts = db.query(Article).filter(Article.status == "PUBLISHED").order_by(Article.published_at.desc()).all()
    return build_llms_txt(posts, _base_url())


@app.get("/sitemap.xml")
def sitemap_xml(db: Session = Depends(get_db)):
    posts = db.query(Article).filter(Article.status == "PUBLISHED").order_by(Article.published_at.desc()).all()
    return Response(content=build_sitemap_xml(posts, _base_url()), media_type="application/xml")


@app.get("/portal", response_class=HTMLResponse)
def editorial_portal_page():
    index_file = FRONTEND_DIR / "index.html"
    if index_file.exists():
        return HTMLResponse(content=index_file.read_text(encoding="utf-8"))
    raise HTTPException(status_code=404, detail="Frontend not found.")


# Serve Frontend SPA if directory exists
if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")

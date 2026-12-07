import hashlib
import hmac
import html as html_lib
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Callable, Dict, Optional, Set

import httpx
import jwt
from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session

from .db import get_db
from .models import EmailLog, User

JWT_SECRET = os.getenv("JWT_SECRET") or "tycia-blog-dev-secret-change-in-production-32chars"
JWT_ALGO = "HS256"
JWT_EXPIRY_HOURS = 24

VALID_ROLES: Set[str] = {"AUTHOR", "CONTENT_TEAM", "CONTENT_ADMIN", "CONTENT_VERIFIER", "CHIEF_ADMIN", "READER"}

FIVE_MAIN_ROLES = ["READER", "AUTHOR", "CONTENT_TEAM", "CONTENT_ADMIN", "CHIEF_ADMIN"]

ROLE_LABELS: Dict[str, str] = {
    "AUTHOR": "Internal Author (Staff / Fellow)",
    "CONTENT_TEAM": "Content Team Reviewer",
    "CONTENT_ADMIN": "Content Admin (Publish & Manage)",
    "CONTENT_VERIFIER": "Content Admin (Publish & Manage)",
    "CHIEF_ADMIN": "Chief Admin (Tech & Full Access)",
    "READER": "Community Reader",
}

_CONTENT_ADMIN_PERMS: Dict[str, bool] = {
    "can_write_article": True,
    "can_run_ai_check": True,
    "can_create_topic": True,
    "can_content_review": True,
    "can_final_publish": True,
    "can_delete_published": True,
    "can_manage_vault": True,
    "can_manage_users": False,
    "can_manage_tech": False,
}

ROLE_PERMISSIONS: Dict[str, Dict[str, bool]] = {
    "CHIEF_ADMIN": {
        "can_write_article": True,
        "can_run_ai_check": True,
        "can_create_topic": True,
        "can_content_review": True,
        "can_final_publish": True,
        "can_delete_published": True,
        "can_manage_vault": True,
        "can_manage_users": True,
        "can_manage_tech": True,
    },
    "CONTENT_ADMIN": _CONTENT_ADMIN_PERMS,
    "CONTENT_VERIFIER": _CONTENT_ADMIN_PERMS,
    "CONTENT_TEAM": {
        "can_write_article": True,
        "can_run_ai_check": True,
        "can_create_topic": True,
        "can_content_review": True,
        "can_final_publish": False,
        "can_delete_published": False,
        "can_manage_vault": False,
        "can_manage_users": False,
        "can_manage_tech": False,
    },
    "AUTHOR": {
        "can_write_article": True,
        "can_run_ai_check": True,
        "can_create_topic": False,
        "can_content_review": False,
        "can_final_publish": False,
        "can_delete_published": False,
        "can_manage_vault": False,
        "can_manage_users": False,
        "can_manage_tech": False,
    },
    "READER": {
        "can_write_article": False,
        "can_run_ai_check": False,
        "can_create_topic": False,
        "can_content_review": False,
        "can_final_publish": False,
        "can_delete_published": False,
        "can_manage_vault": False,
        "can_manage_users": False,
        "can_manage_tech": False,
    },
}

PBKDF2_ITERS = 200_000


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), PBKDF2_ITERS).hex()
    return f"pbkdf2_sha256${PBKDF2_ITERS}${salt}${dk}"


def verify_password(password: str, stored_hash: Optional[str]) -> bool:
    if not stored_hash or not password:
        return False
    try:
        scheme, iters_str, salt, expected_hex = stored_hash.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), int(iters_str)).hex()
        return hmac.compare_digest(dk, expected_hex)
    except Exception:
        return False


def generate_otp() -> str:
    return f"{secrets.randbelow(1000000):06d}"


def hash_otp(email: str, otp: str) -> str:
    payload = f"{email.strip().lower()}::{otp.strip()}::{JWT_SECRET}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def create_access_token(user: User) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user.id),
        "email": user.email,
        "name": user.full_name,
        "role": user.role,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=JWT_EXPIRY_HOURS)).timestamp()),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGO)


def serialize_user(user: User) -> dict:
    return {
        "id": user.id,
        "email": user.email,
        "fullName": user.full_name,
        "role": user.role,
        "roleLabel": ROLE_LABELS.get(user.role, user.role),
        "department": user.department or "Editorial",
        "bio": user.bio or "",
        "isVerified": bool(user.is_verified),
        "permissions": ROLE_PERMISSIONS.get(user.role, ROLE_PERMISSIONS["READER"]),
        "lastLoginAt": user.last_login_at.strftime("%Y-%m-%d %H:%M UTC") if user.last_login_at else "",
    }


def get_optional_user(
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
) -> Optional[User]:
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    token = authorization.split(" ", 1)[1].strip()
    try:
        decoded = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGO])
        user_id = int(decoded["sub"])
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid or expired session token. Please log in again.")
    user = db.query(User).filter(User.id == user_id).first()
    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="User account no longer active.")
    return user


def require_roles(allowed_roles: Set[str]) -> Callable:
    def _dependency(user: Optional[User] = Depends(get_optional_user)) -> User:
        if user is None:
            raise HTTPException(
                status_code=401,
                detail="Authentication required. Log in or register via Email OTP to perform this action.",
            )
        if user.role not in allowed_roles:
            allowed_str = ", ".join(sorted(allowed_roles))
            raise HTTPException(
                status_code=403,
                detail=f"RBAC Forbidden: Your role ({ROLE_LABELS.get(user.role, user.role)}) cannot perform this action. Allowed: {allowed_str}.",
            )
        return user

    return _dependency


# ==================== BREVO (SENDINBLUE) TRANSACTIONAL EMAIL ====================
async def send_brevo_email(
    to_email: str,
    to_name: str,
    subject: str,
    html_content: str,
) -> Dict[str, object]:
    api_key = (os.getenv("BREVO_API_KEY") or "").strip()
    sender_email = (os.getenv("BREVO_SENDER_EMAIL") or "").strip()
    sender_name = (os.getenv("BREVO_SENDER_NAME") or "TYCIA Foundation Editorial").strip()

    if not api_key or not sender_email:
        return {
            "sent": False,
            "provider": "brevo_sandbox",
            "reason": "BREVO_API_KEY or BREVO_SENDER_EMAIL is not configured in backend environment.",
        }

    body = {
        "sender": {"name": sender_name, "email": sender_email},
        "to": [{"email": to_email, "name": to_name or to_email.split("@")[0]}],
        "subject": subject,
        "htmlContent": html_content,
    }
    headers = {
        "api-key": api_key,
        "accept": "application/json",
        "content-type": "application/json",
    }
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post("https://api.brevo.com/v3/smtp/email", json=body, headers=headers)
            if resp.status_code >= 400:
                return {
                    "sent": False,
                    "provider": "brevo_error",
                    "reason": f"HTTP {resp.status_code}: {resp.text[:200]}",
                }
            data = resp.json() if resp.content else {}
            return {"sent": True, "provider": "brevo", "messageId": str(data.get("messageId") or "")}
    except Exception as exc:
        return {"sent": False, "provider": "brevo_error", "reason": str(exc)[:200]}


def build_otp_email_html(otp: str, role: str, recipient_name: str, mode: str = "login") -> str:
    role_label = html_lib.escape(ROLE_LABELS.get(role, role))
    safe_name = html_lib.escape(recipient_name or "Team Member")
    safe_otp = html_lib.escape(otp)
    if mode == "reset":
        action_title = "Reset Your Password"
        action_line = (
            f"Hello {safe_name}, use the 6-digit OTP below to reset the password for your "
            f"TYCIA Foundation Blog Platform account (<strong>{role_label}</strong>)."
        )
    elif mode == "register":
        action_title = "Verify Email & Complete Registration"
        action_line = (
            f"Welcome {safe_name}! Enter the 6-digit verification OTP below to activate your "
            f"TYCIA Foundation Blog Platform account as <strong>{role_label}</strong>."
        )
    else:
        action_title = "Your One-Time Login Code"
        action_line = (
            f"Hello {safe_name}, enter the 6-digit OTP below to sign in to the "
            f"TYCIA Foundation Blog Platform as <strong>{role_label}</strong>."
        )
    return f"""
    <div style="font-family:'Segoe UI',Inter,-apple-system,sans-serif;max-width:480px;margin:0 auto;padding:28px;background:#FAF8F5;color:#1E293B;border:1px solid #E2E8F0;border-top:4px solid #D95D24;border-radius:12px;">
      <div style="font-size:11px;font-weight:700;letter-spacing:0.08em;text-transform:uppercase;color:#D95D24;margin-bottom:8px;">
        TYCIA Foundation · Editorial &amp; Publishing Platform
      </div>
      <h2 style="margin:0 0 10px;font-size:20px;font-weight:800;color:#0F172A;">{action_title}</h2>
      <p style="margin:0 0 18px;font-size:13.5px;line-height:1.6;color:#334155;">{action_line} This code expires in <strong>10 minutes</strong>.</p>
      <div style="background:#FFFFFF;border:1.5px solid #CBD5E1;border-radius:10px;padding:18px;text-align:center;font-family:monospace;font-size:32px;font-weight:800;letter-spacing:0.28em;color:#0F172A;">
        {safe_otp}
      </div>
      <p style="margin:18px 0 0;font-size:12px;color:#64748B;line-height:1.5;">
        Turn Your Concern Into Action · If you did not request this code, you can safely ignore this email.
      </p>
    </div>
    """


def build_workflow_email_html(
    headline: str,
    badge_text: str,
    badge_color: str,
    recipient_name: str,
    summary_html: str,
    cta_label: str,
    cta_url: str,
) -> str:
    safe_name = html_lib.escape(recipient_name or "Team Member")
    safe_headline = html_lib.escape(headline)
    safe_badge = html_lib.escape(badge_text)
    safe_cta = html_lib.escape(cta_label)
    safe_url = html_lib.escape(cta_url)
    return f"""
    <div style="font-family:'Segoe UI',Inter,-apple-system,sans-serif;max-width:560px;margin:0 auto;padding:26px;background:#FFFFFF;color:#1E293B;border:1px solid #E2E8F0;border-top:4px solid {badge_color};border-radius:12px;">
      <div style="display:inline-block;padding:4px 10px;border-radius:16px;background:#FAF8F5;border:1px solid #E2E8F0;font-size:11px;font-weight:700;color:{badge_color};text-transform:uppercase;letter-spacing:0.06em;margin-bottom:10px;">
        {safe_badge}
      </div>
      <h2 style="margin:0 0 10px;font-size:18px;font-weight:800;color:#0F172A;">{safe_headline}</h2>
      <p style="margin:0 0 12px;font-size:13.5px;color:#334155;">Hi {safe_name},</p>
      <div style="font-size:13.5px;line-height:1.6;color:#334155;background:#FAF8F5;border:1px solid #E2E8F0;border-radius:8px;padding:14px;margin-bottom:16px;">
        {summary_html}
      </div>
      <a href="{safe_url}" style="display:inline-block;background:{badge_color};color:#FFFFFF;text-decoration:none;font-weight:700;font-size:13px;padding:10px 18px;border-radius:8px;">
        {safe_cta} →
      </a>
      <p style="margin:18px 0 0;font-size:11.5px;color:#64748B;">
        TYCIA Foundation · Automated Editorial Notification
      </p>
    </div>
    """


async def dispatch_workflow_email(
    db: Session,
    *,
    article_id: Optional[int],
    event_type: str,
    recipient_email: str,
    recipient_name: str,
    recipient_role: str,
    subject: str,
    headline: str,
    badge_text: str,
    badge_color: str,
    summary_html: str,
    cta_label: str,
    cta_url: str,
    preview_text: str,
) -> dict:
    html = build_workflow_email_html(
        headline=headline,
        badge_text=badge_text,
        badge_color=badge_color,
        recipient_name=recipient_name,
        summary_html=summary_html,
        cta_label=cta_label,
        cta_url=cta_url,
    )
    delivery = await send_brevo_email(
        to_email=recipient_email,
        to_name=recipient_name,
        subject=subject,
        html_content=html,
    )
    if delivery.get("sent"):
        status = "SENT"
    elif delivery.get("provider") == "brevo_error":
        status = "FAILED"
    else:
        status = "LOGGED_SANDBOX"
    log = EmailLog(
        article_id=article_id,
        event_type=event_type,
        recipient_email=recipient_email,
        recipient_role=recipient_role,
        subject=subject,
        provider=str(delivery.get("provider") or "brevo_sandbox"),
        delivery_status=status,
        message_id=str(delivery.get("messageId") or ""),
        preview_text=(str(delivery.get("reason") or "") + " " + preview_text).strip()[:400],
    )
    db.add(log)
    return {
        "email": recipient_email,
        "role": recipient_role,
        "status": status,
        "provider": log.provider,
        "subject": subject,
        "reason": str(delivery.get("reason") or ""),
    }

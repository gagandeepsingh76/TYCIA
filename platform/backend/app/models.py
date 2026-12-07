from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, JSON, String, Text
from .db import Base


def utcnow():
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(255), unique=True, nullable=False, index=True)
    full_name = Column(String(160), nullable=False)
    role = Column(String(32), nullable=False, default="AUTHOR")
    department = Column(String(80), nullable=False, default="Editorial")
    bio = Column(Text, nullable=False, default="")
    password_hash = Column(String(255), nullable=True)
    is_verified = Column(Boolean, nullable=False, default=False)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), default=utcnow)
    last_login_at = Column(DateTime(timezone=True), nullable=True)


class OtpToken(Base):
    __tablename__ = "otp_tokens"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(255), nullable=False, index=True)
    auth_mode = Column(String(16), nullable=False, default="login")
    requested_name = Column(String(160), nullable=False, default="")
    requested_role = Column(String(32), nullable=False, default="AUTHOR")
    requested_department = Column(String(80), nullable=False, default="Editorial")
    otp_hash = Column(String(128), nullable=False)
    attempts = Column(Integer, nullable=False, default=0)
    used = Column(Boolean, nullable=False, default=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow)


class Topic(Base):
    __tablename__ = "topics"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(240), nullable=False)
    pillar = Column(String(80), nullable=False)
    brief = Column(Text, nullable=False, default="")
    target_keywords = Column(String(255), nullable=False, default="")
    due_date = Column(String(32), nullable=False, default="")
    assigned_to_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_by_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    status = Column(String(32), nullable=False, default="OPEN")  # OPEN, IN_PROGRESS, COMPLETED
    created_at = Column(DateTime(timezone=True), default=utcnow)


class Article(Base):
    __tablename__ = "articles"

    id = Column(Integer, primary_key=True, index=True)
    slug = Column(String(240), unique=True, nullable=False, index=True)
    topic_id = Column(Integer, ForeignKey("topics.id"), nullable=True)
    author_id = Column(Integer, ForeignKey("users.id"), nullable=False)

    title = Column(String(260), nullable=False)
    subtitle = Column(String(280), nullable=False, default="")
    pillar = Column(String(80), nullable=False, default="Education")
    direct_answer = Column(Text, nullable=False, default="")
    body_markdown = Column(Text, nullable=False, default="")
    cover_image_url = Column(String(500), nullable=False, default="")
    cover_image_alt = Column(String(260), nullable=False, default="")

    sources_json = Column(JSON, nullable=False, default=list)
    faqs_json = Column(JSON, nullable=False, default=list)
    impact_table_json = Column(JSON, nullable=False, default=list)
    tags_json = Column(JSON, nullable=False, default=list)

    beneficiary_consent_confirmed = Column(Boolean, nullable=False, default=False)
    status = Column(String(40), nullable=False, default="DRAFT", index=True)

    latest_ai_score = Column(Integer, nullable=False, default=0)
    latest_ai_passed = Column(Boolean, nullable=False, default=False)
    latest_ai_report_id = Column(Integer, nullable=True)

    content_reviewer_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    content_reviewed_at = Column(DateTime(timezone=True), nullable=True)
    chief_admin_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    scheduled_for = Column(String(40), nullable=True)
    published_at = Column(DateTime(timezone=True), nullable=True)

    reading_time_min = Column(Integer, nullable=False, default=3)
    created_at = Column(DateTime(timezone=True), default=utcnow)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AiCheckReport(Base):
    __tablename__ = "ai_check_reports"

    id = Column(Integer, primary_key=True, index=True)
    article_id = Column(Integer, ForeignKey("articles.id"), nullable=False, index=True)
    overall_score = Column(Integer, nullable=False, default=0)
    passed = Column(Boolean, nullable=False, default=False)
    blockers_count = Column(Integer, nullable=False, default=0)
    warnings_count = Column(Integer, nullable=False, default=0)
    engine_used = Column(String(64), nullable=False, default="deterministic+vault")
    formatting_json = Column(JSON, nullable=False, default=dict)
    language_json = Column(JSON, nullable=False, default=dict)
    fact_check_json = Column(JSON, nullable=False, default=dict)
    privacy_json = Column(JSON, nullable=False, default=dict)
    aeo_json = Column(JSON, nullable=False, default=dict)
    summary = Column(Text, nullable=False, default="")
    created_at = Column(DateTime(timezone=True), default=utcnow)


class ReviewComment(Base):
    __tablename__ = "review_comments"

    id = Column(Integer, primary_key=True, index=True)
    article_id = Column(Integer, ForeignKey("articles.id"), nullable=False, index=True)
    reviewer_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    stage = Column(String(32), nullable=False)  # CONTENT_TEAM | CHIEF_ADMIN
    decision = Column(String(32), nullable=False)  # COMMENT | REQUEST_REVISIONS | APPROVE | PUBLISH
    comment = Column(Text, nullable=False, default="")
    created_at = Column(DateTime(timezone=True), default=utcnow)


class KnowledgeFact(Base):
    __tablename__ = "knowledge_facts"

    id = Column(Integer, primary_key=True, index=True)
    program_name = Column(String(140), nullable=False)
    pillar = Column(String(80), nullable=False)
    fact_key = Column(String(160), nullable=False)
    verified_value = Column(Text, nullable=False)
    source_reference = Column(String(260), nullable=False, default="TYCIA Foundation Official Records")
    updated_by_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    article_id = Column(Integer, ForeignKey("articles.id"), nullable=True, index=True)
    actor_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    actor_email = Column(String(255), nullable=False, default="system@tyciafoundation.org")
    actor_role = Column(String(32), nullable=False, default="SYSTEM")
    action = Column(String(80), nullable=False)
    from_status = Column(String(40), nullable=False, default="")
    to_status = Column(String(40), nullable=False, default="")
    details = Column(Text, nullable=False, default="")
    created_at = Column(DateTime(timezone=True), default=utcnow)


class EmailLog(Base):
    __tablename__ = "email_logs"

    id = Column(Integer, primary_key=True, index=True)
    article_id = Column(Integer, ForeignKey("articles.id"), nullable=True, index=True)
    event_type = Column(String(64), nullable=False)
    recipient_email = Column(String(255), nullable=False)
    recipient_role = Column(String(32), nullable=False, default="")
    subject = Column(String(300), nullable=False)
    provider = Column(String(40), nullable=False, default="brevo")
    delivery_status = Column(String(32), nullable=False, default="SENT")
    message_id = Column(String(160), nullable=False, default="")
    preview_text = Column(Text, nullable=False, default="")
    created_at = Column(DateTime(timezone=True), default=utcnow)

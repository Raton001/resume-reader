"""SQLAlchemy models. Every tenant-owned table carries ``organization_id`` for data isolation."""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base
from app.models.base import SoftDelete, Timestamps, UUIDPk, utcnow
from app.models.enums import (
    BatchStatus,
    CandidateStatus,
    DuplicateStatus,
    FileKind,
    FileStatus,
    Role,
)


def _enum_check(column: str, enum) -> CheckConstraint:
    values = ", ".join(f"'{e.value}'" for e in enum)
    return CheckConstraint(f"{column} IN ({values})", name=column)


# --------------------------------------------------------------------------- tenancy / users
class Organization(UUIDPk, Timestamps, SoftDelete, Base):
    __tablename__ = "organizations"

    name: Mapped[str] = mapped_column(String(200), nullable=False)
    slug: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    # Data-protection settings (PDPA): retention of candidate personal data.
    retention_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    default_phone_region: Mapped[str] = mapped_column(String(2), nullable=False, default="MY", server_default="MY")
    ai_extraction_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    privacy_notice: Mapped[str | None] = mapped_column(Text, nullable=True)

    members: Mapped[list["OrganizationMember"]] = relationship(back_populates="organization")


class User(UUIDPk, Timestamps, SoftDelete, Base):
    __tablename__ = "users"
    __table_args__ = (Index("uq_users_email_lower", func.lower(text("email")), unique=True),)

    email: Mapped[str] = mapped_column(String(320), nullable=False)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    password_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    memberships: Mapped[list["OrganizationMember"]] = relationship(back_populates="user")


class OrganizationMember(UUIDPk, Timestamps, Base):
    __tablename__ = "organization_members"
    __table_args__ = (
        UniqueConstraint("organization_id", "user_id", name="uq_org_member"),
        _enum_check("role", Role),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(20), nullable=False, default=Role.RECRUITER)

    organization: Mapped[Organization] = relationship(back_populates="members")
    user: Mapped[User] = relationship(back_populates="memberships")


class UserSession(UUIDPk, Base):
    """Server-side session record; the JWT ``jti`` references this row so sessions can be revoked."""

    __tablename__ = "user_sessions"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ip_address: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(String(400))


class PasswordResetToken(UUIDPk, Base):
    __tablename__ = "password_reset_tokens"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# --------------------------------------------------------------------------- uploads
class UploadBatch(UUIDPk, Timestamps, SoftDelete, Base):
    __tablename__ = "upload_batches"
    __table_args__ = (
        _enum_check("status", BatchStatus),
        Index("ix_upload_batches_org_created", "organization_id", "created_at"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=BatchStatus.ACTIVE)
    ignored_files_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    consent_confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    files: Mapped[list["UploadedFile"]] = relationship(back_populates="batch")
    created_by: Mapped[User | None] = relationship()


class UploadedFile(UUIDPk, Timestamps, SoftDelete, Base):
    __tablename__ = "uploaded_files"
    __table_args__ = (
        _enum_check("status", FileStatus),
        _enum_check("kind", FileKind),
        Index("ix_uploaded_files_batch_status", "batch_id", "kind", "status"),
        Index("ix_uploaded_files_org_status", "organization_id", "status"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    batch_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("upload_batches.id", ondelete="CASCADE"), nullable=False)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("uploaded_files.id", ondelete="SET NULL"), index=True
    )
    kind: Mapped[str] = mapped_column(String(10), nullable=False, default=FileKind.RESUME)
    original_filename: Mapped[str] = mapped_column(String(500), nullable=False)
    archive_path: Mapped[str | None] = mapped_column(String(1000))  # path inside the source archive
    file_type: Mapped[str] = mapped_column(String(10), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    storage_key: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=FileStatus.UPLOADED)
    error_message: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    task_id: Mapped[str | None] = mapped_column(String(100))
    extracted_text: Mapped[str | None] = mapped_column(Text)
    queued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    processing_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    batch: Mapped[UploadBatch] = relationship(back_populates="files")


# --------------------------------------------------------------------------- candidates
class Candidate(UUIDPk, Timestamps, SoftDelete, Base):
    __tablename__ = "candidates"
    __table_args__ = (
        _enum_check("status", CandidateStatus),
        Index("ix_candidates_org_created", "organization_id", "created_at"),
        Index("ix_candidates_org_status", "organization_id", "status"),
        Index("ix_candidates_org_email", "organization_id", "email_normalized"),
        Index("ix_candidates_org_phone", "organization_id", "phone_e164"),
        Index(
            "ix_candidates_name_trgm",
            "full_name",
            postgresql_using="gin",
            postgresql_ops={"full_name": "gin_trgm_ops"},
        ),
        Index(
            "ix_candidates_email_trgm",
            "email_normalized",
            postgresql_using="gin",
            postgresql_ops={"email_normalized": "gin_trgm_ops"},
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    batch_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("upload_batches.id", ondelete="SET NULL"), index=True
    )
    primary_file_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("uploaded_files.id", ondelete="SET NULL"))
    full_name: Mapped[str | None] = mapped_column(String(200))
    email: Mapped[str | None] = mapped_column(String(320))
    email_normalized: Mapped[str | None] = mapped_column(String(320))
    phone: Mapped[str | None] = mapped_column(String(50))  # international display format
    phone_e164: Mapped[str | None] = mapped_column(String(20))
    phone_country_code: Mapped[str | None] = mapped_column(String(8))  # e.g. "+60"
    location: Mapped[str | None] = mapped_column(String(300))
    extraction_confidence: Mapped[float | None] = mapped_column(Float)
    field_confidence: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict, server_default="{}")
    extraction_method: Mapped[str] = mapped_column(String(20), nullable=False, default="rules")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=CandidateStatus.COMPLETED)
    review_notes: Mapped[list | None] = mapped_column(JSONB)
    merged_into_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("candidates.id", ondelete="SET NULL"))
    updated_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))

    primary_file: Mapped[UploadedFile | None] = relationship(foreign_keys=[primary_file_id])
    sources: Mapped[list["CandidateSourceFile"]] = relationship(
        back_populates="candidate", cascade="all, delete-orphan"
    )


class CandidateSourceFile(UUIDPk, Base):
    """Links a candidate to every resume file it was extracted from (kept across merges)."""

    __tablename__ = "candidate_source_files"
    __table_args__ = (UniqueConstraint("candidate_id", "uploaded_file_id", name="uq_candidate_source"),)

    candidate_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("candidates.id", ondelete="CASCADE"), nullable=False, index=True
    )
    uploaded_file_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("uploaded_files.id", ondelete="CASCADE"), nullable=False, index=True
    )
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    merged_from_candidate_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    candidate: Mapped[Candidate] = relationship(back_populates="sources")
    uploaded_file: Mapped[UploadedFile] = relationship()


class ExtractionLog(UUIDPk, Base):
    __tablename__ = "extraction_logs"
    __table_args__ = (Index("ix_extraction_logs_batch", "batch_id", "created_at"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    batch_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("upload_batches.id", ondelete="CASCADE"))
    uploaded_file_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("uploaded_files.id", ondelete="CASCADE"), index=True
    )
    level: Mapped[str] = mapped_column(String(10), nullable=False, default="info")
    stage: Mapped[str] = mapped_column(String(30), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    details: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class DuplicateCandidate(UUIDPk, Timestamps, Base):
    __tablename__ = "duplicate_candidates"
    __table_args__ = (
        UniqueConstraint("candidate_id", "duplicate_of_id", name="uq_duplicate_pair"),
        CheckConstraint("candidate_id <> duplicate_of_id", name="not_self"),
        _enum_check("status", DuplicateStatus),
        Index("ix_duplicates_org_status", "organization_id", "status"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    candidate_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("candidates.id", ondelete="CASCADE"), nullable=False, index=True
    )
    duplicate_of_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("candidates.id", ondelete="CASCADE"), nullable=False, index=True
    )
    match_reasons: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=DuplicateStatus.PENDING)
    resolved_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    candidate: Mapped[Candidate] = relationship(foreign_keys=[candidate_id])
    duplicate_of: Mapped[Candidate] = relationship(foreign_keys=[duplicate_of_id])


class ExportHistory(UUIDPk, Base):
    __tablename__ = "export_history"
    __table_args__ = (Index("ix_export_history_org_created", "organization_id", "created_at"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_key: Mapped[str | None] = mapped_column(String(500))
    scope: Mapped[str] = mapped_column(String(20), nullable=False)
    filters: Mapped[dict | None] = mapped_column(JSONB)
    row_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    created_by: Mapped[User | None] = relationship()


class AuditLog(UUIDPk, Base):
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_logs_org_created", "organization_id", "created_at"),)

    organization_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    entity_type: Mapped[str | None] = mapped_column(String(50))
    entity_id: Mapped[str | None] = mapped_column(String(64))
    ip_address: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(String(400))
    details: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)

    user: Mapped[User | None] = relationship()


__all__ = [
    "AuditLog",
    "Candidate",
    "CandidateSourceFile",
    "DuplicateCandidate",
    "ExportHistory",
    "ExtractionLog",
    "Organization",
    "OrganizationMember",
    "PasswordResetToken",
    "UploadBatch",
    "UploadedFile",
    "User",
    "UserSession",
]

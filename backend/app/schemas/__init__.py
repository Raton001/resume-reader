import uuid
from datetime import date, datetime
from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.models.enums import (
    CampaignStatus,
    CandidateStatus,
    ExportScope,
    FileStatus,
    RecipientStatus,
    Role,
    SmtpSecurity,
)

T = TypeVar("T")


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int


class Message(BaseModel):
    detail: str


# --------------------------------------------------------------------------- auth
class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class ForgotPasswordIn(BaseModel):
    email: EmailStr


class ResetPasswordIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    password: str = Field(min_length=1, max_length=256)


class ChangePasswordIn(BaseModel):
    current_password: str = Field(max_length=256)
    new_password: str = Field(max_length=256)


class OrganizationOut(ORM):
    id: uuid.UUID
    name: str
    slug: str
    retention_days: int | None
    default_phone_region: str
    ai_extraction_enabled: bool
    privacy_notice: str | None


class UserOut(ORM):
    id: uuid.UUID
    email: str
    full_name: str
    is_active: bool
    last_login_at: datetime | None
    created_at: datetime


class MeOut(BaseModel):
    user: UserOut
    organization: OrganizationOut
    role: Role
    csrf_token: str
    ai_available: bool


# --------------------------------------------------------------------------- users / org
class MemberOut(UserOut):
    role: Role


class UserCreateIn(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=200)
    password: str = Field(max_length=256)
    role: Role = Role.RECRUITER


class UserUpdateIn(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=200)
    role: Role | None = None
    is_active: bool | None = None


class OrganizationUpdateIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    retention_days: int | None = Field(default=None, ge=1, le=3650)
    clear_retention: bool = False
    default_phone_region: str | None = Field(default=None, min_length=2, max_length=2)
    ai_extraction_enabled: bool | None = None
    privacy_notice: str | None = Field(default=None, max_length=10_000)

    @field_validator("default_phone_region")
    @classmethod
    def _upper(cls, v: str | None) -> str | None:
        return v.upper() if v else v


# --------------------------------------------------------------------------- uploads
class UploadedFileOut(ORM):
    id: uuid.UUID
    batch_id: uuid.UUID
    parent_id: uuid.UUID | None
    kind: str
    original_filename: str
    archive_path: str | None
    file_type: str
    size_bytes: int
    status: FileStatus
    error_message: str | None
    attempts: int
    created_at: datetime
    processed_at: datetime | None
    candidate_id: uuid.UUID | None = None


class BatchCounts(BaseModel):
    total: int = 0
    uploaded: int = 0
    queued: int = 0
    processing: int = 0
    completed: int = 0
    needs_review: int = 0
    failed: int = 0
    cancelled: int = 0
    pending: int = 0
    archives_pending: int = 0
    progress: float = 0.0


class BatchOut(ORM):
    id: uuid.UUID
    name: str
    status: str
    ignored_files_count: int
    created_at: datetime
    completed_at: datetime | None
    created_by_name: str | None = None
    archive_filenames: list[str] = []
    counts: BatchCounts = BatchCounts()


class UploadResult(BaseModel):
    batch: BatchOut
    accepted: list[UploadedFileOut]
    rejected: list[dict]


class LogOut(ORM):
    id: uuid.UUID
    uploaded_file_id: uuid.UUID | None
    level: str
    stage: str
    message: str
    created_at: datetime


# --------------------------------------------------------------------------- candidates
class CandidateOut(ORM):
    id: uuid.UUID
    batch_id: uuid.UUID | None
    full_name: str | None
    email: str | None
    phone: str | None
    phone_e164: str | None
    phone_country_code: str | None
    location: str | None
    extraction_confidence: float | None
    field_confidence: dict
    extraction_method: str
    status: CandidateStatus
    review_notes: list | None
    resume_filename: str | None = None
    resume_file_type: str | None = None
    created_at: datetime
    updated_at: datetime
    processed_at: datetime | None = None
    duplicate_count: int = 0


class SourceFileOut(BaseModel):
    id: uuid.UUID
    original_filename: str
    archive_path: str | None
    file_type: str
    is_primary: bool
    created_at: datetime


class CandidateDetailOut(CandidateOut):
    sources: list[SourceFileOut] = []
    extracted_text: str | None = None


class CandidateUpdateIn(BaseModel):
    full_name: str | None = Field(default=None, max_length=200)
    email: str | None = Field(default=None, max_length=320)
    phone: str | None = Field(default=None, max_length=50)
    location: str | None = Field(default=None, max_length=300)
    status: CandidateStatus | None = None


class BulkIdsIn(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=10_000)


class CandidateFilters(BaseModel):
    q: str | None = None
    name: str | None = None
    email: str | None = None
    phone: str | None = None
    status: CandidateStatus | None = None
    batch_id: uuid.UUID | None = None
    date_from: date | None = None
    date_to: date | None = None
    duplicates_only: bool = False


# --------------------------------------------------------------------------- duplicates
class DuplicateOut(BaseModel):
    id: uuid.UUID
    status: str
    match_reasons: list[str]
    created_at: datetime
    candidate: CandidateOut
    duplicate_of: CandidateOut


class MergeIn(BaseModel):
    primary_id: uuid.UUID
    secondary_ids: list[uuid.UUID] = Field(min_length=1, max_length=50)
    # Optional overrides for the merged record's field values.
    full_name: str | None = None
    email: str | None = None
    phone: str | None = None
    location: str | None = None


class DuplicateResolveIn(BaseModel):
    action: Literal["dismiss"]


class DetectDuplicatesOut(BaseModel):
    new_pairs: int


# --------------------------------------------------------------------------- exports
class ExportIn(BaseModel):
    scope: ExportScope = ExportScope.ALL
    candidate_ids: list[uuid.UUID] | None = Field(default=None, max_length=100_000)
    filters: CandidateFilters | None = None
    batch_id: uuid.UUID | None = None


class ExportOut(ORM):
    id: uuid.UUID
    filename: str
    scope: str
    row_count: int
    size_bytes: int
    created_at: datetime
    expires_at: datetime | None
    created_by_name: str | None = None
    available: bool = True


# --------------------------------------------------------------------------- dashboard
class DashboardStats(BaseModel):
    total_resumes: int
    processed: int
    failed: int
    pending: int
    total_candidates: int
    duplicate_candidates: int
    needs_review: int
    success_rate: float
    activity: list[dict]
    recent_batches: list[BatchOut]
    recent_candidates: list[CandidateOut]


class AuditOut(ORM):
    id: uuid.UUID
    action: str
    entity_type: str | None
    entity_id: str | None
    ip_address: str | None
    details: dict | None
    created_at: datetime
    user_email: str | None = None


# --------------------------------------------------------------------------- email campaigns
class SmtpAccountOut(ORM):
    id: uuid.UUID
    label: str
    host: str
    port: int
    security: SmtpSecurity
    username: str
    from_email: str
    from_name: str | None
    reply_to: str | None
    daily_limit: int
    is_active: bool
    last_tested_at: datetime | None
    last_test_ok: bool | None
    last_error: str | None
    created_at: datetime
    sent_last_24h: int = 0


class SmtpAccountUpdateIn(BaseModel):
    label: str | None = Field(None, min_length=1, max_length=200)
    from_name: str | None = Field(None, max_length=200)
    reply_to: EmailStr | None = None
    daily_limit: int | None = Field(None, ge=1, le=100_000)
    is_active: bool | None = None
    password: str | None = Field(None, min_length=1, max_length=1000)


class ImportRowError(BaseModel):
    row: int
    error: str


class SmtpImportResult(BaseModel):
    created: int
    updated: int
    errors: list[ImportRowError]
    accounts: list[SmtpAccountOut]


class SmtpTestResult(BaseModel):
    ok: bool
    error: str | None
    account: SmtpAccountOut


class CampaignOut(ORM):
    id: uuid.UUID
    name: str
    source_filename: str | None
    columns: list[str]
    subject_template: str
    body_template: str
    status: CampaignStatus
    status_reason: str | None
    smtp_account_id: uuid.UUID | None
    smtp_account_label: str | None = None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    created_by_name: str | None = None
    counts: dict[str, int] = Field(default_factory=dict)


class CampaignUpdateIn(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    subject_template: str | None = Field(None, max_length=998)
    body_template: str | None = Field(None, max_length=50_000)
    smtp_account_id: uuid.UUID | None = None


class RecipientOut(ORM):
    id: uuid.UUID
    row_number: int
    email: str
    name: str | None
    company: str | None
    position: str | None
    status: RecipientStatus
    error: str | None
    attempts: int
    sent_at: datetime | None


class PreviewIn(BaseModel):
    subject_template: str = Field(max_length=998)
    body_template: str = Field(max_length=50_000)
    index: int = Field(0, ge=0)  # n-th sendable recipient, in spreadsheet order


class PreviewOut(BaseModel):
    subject: str
    body: str
    to_email: str | None
    to_name: str | None
    row_number: int | None
    index: int
    total: int
    missing: list[str]   # placeholders without a value (and no fallback) for this recipient
    unknown: list[str]   # placeholders that match no column at all


class TestSendIn(BaseModel):
    to: EmailStr | None = None  # defaults to the signed-in user's own address
    index: int = Field(0, ge=0)

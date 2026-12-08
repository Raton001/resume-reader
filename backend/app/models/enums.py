from enum import StrEnum


class Role(StrEnum):
    SUPER_ADMIN = "super_admin"
    ADMIN = "admin"
    RECRUITER = "recruiter"


ROLE_RANK = {Role.RECRUITER: 1, Role.ADMIN: 2, Role.SUPER_ADMIN: 3}


class FileStatus(StrEnum):
    UPLOADED = "uploaded"
    QUEUED = "queued"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    NEEDS_REVIEW = "needs_review"
    CANCELLED = "cancelled"


PENDING_STATUSES = (FileStatus.UPLOADED, FileStatus.QUEUED, FileStatus.PROCESSING)
DONE_STATUSES = (FileStatus.COMPLETED, FileStatus.FAILED, FileStatus.NEEDS_REVIEW, FileStatus.CANCELLED)


class FileKind(StrEnum):
    RESUME = "resume"
    ARCHIVE = "archive"


class FileType(StrEnum):
    PDF = "pdf"
    DOC = "doc"
    DOCX = "docx"
    TXT = "txt"
    ZIP = "zip"
    RAR = "rar"


RESUME_TYPES = {FileType.PDF, FileType.DOC, FileType.DOCX, FileType.TXT}
ARCHIVE_TYPES = {FileType.ZIP, FileType.RAR}


class BatchStatus(StrEnum):
    ACTIVE = "active"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class CandidateStatus(StrEnum):
    COMPLETED = "completed"
    NEEDS_REVIEW = "needs_review"


class DuplicateStatus(StrEnum):
    PENDING = "pending"
    MERGED = "merged"
    DISMISSED = "dismissed"


class ExportScope(StrEnum):
    ALL = "all"
    SELECTED = "selected"
    FILTERED = "filtered"
    COMPLETED = "completed"
    NEEDS_REVIEW = "needs_review"
    BATCH = "batch"


class SmtpSecurity(StrEnum):
    STARTTLS = "starttls"  # plain connection upgraded with STARTTLS (usually port 587)
    SSL = "ssl"            # implicit TLS (usually port 465)
    NONE = "none"


class CampaignStatus(StrEnum):
    DRAFT = "draft"
    SENDING = "sending"
    PAUSED = "paused"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class RecipientStatus(StrEnum):
    PENDING = "pending"
    SENDING = "sending"  # claimed by a worker; guards against sending the same email twice
    SENT = "sent"
    FAILED = "failed"
    SKIPPED = "skipped"

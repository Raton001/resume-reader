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

export type Role = "super_admin" | "admin" | "recruiter";
export type FileStatus = "uploaded" | "queued" | "processing" | "completed" | "failed" | "needs_review" | "cancelled";
export type CandidateStatus = "completed" | "needs_review";
export type ExportScope = "all" | "selected" | "filtered" | "completed" | "needs_review" | "batch";

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

export interface Organization {
  id: string;
  name: string;
  slug: string;
  retention_days: number | null;
  default_phone_region: string;
  ai_extraction_enabled: boolean;
  privacy_notice: string | null;
}

export interface User {
  id: string;
  email: string;
  full_name: string;
  is_active: boolean;
  last_login_at: string | null;
  created_at: string;
}

export interface Member extends User {
  role: Role;
}

export interface Me {
  user: User;
  organization: Organization;
  role: Role;
  csrf_token: string;
  ai_available: boolean;
}

export interface BatchCounts {
  total: number;
  uploaded: number;
  queued: number;
  processing: number;
  completed: number;
  needs_review: number;
  failed: number;
  cancelled: number;
  pending: number;
  archives_pending: number;
  progress: number;
}

export interface Batch {
  id: string;
  name: string;
  status: "active" | "completed" | "cancelled";
  ignored_files_count: number;
  created_at: string;
  completed_at: string | null;
  created_by_name: string | null;
  archive_filenames: string[];
  counts: BatchCounts;
}

export interface UploadedFile {
  id: string;
  batch_id: string;
  parent_id: string | null;
  kind: "resume" | "archive";
  original_filename: string;
  archive_path: string | null;
  file_type: string;
  size_bytes: number;
  status: FileStatus;
  error_message: string | null;
  attempts: number;
  created_at: string;
  processed_at: string | null;
  candidate_id: string | null;
}

export interface UploadResult {
  batch: Batch;
  accepted: UploadedFile[];
  rejected: { filename: string; reason: string }[];
}

export interface LogEntry {
  id: string;
  uploaded_file_id: string | null;
  level: "info" | "warning" | "error";
  stage: string;
  message: string;
  created_at: string;
}

export interface FieldConfidence {
  full_name?: number;
  email?: number;
  phone?: number;
  location?: number;
}

export interface Candidate {
  id: string;
  batch_id: string | null;
  full_name: string | null;
  email: string | null;
  phone: string | null;
  phone_e164: string | null;
  phone_country_code: string | null;
  location: string | null;
  extraction_confidence: number | null;
  field_confidence: FieldConfidence;
  extraction_method: string;
  status: CandidateStatus;
  review_notes: string[] | null;
  resume_filename: string | null;
  resume_file_type: string | null;
  created_at: string;
  updated_at: string;
  processed_at: string | null;
  duplicate_count: number;
}

export interface SourceFile {
  id: string;
  original_filename: string;
  archive_path: string | null;
  file_type: string;
  is_primary: boolean;
  created_at: string;
}

export interface CandidateDetail extends Candidate {
  sources: SourceFile[];
}

export interface CandidateFilters {
  q?: string;
  name?: string;
  email?: string;
  phone?: string;
  status?: CandidateStatus;
  batch_id?: string;
  date_from?: string;
  date_to?: string;
  duplicates_only?: boolean;
}

export interface Duplicate {
  id: string;
  status: "pending" | "merged" | "dismissed";
  match_reasons: ("email" | "phone")[];
  created_at: string;
  candidate: Candidate;
  duplicate_of: Candidate;
}

export interface ExportRecord {
  id: string;
  filename: string;
  scope: ExportScope;
  row_count: number;
  size_bytes: number;
  created_at: string;
  expires_at: string | null;
  created_by_name: string | null;
  available: boolean;
}

export interface DashboardStats {
  total_resumes: number;
  processed: number;
  failed: number;
  pending: number;
  total_candidates: number;
  duplicate_candidates: number;
  needs_review: number;
  success_rate: number;
  activity: { date: string; processed: number; failed: number; needs_review: number }[];
  recent_batches: Batch[];
  recent_candidates: Candidate[];
}

export interface AuditEntry {
  id: string;
  action: string;
  entity_type: string | null;
  entity_id: string | null;
  ip_address: string | null;
  details: Record<string, unknown> | null;
  created_at: string;
  user_email: string | null;
}

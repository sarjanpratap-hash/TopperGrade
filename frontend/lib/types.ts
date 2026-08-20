/**
 * Shared TypeScript types for TopperGrade frontend API responses.
 */

// ─── Auth ─────────────────────────────────────────────────────────────────────

export type UserRole = "teacher" | "student" | "admin";

export interface User {
  id: string;
  name: string;
  email: string;
  role: UserRole;
  is_active: boolean;
  is_verified: boolean;
  created_at: string;
  updated_at: string;
}

export interface LoginUser {
  email: string;
  role: UserRole;
}

export interface LoginResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
  user: LoginUser;
}

export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
}

// ─── Upload ───────────────────────────────────────────────────────────────────

export interface SheetUploadItem {
  id: string;
  original_filename: string;
  stored_filename: string;
  file_size_kb: number;
  status: string;
}

export interface SheetUploadError {
  filename: string;
  reason: string;
}

export interface BulkSheetUploadResponse {
  total_received: number;
  success_count: number;
  failed_count: number;
  uploaded: SheetUploadItem[];
  errors: SheetUploadError[];
  message?: string;
}

// ─── Teacher ──────────────────────────────────────────────────────────────────

export interface GradeDistributionEntry {
  grade: string;
  count: number;
  percentage?: number;
}

export interface TopicWeakItem {
  topic: string;
  subject?: string;
  chapter?: string;
  weak_count: number;
}

export interface TopicStrongItem {
  topic: string;
  subject?: string;
  accuracy_pct: number;
}

export interface TopicTrendItem {
  topic: string;
  delta_pct: number;
}

export interface StudentTopicBreakdown {
  student_key: string;
  student_name: string;
  roll_number?: string | null;
  topics: TopicWeakItem[];
}

export interface TopicAnalyticsSummary {
  most_incorrect_topic?: string | null;
  most_incorrect_count?: number;
  most_improved_topic?: string | null;
  most_improved_delta?: number;
  average_topic_accuracy_pct?: number;
  weak_topics?: TopicWeakItem[];
  strong_topics?: TopicStrongItem[];
  improvement_trend?: TopicTrendItem[];
  students?: StudentTopicBreakdown[];
}

export interface TeacherStats {
  total_students?: number;
  total_exams?: number;
  total_sheets?: number;
  total_uploads?: number;
  pending_evaluations?: number;
  average_score?: number;
  average_class_marks?: number;
  pass_rate_pct?: number;
  completed_evaluations?: number;
  /** Live from ManualEvaluation — drives pie/bar charts on dashboard */
  grade_distribution?: GradeDistributionEntry[];
  topic_analytics?: TopicAnalyticsSummary;
}

export interface SheetEvaluationDetail {
  id: string;
  original_filename: string;
  display_name?: string | null;
  file_type: string;
  is_pdf: boolean;
  subject: string;
  class_name: string;
  student_name?: string | null;
  roll_number?: string | null;
  section?: string | null;
  student_email?: string | null;
  extracted_student_info?: {
    student_name?: string;
    roll_number?: string;
    class_name?: string;
    section?: string;
    email?: string;
    confidence?: Record<string, number>;
    source?: Record<string, string>;
  } | null;
  upload_status: string;
  ocr_status: string;
  grading_status: string;
  marks?: number | null;
  max_marks?: number | null;
  percentage?: number | null;
  grade?: string | null;
  uploaded_at: string;
  graded_at?: string | null;
  teacher_comment?: string | null;
  file_url: string;
  static_url: string;
}

export interface TeacherResultRow {
  id: string;
  sheet_id?: string;
  original_filename: string;
  /** Human-friendly label. "Student — Exam" when evaluation saved, else original_filename. */
  display_name?: string;
  student_name?: string;
  roll_number?: string;
  exam_name?: string;
  subject?: string;
  class_name?: string;
  marks?: number;
  max_marks?: number;
  percentage?: number;
  grade?: string;
  grading_status?: string;
  uploaded_at?: string;
  graded_at?: string;
}

// ─── Student ──────────────────────────────────────────────────────────────────

export interface StudentProfile {
  name?: string;
  roll_number?: string;
  class_name?: string;
  email?: string;
}

export interface StudentStats {
  total_exams?: number;
  average_percentage?: number;
  best_grade?: string;
  pending_results?: number;
}

export interface StudentResultSummary {
  id: string;
  exam_name: string;
  subject: string;
  exam_date?: string;
  marks?: number;
  max_marks?: number;
  percentage?: number;
  grade?: string;
}

export interface StudentDashboard {
  stats?: StudentStats;
  profile?: StudentProfile;
  recent_results?: StudentResultSummary[];
}

export interface SubjectMarkEntry {
  subject: string;
  average_pct: number;
}

export interface PerformanceTrendEntry {
  label: string;
  percentage: number;
}

export interface StudentPerformanceResponse {
  subject_marks?: SubjectMarkEntry[];
  performance_trend?: PerformanceTrendEntry[];
}

// ─── Admin ────────────────────────────────────────────────────────────────────

export interface AdminStats {
  total_users?: number;
  total_teachers?: number;
  total_students?: number;
  total_uploaded_sheets?: number;
  total_evaluated_sheets?: number;
  pending_evaluations?: number;
  ocr_calls_this_month?: number;
  average_marks_percentage?: number;
  monthly_revenue_inr?: number;
  total_revenue_inr?: number;
  cached?: boolean;
}

export interface AdminActivity {
  id?: string;
  title?: string;
  description?: string;
  created_at?: string;
  timestamp?: string;
  type?: string;
}

export interface DailyUploadEntry {
  date: string;
  uploads: number;
  evaluated: number;
}

export interface RevenueTrendEntry {
  month: string;
  revenue_inr: number;
}

export interface AdminDashboardResponse {
  stats?: AdminStats;
  grade_distribution?: GradeDistributionEntry[];
  daily_uploads?: DailyUploadEntry[];
  revenue_trend?: RevenueTrendEntry[];
  recent_activities?: AdminActivity[];
}

// ─── Manual Evaluation ────────────────────────────────────────────────────────

export type QuestionStatus = "correct" | "partial" | "incorrect" | "";

export interface QuestionItem {
  number: number;
  max_marks: number;
  awarded: number;
  feedback: string;
  teacher_notes: string;
  status: QuestionStatus;
}

export interface ManualEvaluation {
  id: string;
  sheet_id: string;
  teacher_id?: string | null;
  student_name?: string | null;
  roll_number?: string | null;
  class_name?: string | null;
  section?: string | null;
  subject?: string | null;
  exam_name?: string | null;
  teacher_name?: string | null;
  teacher_email?: string | null;
  student_email?: string | null;
  evaluation_date?: string | null;
  exam_id?: string | null;
  evaluation_job_id?: string | null;
  upload_date?: string | null;
  ai_status?: string | null;
  questions: QuestionItem[];
  total_awarded: number;
  total_max: number;
  percentage: number;
  grade: string;
  pass_fail: string;
  status: "draft" | "saved";
  notes?: string | null;
  created_at: string;
  updated_at: string;
}

export interface ManualEvaluationSave {
  sheet_id: string;
  student_name?: string | null;
  roll_number?: string | null;
  class_name?: string | null;
  section?: string | null;
  subject?: string | null;
  exam_name?: string | null;
  teacher_name?: string | null;
  teacher_email?: string | null;
  student_email?: string | null;
  evaluation_date?: string | null;
  questions: QuestionItem[];
  notes?: string | null;
  status: "draft" | "saved";
}

export interface ManualEvaluationSaveResponse {
  message: string;
  evaluation: ManualEvaluation;
}

export interface ManualEvaluationListItem {
  id: string;
  sheet_id: string;
  student_name?: string | null;
  roll_number?: string | null;
  exam_name?: string | null;
  subject?: string | null;
  class_name?: string | null;
  upload_date?: string | null;
  status: "draft" | "saved";
  evaluation_job_id?: string | null;
  ai_status?: string | null;
}

export interface ManualEvaluationListResponse {
  total: number;
  page: number;
  page_size: number;
  pages: number;
  items: ManualEvaluationListItem[];
}

// ─── Results (shared) ─────────────────────────────────────────────────────────

export interface ExamResultSummary {
  id: string;
  exam_name: string;
  subject: string;
  exam_date?: string;
  marks?: number;
  max_marks?: number;
  percentage?: number;
  grade?: string;
}

// ─── Subscription ─────────────────────────────────────────────────────────────

export type PlanTier = "free" | "starter" | "pro" | "enterprise";

export interface PlanFeatures {
  answer_sheets_per_month?: number;
  bulk_upload_enabled?: boolean;
  export_enabled?: boolean;
  email_results_enabled?: boolean;
  analytics_enabled?: boolean;
  priority_support?: boolean;
}

export interface Plan {
  id: string;
  tier: PlanTier;
  name: string;
  price_monthly?: number;
  price_monthly_inr?: number;
  price_annual_inr?: number;
  features?: PlanFeatures;
}

export interface SubscriptionUsage {
  sheets_used?: number;
  sheets_limit?: number;
  ocr_used?: number;
  ocr_limit?: number;
  answer_sheets_used?: number;
  answer_sheets_limit?: number;
  ocr_calls_used?: number;
  ocr_calls_limit?: number;
  ai_grading_calls_used?: number;
  ai_grading_calls_limit?: number;
  billing_cycle_end?: string;
  days_remaining?: number;
}

export interface Subscription {
  id?: string;
  status?: string;
  billing_interval?: "monthly" | "annual";
  billing_cycle_end?: string;
  plan?: Plan;
  usage?: SubscriptionUsage;
  current_period_end?: string;
}

// ─── Exam Management ──────────────────────────────────────────────────────────

export type ExamStatus        = "draft" | "active" | "ready" | "archived";
export type ExamPipelineStage =
  | "draft"
  | "question_paper_uploaded"
  | "pdf_uploaded"
  | "ocr_complete"
  | "questions_extracted"
  | "answers_pending"
  | "answers_extracted"
  | "ready";
export type ExamDifficulty    = "easy" | "medium" | "hard";
export type OcrStatus         = "pending" | "running" | "completed" | "failed";

/** Full question response from API */
export interface ExamQuestion {
  id: string;
  exam_id: string;
  question_number: number;
  question_text?: string | null;
  correct_answer: string;
  max_marks: number;
  notes?: string | null;
  keywords?: string | null;       // JSON array string, e.g. '["force","mass"]'
  difficulty: ExamDifficulty;
  teacher_notes?: string | null;
  page_number?: number | null;    // PDF page (1-based) where the question appears
  ocr_confidence?: number | null; // 0–100; null = not from OCR
  created_at: string;
  updated_at: string;
}

/** Question payload used for create / update */
export interface ExamQuestionItem {
  question_number: number;
  question_text?: string | null;
  correct_answer: string;
  max_marks: number;
  notes?: string | null;
  keywords?: string | null;
  difficulty?: ExamDifficulty;
  teacher_notes?: string | null;
  page_number?: number | null;
  ocr_confidence?: number | null;
}

export interface ExamListItem {
  id: string;
  exam_name: string;
  subject: string;
  class_name: string;
  total_marks: number;
  academic_year: string;
  status: ExamStatus;
  pipeline_stage: ExamPipelineStage;
  has_answer_key: boolean;
  has_question_paper?: boolean;
  ocr_status: OcrStatus;
  question_count: number;
  created_at: string;
  updated_at: string;
}

export interface ExamDetail extends ExamListItem {
  teacher_id: string;
  instructions?: string | null;
  answer_key_original?: string | null;
  answer_key_pages?: number | null;
  question_paper_original?: string | null;
  question_paper_pages?: number | null;
  questions: ExamQuestion[];
}

export interface ExamListResponse {
  total: number;
  page: number;
  page_size: number;
  pages: number;
  exams: ExamListItem[];
}

export interface ExamCreate {
  exam_name: string;
  subject: string;
  class_name: string;
  total_marks: number;
  academic_year: string;
  instructions?: string;
  questions?: ExamQuestionItem[];
}

export interface ExamUpdate {
  exam_name?: string;
  subject?: string;
  class_name?: string;
  total_marks?: number;
  academic_year?: string;
  instructions?: string | null;
  status?: ExamStatus;
  pipeline_stage?: ExamPipelineStage;
  questions?: ExamQuestionItem[];
}

export interface OcrResponse {
  exam: ExamDetail;
  pages_detected: number;
  questions_created: number;
  message: string;
}

// ─── AI Evaluation Pipeline ───────────────────────────────────────────────────

export type EvaluationJobStatus =
  | "uploaded"
  | "ocr_processing"
  | "ocr_complete"
  | "ai_evaluating"
  | "ready_for_review"
  | "needs_teacher_review"
  | "completed"
  | "failed";

export interface EvalQuestionResult {
  question_number: number;
  max_marks:       number;
  awarded_marks:   number;
  correct_answer:  string;
  student_answer:  string;
  feedback:        string;
  confidence:      number;
  mapping_confidence?: number;
  needs_teacher_review?: boolean;
}

export interface EvalJobListItem {
  id:                string;
  exam_id:           string;
  exam_name?:        string | null;
  student_name?:     string | null;
  student_roll?:     string | null;
  original_filename?: string | null;
  display_name?:     string | null;
  total_marks?:      number | null;
  max_marks?:        number | null;
  percentage?:       number | null;
  grade?:            string | null;
  pass_fail?:        string | null;
  status:            EvaluationJobStatus;
  created_at:        string;
  updated_at:        string;
}

export interface EvalJobDetail extends EvalJobListItem {
  teacher_id:      string;
  student_class?:  string | null;
  student_section?: string | null;
  error_message?:  string | null;
  question_results?: EvalQuestionResult[] | null;
  manual_evaluation_id?: string | null;
  display_name?:             string | null;
  sheet_id?:             string | null;
  subject?:              string | null;
}

export interface EvalJobListResponse {
  total:     number;
  page:      number;
  page_size: number;
  pages:     number;
  jobs:      EvalJobListItem[];
}

export interface EvalJobUpdate {
  student_name?:     string | null;
  student_roll?:     string | null;
  student_class?:    string | null;
  student_section?:  string | null;
  question_results?: EvalQuestionResult[];
  status?:           EvaluationJobStatus;
}

export interface EvalRunResponse {
  message: string;
  job:     EvalJobDetail;
}

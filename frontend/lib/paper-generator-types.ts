/** Types for AI Exam Paper Generator */

export type PaperBoard = "CBSE" | "ICSE" | "State Board" | "University" | "Other";
export type PaperDifficultyPreset = "easy" | "balanced" | "hard" | "competitive" | "custom";
export type PaperStatus = "draft" | "generating" | "ready" | "published";

export const EXAM_TYPES = [
  "Quiz", "Weekly Test", "Monthly Test", "Unit Test", "Half Yearly",
  "Annual Examination", "Mid Semester", "End Semester", "Practical",
  "Assignment", "Competitive", "Custom",
] as const;

export const QUESTION_TYPE_OPTIONS = [
  { id: "mcq", label: "MCQ" },
  { id: "true_false", label: "True / False" },
  { id: "fill_blank", label: "Fill Blank" },
  { id: "short_answer", label: "Short Answer" },
  { id: "long_answer", label: "Long Answer" },
  { id: "case_study", label: "Case Study" },
  { id: "assertion_reason", label: "Assertion Reason" },
  { id: "diagram", label: "Diagram" },
  { id: "programming", label: "Programming" },
  { id: "numerical", label: "Numerical" },
  { id: "essay", label: "Essay" },
] as const;

export const BLOOM_LEVELS = [
  "remember", "understand", "apply", "analyze", "evaluate", "create",
] as const;

export const GENERATION_RULES_DEFAULT: Record<string, boolean> = {
  generate_new_questions: true,
  cover_complete_syllabus: true,
  avoid_duplicate_concepts: true,
  include_hots: true,
  include_competency: true,
  include_application: true,
  follow_previous_pattern: true,
  balance_chapter_weightage: true,
  balance_difficulty: true,
  generate_answer_key: true,
  generate_marking_scheme: true,
  generate_keywords: true,
  generate_model_answers: true,
  generate_stepwise_marking: true,
  estimate_solving_time: true,
};

export interface QuestionTypeSpec {
  type: string;
  count: number;
  marks_each: number;
  total: number;
}

export interface GeneratedQuestionItem {
  id?: string;
  question_number: number;
  section?: string | null;
  question_type: string;
  question_text: string;
  correct_answer?: string | null;
  model_answer?: string | null;
  marking_scheme?: string | null;
  keywords?: string[] | null;
  bloom_level?: string | null;
  difficulty: string;
  unit?: string | null;
  chapter?: string | null;
  topic?: string | null;
  max_marks: number;
  estimated_minutes?: number | null;
  sort_order: number;
}

export interface PaperListItem {
  id: string;
  exam_name: string;
  subject: string;
  class_name: string;
  exam_type: string;
  status: PaperStatus;
  wizard_step: number;
  syllabus_ready: boolean;
  quality_score?: number | null;
  question_count: number;
  max_marks: number;
  created_at: string;
  updated_at: string;
}

export interface SyllabusStructure {
  units: Array<{
    name: string;
    chapters: Array<{
      name: string;
      topics: Array<{ name: string; learning_outcomes?: string[]; weightage?: number }>;
      weightage?: number;
    }>;
    weightage?: number;
  }>;
  raw_topic_list: string[];
}

export interface PaperDetail {
  id: string;
  teacher_id: string;
  school_name?: string | null;
  board: string;
  class_name: string;
  subject: string;
  exam_name: string;
  exam_type: string;
  academic_year: string;
  exam_date?: string | null;
  duration_minutes?: number | null;
  max_marks: number;
  passing_marks?: number | null;
  language: string;
  difficulty_preset: string;
  difficulty_custom?: Record<string, number> | null;
  bloom_distribution?: Record<string, number> | null;
  question_types: QuestionTypeSpec[];
  generation_rules: Record<string, boolean>;
  wizard_step: number;
  status: PaperStatus;
  syllabus_ready: boolean;
  quality_score?: number | null;
  quality_report?: QualityCheckResult | null;
  current_version: number;
  linked_exam_id?: string | null;
  syllabus?: {
    id: string;
    original_filename: string;
    file_type: string;
    page_count: number;
    status: string;
    structure?: SyllabusStructure | null;
  } | null;
  previous_papers: Array<{
    id: string;
    original_filename: string;
    file_type: string;
    page_count: number;
    status: string;
  }>;
  questions: GeneratedQuestionItem[];
  created_at: string;
  updated_at: string;
}

export interface QualityCheckResult {
  score: number;
  chapters_covered: boolean;
  difficulty_match: boolean;
  marks_correct: boolean;
  numbering_sequential: boolean;
  no_duplicates: boolean;
  no_repeated_concepts: boolean;
  no_outdated_topics: boolean;
  pattern_followed: boolean;
  suggestions: string[];
  details: Record<string, unknown>;
}

export interface PaperCreatePayload {
  school_name?: string;
  board: string;
  class_name: string;
  subject: string;
  exam_name: string;
  exam_type: string;
  academic_year: string;
  exam_date?: string;
  duration_minutes?: number;
  max_marks: number;
  passing_marks?: number;
  language: string;
}

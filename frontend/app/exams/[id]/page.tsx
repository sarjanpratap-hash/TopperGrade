"use client";

/**
 * /exams/[id] — Answer Key Management workspace.
 *
 * Features
 * --------
 * • Full PDF viewer with prev/next, zoom, fit-width, and page-jump from questions
 * • Mock OCR → auto-populates answers with confidence scores
 * • OCR confidence badges (green / amber / red) + low-confidence flags
 * • Preserve manually-edited questions across OCR re-runs
 * • Marks synchronisation: auto-sum, "Sync Total" button, per-question cap warning
 * • Auto-save with 5-second debounce and "Saved" indicator
 * • Unsaved-changes warning via beforeunload
 * • Separate inline error zones (PDF / save / OCR / key-upload) — no global red banner
 * • Validation summary: configured questions, missing answers, marks balance
 * • Pipeline progress badges
 * • Exam status selector (Draft / Active / Ready / Archived)
 */

import {
  useCallback, useEffect, useMemo, useRef, useState,
} from "react";
import { useParams } from "next/navigation";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import dynamic from "next/dynamic";
import {
  ArrowLeft, Plus, Trash2, Save, Upload, FileText,
  Loader2, X, CheckCircle2, BookOpen, Cpu, AlertTriangle,
  ChevronDown, ChevronRight, Tag, RefreshCw, Clock,
} from "lucide-react";
import Link from "next/link";
import { examApi } from "@/lib/api";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type {
  ExamDetail, ExamQuestionItem, ExamDifficulty,
  ExamStatus, ExamPipelineStage,
} from "@/lib/types";

// ─── Lazy-load PdfViewer (SSR-unsafe) ────────────────────────────────────────

const PdfViewer = dynamic(() => import("@/components/pdf/PdfViewer"), {
  ssr: false,
  loading: () => (
    <div className="flex min-h-[300px] items-center justify-center rounded-xl border bg-muted/20">
      <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
    </div>
  ),
});

// ─── Pipeline stage definitions ───────────────────────────────────────────────

const PIPELINE_STAGES: Array<{ key: ExamPipelineStage; label: string }> = [
  { key: "draft",                   label: "Draft" },
  { key: "question_paper_uploaded", label: "Question Paper" },
  { key: "questions_extracted",     label: "Questions" },
  { key: "pdf_uploaded",            label: "Answer Key" },
  { key: "answers_extracted",       label: "Answers Mapped" },
  { key: "ready",                   label: "Ready for AI" },
];

const STAGE_ORDER: Record<string, number> = {
  draft: 0,
  question_paper_uploaded: 1,
  pdf_uploaded: 2,
  ocr_complete: 2,
  answers_pending: 3,
  questions_extracted: 3,
  answers_extracted: 4,
  ready: 5,
};

// ─── Confidence helpers ───────────────────────────────────────────────────────

function getConfidenceLevel(v: number | null | undefined): "high" | "medium" | "low" | null {
  if (v == null) return null;
  if (v >= 80)   return "high";
  if (v >= 50)   return "medium";
  return "low";
}

function ConfidenceBadge({ value }: { value: number | null | undefined }) {
  const level = getConfidenceLevel(value);
  if (!level) return null;
  const styles = {
    high:   "bg-green-50 text-green-700 border-green-200",
    medium: "bg-amber-50 text-amber-700 border-amber-200",
    low:    "bg-red-50 text-red-700 border-red-200 font-semibold",
  };
  const labels = { high: "✓ High", medium: "~ Med", low: "⚠ Low" };
  return (
    <span className={`inline-flex items-center px-1.5 py-0.5 rounded text-[10px] border ${styles[level]}`}>
      {labels[level]} {Math.round(value!)}%
    </span>
  );
}

// ─── Keyword helpers ──────────────────────────────────────────────────────────

function parseKeywords(raw: string | null | undefined): string[] {
  if (!raw) return [];
  try { return JSON.parse(raw) as string[]; }
  catch { return raw.split(",").map((k) => k.trim()).filter(Boolean); }
}

function keywordsToJson(csv: string): string | null {
  const arr = csv.split(",").map((k) => k.trim()).filter(Boolean);
  return arr.length ? JSON.stringify(arr) : null;
}

// ─── Difficulty options ───────────────────────────────────────────────────────

const DIFFICULTY_OPTIONS: Array<{ value: ExamDifficulty; label: string; cls: string }> = [
  { value: "easy",   label: "Easy",   cls: "text-green-700 bg-green-50 border-green-200" },
  { value: "medium", label: "Medium", cls: "text-amber-700 bg-amber-50 border-amber-200" },
  { value: "hard",   label: "Hard",   cls: "text-red-700 bg-red-50 border-red-200" },
];

function DifficultyBadge({ value }: { value: ExamDifficulty }) {
  const opt = DIFFICULTY_OPTIONS.find((o) => o.value === value) ?? DIFFICULTY_OPTIONS[1];
  return (
    <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-medium border ${opt.cls}`}>
      {opt.label}
    </span>
  );
}

// ─── Status options ───────────────────────────────────────────────────────────

const STATUS_OPTIONS: Array<{ value: ExamStatus; label: string }> = [
  { value: "draft",    label: "Draft" },
  { value: "active",   label: "Active" },
  { value: "ready",    label: "Ready for AI" },
  { value: "archived", label: "Archived" },
];

function StatusBadge({ value }: { value: ExamStatus }) {
  const styles: Record<string, string> = {
    draft:    "bg-slate-100 text-slate-700 border-slate-300",
    active:   "bg-blue-100 text-blue-700 border-blue-300",
    ready:    "bg-green-100 text-green-700 border-green-300",
    archived: "bg-muted text-muted-foreground border-muted-foreground/30",
  };
  return (
    <span className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium border ${styles[value] ?? styles.draft}`}>
      {STATUS_OPTIONS.find((o) => o.value === value)?.label ?? value}
    </span>
  );
}

// ─── Field wrapper ────────────────────────────────────────────────────────────
// Module-scope so it's never remounted between renders.

interface FieldProps { label: string; required?: boolean; children: React.ReactNode; }
function Field({ label, required, children }: FieldProps) {
  return (
    <div className="space-y-1">
      <label className="text-xs font-medium text-muted-foreground">
        {label}{required && <span className="text-destructive ml-0.5">*</span>}
      </label>
      {children}
    </div>
  );
}

// ─── Question card ────────────────────────────────────────────────────────────

interface QuestionCardProps {
  index:          number;
  question:       ExamQuestionItem;
  isActive:       boolean;
  isManuallyEdited: boolean;
  maxRemainingMarks: number;
  totalExamMarks: number;
  onActivate:     (i: number) => void;
  onChange:       (i: number, patch: Partial<ExamQuestionItem>) => void;
  onDelete:       (i: number) => void;
  disabled:       boolean;
}

function QuestionCard({
  index, question, isActive, isManuallyEdited,
  maxRemainingMarks, totalExamMarks,
  onActivate, onChange, onDelete, disabled,
}: QuestionCardProps) {
  const kws    = parseKeywords(question.keywords);
  const [kwCsv, setKwCsv] = useState(() => kws.join(", "));

  const isMissingAnswer   = !question.correct_answer.trim();
  const isMissingQuestion = !(question.question_text ?? "").trim() && !(question.notes ?? "").trim();
  const isReviewRequired = isMissingAnswer && question.ocr_confidence != null;
  const isLowConf        = getConfidenceLevel(question.ocr_confidence) === "low";
  const exceedsMax       = question.max_marks > totalExamMarks;

  return (
    <div className={`rounded-xl border transition-all ${
      isActive          ? "border-primary bg-primary/5 shadow-sm" :
      isReviewRequired  ? "border-orange-300 bg-orange-50/30" :
      isMissingQuestion ? "border-dashed border-amber-300 bg-amber-50/30" :
      isMissingAnswer   ? "border-dashed border-muted-foreground/40" :
                          "border-border hover:border-primary/30"
    }`}>

      {/* ── Card header ── */}
      <div
        className="flex items-center gap-2 px-3 py-2.5 cursor-pointer select-none"
        onClick={() => onActivate(isActive ? -1 : index)}
      >
        {/* Question number chip */}
        <span className="h-6 w-6 rounded-full bg-muted flex items-center justify-center text-xs font-bold text-muted-foreground flex-shrink-0">
          {question.question_number}
        </span>

        {/* Answer preview + badges */}
          <div className="flex-1 min-w-0">
          <div className="flex items-center gap-1.5 flex-wrap">
            <span className={`text-xs font-medium truncate ${isMissingAnswer && isMissingQuestion ? "text-muted-foreground italic" : ""}`}>
              {isReviewRequired
                ? "Review required"
                : isMissingQuestion
                  ? "No question text"
                : isMissingAnswer
                  ? "No answer set"
                  : (question.question_text || question.correct_answer).slice(0, 55) + ((question.question_text || question.correct_answer).length > 55 ? "…" : "")}
            </span>
            {isReviewRequired && (
              <span className="text-[10px] px-1.5 py-0.5 rounded-full bg-orange-100 text-orange-700 border border-orange-200 font-medium shrink-0">
                Review required
              </span>
            )}
            {!isReviewRequired && isMissingAnswer && (
              <span className="text-[10px] px-1.5 py-0.5 rounded-full bg-amber-100 text-amber-700 border border-amber-200 font-medium shrink-0">
                Missing
              </span>
            )}
            {isManuallyEdited && (
              <span className="text-[10px] px-1.5 py-0.5 rounded-full bg-blue-100 text-blue-700 border border-blue-200 font-medium shrink-0">
                Edited
              </span>
            )}
          </div>
          <div className="flex items-center gap-2 mt-0.5 flex-wrap">
            <DifficultyBadge value={question.difficulty ?? "medium"} />
            <ConfidenceBadge value={question.ocr_confidence} />
            <span className={`text-[10px] ${exceedsMax ? "text-red-600 font-semibold" : "text-muted-foreground"}`}>
              {question.max_marks} mark{question.max_marks !== 1 ? "s" : ""}
              {exceedsMax && " ⚠"}
            </span>
            {question.page_number && (
              <span className="text-[10px] text-muted-foreground">p.{question.page_number}</span>
            )}
          </div>
        </div>

        {/* Delete + expand toggle */}
        <div className="flex items-center gap-1 shrink-0">
          <button
            type="button"
            onClick={(e) => { e.stopPropagation(); onDelete(index); }}
            disabled={disabled}
            className="h-6 w-6 flex items-center justify-center rounded text-muted-foreground hover:text-destructive hover:bg-destructive/10 transition-colors disabled:opacity-40"
          >
            <Trash2 className="h-3 w-3" />
          </button>
          {isActive
            ? <ChevronDown   className="h-3.5 w-3.5 text-muted-foreground" />
            : <ChevronRight  className="h-3.5 w-3.5 text-muted-foreground" />}
        </div>
      </div>

      {/* ── Expanded editor ── */}
      {isActive && (
        <div className="px-3 pb-3 pt-1 border-t space-y-3">
          {/* Review required banner (blank answer from low-confidence OCR) */}
          {isReviewRequired && (
            <div className="flex items-start gap-2 py-2 px-3 rounded-lg bg-orange-50 border border-orange-200 text-orange-800 text-xs">
              <AlertTriangle className="h-3.5 w-3.5 mt-0.5 shrink-0" />
              <span>
                OCR confidence too low to extract this answer safely.
                Enter the correct answer manually from the answer key.
              </span>
            </div>
          )}
          {/* Low-confidence warning for answers that were populated but may be inaccurate */}
          {!isReviewRequired && isLowConf && (
            <div className="flex items-start gap-2 py-2 px-3 rounded-lg bg-amber-50 border border-amber-200 text-amber-800 text-xs">
              <AlertTriangle className="h-3.5 w-3.5 mt-0.5 shrink-0" />
              <span>Low OCR confidence — verify this answer against the physical answer key before saving.</span>
            </div>
          )}

          <div className="grid grid-cols-2 gap-2">
            <Field label="Max Marks" required>
              <Input
                type="number" min={0} step={0.5}
                value={question.max_marks}
                onChange={(e) => onChange(index, { max_marks: parseFloat(e.target.value) || 0 })}
                className={`h-7 text-xs ${exceedsMax ? "border-red-400 focus-visible:ring-red-400" : ""}`}
                disabled={disabled}
              />
              {exceedsMax && (
                <p className="text-[10px] text-red-600 mt-0.5">Exceeds exam total ({totalExamMarks})</p>
              )}
            </Field>
            <Field label="Difficulty">
              <select
                value={question.difficulty ?? "medium"}
                onChange={(e) => onChange(index, { difficulty: e.target.value as ExamDifficulty })}
                disabled={disabled}
                className="flex h-7 w-full rounded-md border border-input bg-background px-2 text-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
              >
                {DIFFICULTY_OPTIONS.map((o) => (
                  <option key={o.value} value={o.value}>{o.label}</option>
                ))}
              </select>
            </Field>
          </div>

          <Field label="Question Text" required>
            <Textarea
              value={question.question_text ?? ""}
              onChange={(e) => onChange(index, { question_text: e.target.value })}
              placeholder="Enter the question stem from the question paper…"
              rows={3}
              className="text-xs resize-none"
              disabled={disabled}
            />
          </Field>

          <Field label="Correct Answer / Model Answer" required>
            <Textarea
              value={question.correct_answer}
              onChange={(e) => onChange(index, { correct_answer: e.target.value })}
              placeholder="Enter the expected answer, key points, or model solution…"
              rows={3}
              className="text-xs resize-none"
              disabled={disabled}
            />
          </Field>

          <Field label="Keywords (comma-separated — used for AI scoring)">
            <div className="space-y-1.5">
              <Input
                value={kwCsv}
                onChange={(e) => {
                  setKwCsv(e.target.value);
                  onChange(index, { keywords: keywordsToJson(e.target.value) });
                }}
                placeholder="e.g. force, mass, acceleration"
                className="h-7 text-xs"
                disabled={disabled}
              />
              {kws.length > 0 && (
                <div className="flex flex-wrap gap-1">
                  {kws.slice(0, 4).map((k) => (
                    <span key={k} className="inline-flex items-center gap-0.5 text-[10px] px-1.5 py-0.5 rounded bg-primary/10 text-primary border border-primary/20">
                      <Tag className="h-2.5 w-2.5" />{k}
                    </span>
                  ))}
                  {kws.length > 4 && <span className="text-[10px] text-muted-foreground">+{kws.length - 4} more</span>}
                </div>
              )}
            </div>
          </Field>

          <div className="grid grid-cols-2 gap-2">
            <Field label="PDF Page">
              <Input
                type="number" min={1}
                value={question.page_number ?? ""}
                onChange={(e) => onChange(index, { page_number: parseInt(e.target.value) || null })}
                placeholder="Auto"
                className="h-7 text-xs"
                disabled={disabled}
              />
            </Field>
            <Field label="OCR Confidence">
              <Input
                type="number" min={0} max={100} step={1}
                value={question.ocr_confidence ?? ""}
                onChange={(e) => onChange(index, { ocr_confidence: parseFloat(e.target.value) || null })}
                placeholder="—"
                className="h-7 text-xs"
                disabled={disabled}
              />
            </Field>
          </div>

          {(question.teacher_notes || isMissingAnswer || isMissingQuestion) && (
            <Field label="Teacher Notes">
              <Textarea
                value={question.teacher_notes ?? ""}
                onChange={(e) => onChange(index, { teacher_notes: e.target.value || null })}
                placeholder="Notes for AI grader or for your own reference…"
                rows={2}
                className="text-xs resize-none"
                disabled={disabled}
              />
            </Field>
          )}
        </div>
      )}
    </div>
  );
}

// ─── Pipeline progress ────────────────────────────────────────────────────────

function pipelineDisplayIndex(stage: string): number {
  const v = STAGE_ORDER[stage] ?? 0;
  let idx = 0;
  for (let i = PIPELINE_STAGES.length - 1; i >= 0; i--) {
    if ((STAGE_ORDER[PIPELINE_STAGES[i].key] ?? 0) <= v) {
      idx = i;
      break;
    }
  }
  return idx;
}

function PipelineProgress({ stage }: { stage: ExamPipelineStage }) {
  const currentIdx = pipelineDisplayIndex(stage);
  return (
    <div className="flex items-center gap-0 overflow-x-auto scrollbar-none">
      {PIPELINE_STAGES.map((s, i) => {
        const done    = i < currentIdx;
        const active  = i === currentIdx;
        return (
          <div key={s.key} className="flex items-center">
            <div className={`flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-medium whitespace-nowrap border transition-colors ${
              done   ? "bg-green-500/10 text-green-700 border-green-200" :
              active ? "bg-primary/10 text-primary border-primary/30" :
                       "bg-transparent text-muted-foreground border-transparent"
            }`}>
              {done   && <CheckCircle2 className="h-3 w-3" />}
              {active && <div className="h-2 w-2 rounded-full bg-primary animate-pulse" />}
              {!done && !active && <div className="h-2 w-2 rounded-full bg-muted-foreground/30" />}
              <span>{s.label}</span>
            </div>
            {i < PIPELINE_STAGES.length - 1 && (
              <div className={`h-px w-3 ${i < currentIdx ? "bg-green-400" : "bg-border"}`} />
            )}
          </div>
        );
      })}
    </div>
  );
}

// ─── Validation summary ───────────────────────────────────────────────────────

function ValidationPanel({
  questions,
  totalMarks,
  onSyncTotal,
}: {
  questions:    ExamQuestionItem[];
  totalMarks:   number;
  onSyncTotal:  () => void;
}) {
  const fromQs        = +questions.reduce((s, q) => s + (q.max_marks || 0), 0).toFixed(1);
  const configured    = questions.filter((q) => q.correct_answer.trim()).length;
  const withQuestion  = questions.filter((q) => (q.question_text ?? "").trim() || (q.notes ?? "").trim()).length;
  // "Review required" = OCR-extracted with blank answer (has ocr_confidence set)
  const reviewRequired = questions.filter((q) => !q.correct_answer.trim() && q.ocr_confidence != null).length;
  // "Missing" = manually added but not filled
  const trulyMissing  = questions.filter((q) => !q.correct_answer.trim() && q.ocr_confidence == null).length;
  const diff          = +(fromQs - totalMarks).toFixed(1);
  const balanced      = Math.abs(diff) < 0.05;
  const lowConf       = questions.filter(
    (q) => q.correct_answer.trim() && getConfidenceLevel(q.ocr_confidence) === "low"
  ).length;
  const allReady = configured === questions.length && withQuestion === questions.length && questions.length > 0 && balanced;

  return (
    <Card className="border-dashed">
      <CardHeader className="pb-1 pt-3 px-4">
        <CardTitle className="text-xs font-semibold text-muted-foreground uppercase tracking-wider">Validation</CardTitle>
      </CardHeader>
      <CardContent className="px-4 pb-3 space-y-1.5 text-xs">
        <div className="flex justify-between">
          <span className="text-muted-foreground">Questions Detected</span>
          <span className="font-semibold">{questions.length}</span>
        </div>
        <div className="flex justify-between">
          <span className="text-muted-foreground">Questions with Text</span>
          <span className={`font-semibold ${withQuestion === questions.length ? "text-green-700" : "text-amber-700"}`}>
            {withQuestion} / {questions.length}
          </span>
        </div>
        <div className="flex justify-between">
          <span className="text-muted-foreground">Answers Configured</span>
          <span className={`font-semibold ${configured === questions.length ? "text-green-700" : "text-amber-700"}`}>
            {configured} / {questions.length}
          </span>
        </div>
        {reviewRequired > 0 && (
          <div className="flex justify-between">
            <span className="text-muted-foreground">Review Required</span>
            <span className="font-semibold text-orange-600">{reviewRequired} — fill in manually</span>
          </div>
        )}
        {trulyMissing > 0 && (
          <div className="flex justify-between">
            <span className="text-muted-foreground">Missing Answers</span>
            <span className="font-semibold text-destructive">{trulyMissing}</span>
          </div>
        )}
        {lowConf > 0 && (
          <div className="flex justify-between">
            <span className="text-muted-foreground">Low Confidence</span>
            <span className="font-semibold text-amber-700">{lowConf} — verify</span>
          </div>
        )}
        <div className="flex justify-between items-center">
          <span className="text-muted-foreground">Allocated Marks</span>
          <div className="flex items-center gap-1.5">
            <span className={`font-semibold ${balanced ? "text-green-700" : "text-amber-700"}`}>
              {fromQs}
            </span>
            <span className="text-muted-foreground">/ {totalMarks}</span>
            {!balanced && (
              <button
                type="button"
                onClick={onSyncTotal}
                className="text-[10px] underline text-primary hover:no-underline"
                title="Set Exam Total = Question Total"
              >
                Sync ↑
              </button>
            )}
          </div>
        </div>
        {!balanced && (
          <p className="text-amber-700 flex items-center gap-1 mt-1">
            <AlertTriangle className="h-3 w-3 shrink-0" />
            {diff > 0
              ? `Questions exceed exam total by ${diff}. Reduce marks or click Sync.`
              : `Questions fall short by ${Math.abs(diff)}. Add marks or click Sync.`}
          </p>
        )}
        {allReady && (
          <p className="text-green-700 flex items-center gap-1 mt-1">
            <CheckCircle2 className="h-3 w-3" />
            All answers configured. Marks balanced.
          </p>
        )}
      </CardContent>
    </Card>
  );
}

// ─── Page ─────────────────────────────────────────────────────────────────────

/** Extended local question type with edit-tracking flag (never sent to API) */
interface LocalQuestion extends ExamQuestionItem {
  _edited?: boolean;
}

export default function ExamDetailPage() {
  const params = useParams<{ id: string }>();
  const examId = params.id;
  const qc     = useQueryClient();

  // ── Load exam ──────────────────────────────────────────────────────────────
  const { data: exam, isLoading, isError } = useQuery({
    queryKey: ["exam", examId],
    queryFn:  () => examApi.get(examId).then((r) => r.data),
    enabled:  Boolean(examId),
    staleTime: 30_000,
    retry: 1,
  });

  // ── PDF state ──────────────────────────────────────────────────────────────
  const [pdfData,       setPdfData]       = useState<ArrayBuffer | null>(null);
  const [pdfLoading,    setPdfLoading]    = useState(false);
  const [pdfLoadError,  setPdfLoadError]  = useState<string | null>(null);
  const [activePdfPage, setActivePdfPage] = useState<number | undefined>(undefined);

  useEffect(() => {
    const hasPdf = exam?.has_question_paper || exam?.has_answer_key;
    if (!hasPdf) { setPdfData(null); return; }
    let cancelled = false;
    setPdfLoading(true);
    setPdfLoadError(null);
    const fetcher = exam?.has_question_paper
      ? examApi.fetchQuestionPaper(examId)
      : examApi.fetchAnswerKey(examId);
    fetcher
      .then(({ arrayBuffer }) => { if (!cancelled) setPdfData(arrayBuffer); })
      .catch((e: Error) => {
        if (!cancelled) setPdfLoadError(e.message ?? "Failed to load PDF.");
      })
      .finally(() => { if (!cancelled) setPdfLoading(false); });
    return () => { cancelled = true; };
  }, [examId, exam?.has_question_paper, exam?.has_answer_key]);

  // ── Editable form state ────────────────────────────────────────────────────
  const [examName,     setExamName]     = useState("");
  const [subject,      setSubject]      = useState("");
  const [className,    setClassName]    = useState("");
  const [totalMarks,   setTotalMarks]   = useState(100);
  const [academicYear, setAcademicYear] = useState("");
  const [instructions, setInstructions] = useState("");
  const [examStatus,   setExamStatus]   = useState<ExamStatus>("draft");
  const [questions,    setQuestions]    = useState<LocalQuestion[]>([]);
  const [activeQIdx,   setActiveQIdx]   = useState(-1);

  // ── Dirty tracking + auto-save ─────────────────────────────────────────────
  const [isDirty,     setIsDirty]     = useState(false);
  const [autoSavedAt, setAutoSavedAt] = useState<Date | null>(null);
  const isDirtyRef    = useRef(false);
  const autoSaveRef   = useRef<ReturnType<typeof setTimeout> | null>(null);
  // Ref to always-current mutate fn (avoids stale closure in setTimeout)
  const mutateRef     = useRef<(() => void) | null>(null);
  // Tracks whether a save is currently in-flight (avoids concurrent saves)
  const savePendingRef = useRef(false);
  // Prevents duplicate OCR runs (ref-level guard in addition to disabled prop)
  const ocrRunningRef  = useRef(false);

  function markDirty() {
    isDirtyRef.current = true;
    setIsDirty(true);
    if (autoSaveRef.current) clearTimeout(autoSaveRef.current);
    autoSaveRef.current = setTimeout(() => {
      // Only fire if still dirty and no save already in flight
      if (isDirtyRef.current && mutateRef.current && !savePendingRef.current) {
        mutateRef.current();
      }
    }, 5_000);
  }

  function cancelAutoSave() {
    if (autoSaveRef.current) { clearTimeout(autoSaveRef.current); autoSaveRef.current = null; }
  }

  // Warn before navigating away with unsaved changes
  useEffect(() => {
    function handler(e: BeforeUnloadEvent) {
      if (!isDirtyRef.current) return;
      e.preventDefault();
      e.returnValue = "";
    }
    window.addEventListener("beforeunload", handler);
    return () => window.removeEventListener("beforeunload", handler);
  }, []);

  // Clean up auto-save timer on unmount
  useEffect(() => () => { if (autoSaveRef.current) clearTimeout(autoSaveRef.current); }, []);

  // ── Populate state from server data (once) ─────────────────────────────────
  const initialised = useRef(false);
  useEffect(() => {
    if (!exam || initialised.current) return;
    initialised.current = true;
    setExamName(exam.exam_name);
    setSubject(exam.subject);
    setClassName(exam.class_name);
    setTotalMarks(exam.total_marks);
    setAcademicYear(exam.academic_year);
    setInstructions(exam.instructions ?? "");
    setExamStatus(exam.status);
    setQuestions(
      exam.questions.map((q) => ({
        question_number: q.question_number,
        question_text:   q.question_text ?? null,
        correct_answer:  q.correct_answer,
        max_marks:       q.max_marks,
        notes:           q.notes ?? null,
        keywords:        q.keywords ?? null,
        difficulty:      q.difficulty ?? "medium",
        teacher_notes:   q.teacher_notes ?? null,
        page_number:     q.page_number ?? null,
        ocr_confidence:  q.ocr_confidence ?? null,
        _edited:         false,
      }))
    );
  }, [exam]);

  // ── Derived: totals ─────────────────────────────────────────────────────────
  const totalFromQuestions = useMemo(
    () => +questions.reduce((s, q) => s + (q.max_marks || 0), 0).toFixed(1),
    [questions]
  );

  // Ref to questions for use in stable callbacks
  const questionsRef = useRef<LocalQuestion[]>(questions);
  useEffect(() => { questionsRef.current = questions; }, [questions]);

  // ── Question callbacks (all stable) ────────────────────────────────────────
  const handleActivate = useCallback((idx: number) => {
    setActiveQIdx((prev) => (prev === idx ? -1 : idx));
    const q = questionsRef.current[idx];
    if (q?.page_number) setActivePdfPage(q.page_number as number);
  }, []);

  const handleQuestionChange = useCallback(
    (index: number, patch: Partial<LocalQuestion>) => {
      setQuestions((prev) => {
        const updated = [...prev];
        updated[index] = { ...updated[index], ...patch, _edited: true };
        return updated;
      });
      markDirty();
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    []
  );

  const handleDeleteQuestion = useCallback((index: number) => {
    setQuestions((prev) =>
      prev.filter((_, i) => i !== index)
        .map((q, i) => ({ ...q, question_number: i + 1 }))
    );
    setActiveQIdx((a) => (a >= index ? a - 1 : a));
    markDirty();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleAddQuestion = useCallback(() => {
    setQuestions((prev) => {
      const next: LocalQuestion = {
        question_number: prev.length + 1,
        question_text:   "",
        correct_answer:  "",
        max_marks:       1,
        difficulty:      "medium",
        notes:           null,
        keywords:        null,
        teacher_notes:   null,
        page_number:     null,
        ocr_confidence:  null,
        _edited:         true,
      };
      return [...prev, next];
    });
    setActiveQIdx(questions.length); // expand the new card
    markDirty();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [questions.length]);

  const handleSyncTotal = useCallback(() => {
    setTotalMarks(totalFromQuestions);
    markDirty();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [totalFromQuestions]);

  // Field setters that call markDirty
  const onExamNameChange    = useCallback((v: string) => { setExamName(v);    markDirty(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const onSubjectChange     = useCallback((v: string) => { setSubject(v);     markDirty(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const onClassNameChange   = useCallback((v: string) => { setClassName(v);   markDirty(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const onTotalMarksChange  = useCallback((v: number) => { setTotalMarks(v);  markDirty(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const onAcademicYrChange  = useCallback((v: string) => { setAcademicYear(v);markDirty(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const onInstructionsChange = useCallback((v: string) => { setInstructions(v);markDirty(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const onStatusChange      = useCallback((v: ExamStatus) => { setExamStatus(v);markDirty(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // Refs to current field values so mutationFn is always current.
  // No dep array → runs after every render, so always captures latest state.
  const formRef = useRef({
    examName, subject, className, totalMarks, academicYear, instructions, examStatus, questions,
  });
  useEffect(() => {
    formRef.current = {
      examName, subject, className, totalMarks, academicYear, instructions, examStatus, questions,
    };
  });

  // ── Save mutation ──────────────────────────────────────────────────────────
  const [saveError,   setSaveError]   = useState<string | null>(null);
  const [savingLabel, setSavingLabel] = useState<"manual" | "auto" | null>(null);

  const saveMutation = useMutation({
    mutationFn: (mode: "manual" | "auto" = "manual") => {
      const f = formRef.current;
      // Strip _edited before sending to API
      const apiQuestions = f.questions.map(({ _edited: _e, ...q }) => q);
      return examApi.update(examId, {
        exam_name:     f.examName,
        subject:       f.subject,
        class_name:    f.className,
        total_marks:   f.totalMarks,
        academic_year: f.academicYear,
        instructions:  f.instructions || null,
        status:        f.examStatus,
        questions:     apiQuestions,
      }).then((r) => r.data);
    },
    onMutate: (mode) => {
      savePendingRef.current = true;
      setSavingLabel(mode ?? "manual");
    },
    onSuccess: (updated) => {
      qc.setQueryData(["exam", examId], updated);
      qc.invalidateQueries({ queryKey: ["exams"] });
      isDirtyRef.current = false;
      setIsDirty(false);
      setSaveError(null);
      setSavingLabel(null);
      savePendingRef.current = false;
      cancelAutoSave();
      setAutoSavedAt(new Date());
    },
    onError: (err: Error, mode) => {
      savePendingRef.current = false;
      setSavingLabel(null);
      // Only surface an error banner for manual saves; auto-save failures are silent
      if ((mode ?? "manual") === "manual") {
        setSaveError(err.message ?? "Failed to save. Please try again.");
      }
    },
  });

  // Keep mutateRef in sync — runs after every render so closure is always fresh
  useEffect(() => {
    mutateRef.current = () => saveMutation.mutate("auto");
  });

  // ── OCR mutation ───────────────────────────────────────────────────────────
  const [ocrMessage,  setOcrMessage]  = useState<string | null>(null);
  const [ocrError,    setOcrError]    = useState<string | null>(null);

  const ocrMutation = useMutation({
    mutationFn: () => examApi.triggerOcr(examId).then((r) => r.data),
    onSuccess: (result) => {
      ocrRunningRef.current = false;

      // Merge: keep _edited questions; overwrite unedited questions with OCR output
      const existingEdited = new Set(
        questionsRef.current
          .map((q, i) => (q._edited ? i : -1))
          .filter((i) => i >= 0)
      );

      const newQs: LocalQuestion[] = result.exam.questions.map((q, i) => {
        const existing = questionsRef.current[i];
        if (existing?._edited) {
          // Preserve the teacher's edited version; only update page_number if not set
          return {
            ...existing,
            page_number: existing.page_number ?? q.page_number ?? null,
          };
        }
        return {
          question_number: q.question_number,
          question_text:   q.question_text ?? null,
          correct_answer:  q.correct_answer,
          max_marks:       q.max_marks,
          notes:           q.notes ?? null,
          keywords:        q.keywords ?? null,
          difficulty:      q.difficulty ?? "medium",
          teacher_notes:   q.teacher_notes ?? null,
          page_number:     q.page_number ?? null,
          ocr_confidence:  q.ocr_confidence ?? null,
          _edited:         false,
        };
      });

      // Append any extra edited questions that OCR didn't return
      if (questionsRef.current.length > result.exam.questions.length) {
        for (let i = result.exam.questions.length; i < questionsRef.current.length; i++) {
          if (existingEdited.has(i)) newQs.push(questionsRef.current[i]);
        }
      }

      setQuestions(newQs);

      // Auto-sync totalMarks to the sum of OCR-generated question marks
      const qSum = +newQs.reduce((s, q) => s + (q.max_marks || 0), 0).toFixed(1);
      setTotalMarks(qSum);

      const preserved = Array.from(existingEdited).length;
      setOcrMessage(
        result.message +
        (preserved > 0 ? ` (${preserved} manually-edited question${preserved > 1 ? "s" : ""} preserved.)` : "")
      );
      setOcrError(null);

      // OCR has already persisted questions to the DB — no auto-save needed.
      // Update the React Query cache so the UI reflects the committed state.
      // Also cancel any pending auto-save so it doesn't clobber the OCR result.
      qc.setQueryData(["exam", examId], result.exam);
      qc.invalidateQueries({ queryKey: ["exams"] });
      isDirtyRef.current = false;
      setIsDirty(false);
      cancelAutoSave();

      setTimeout(() => setOcrMessage(null), 10_000);
    },
    onError: (err: Error) => {
      ocrRunningRef.current = false;
      const msg = err.message ?? "";
      if (msg.toLowerCase().includes("network") || msg.toLowerCase().includes("econnrefused")) {
        setOcrError("Could not reach the server. Make sure the backend is running and try again.");
      } else if (msg.includes("400") || msg.toLowerCase().includes("no answer key")) {
        setOcrError("Please upload an answer key PDF before running OCR.");
      } else {
        setOcrError(msg || "OCR failed. Please try again.");
      }
    },
  });

  const ocrQuestionsMutation = useMutation({
    mutationFn: () => examApi.triggerOcrQuestions(examId).then((r) => r.data),
    onSuccess: (result) => {
      qc.setQueryData(["exam", examId], result.exam);
      setOcrMessage(result.message);
      setQuestions(
        result.exam.questions.map((q) => ({
          question_number: q.question_number,
          question_text:   q.question_text ?? null,
          correct_answer:  q.correct_answer,
          max_marks:       q.max_marks,
          notes:           q.notes ?? null,
          keywords:        q.keywords ?? null,
          difficulty:      q.difficulty ?? "medium",
          teacher_notes:   q.teacher_notes ?? null,
          page_number:     q.page_number ?? null,
          ocr_confidence:  q.ocr_confidence ?? null,
          _edited:         false,
        }))
      );
      markDirty();
    },
    onError: (err: Error) => setOcrError(err.message ?? "Question OCR failed."),
  });

  // ── Question paper upload ──────────────────────────────────────────────────
  const qpFileRef = useRef<HTMLInputElement>(null);
  const [qpFile, setQpFile] = useState<File | null>(null);

  const uploadQpMutation = useMutation({
    mutationFn: (file: File) => examApi.uploadQuestionPaper(examId, file).then((r) => r.data),
    onSuccess: (updated) => {
      qc.setQueryData(["exam", examId], updated);
      setQpFile(null);
      setPdfData(null);
      setPdfLoading(true);
      examApi.fetchQuestionPaper(examId)
        .then(({ arrayBuffer }) => setPdfData(arrayBuffer))
        .catch((e: Error) => setPdfLoadError(e.message))
        .finally(() => setPdfLoading(false));
    },
  });

  // ── Answer key upload ──────────────────────────────────────────────────────
  const fileRef               = useRef<HTMLInputElement>(null);
  const [keyFile,   setKeyFile]   = useState<File | null>(null);
  const [keyError,  setKeyError]  = useState<string | null>(null);
  const [keySuccess, setKeySuccess] = useState(false);

  const uploadKeyMutation = useMutation({
    mutationFn: (file: File) => examApi.uploadAnswerKey(examId, file).then((r) => r.data),
    onSuccess: (updated) => {
      qc.setQueryData(["exam", examId], updated);
      qc.invalidateQueries({ queryKey: ["exams"] });
      setKeyFile(null);
      setKeySuccess(true);
      setKeyError(null);
      if (fileRef.current) fileRef.current.value = "";
      // Reload PDF
      setPdfData(null);
      setPdfLoadError(null);
      setPdfLoading(true);
      examApi.fetchAnswerKey(examId)
        .then(({ arrayBuffer }) => setPdfData(arrayBuffer))
        .catch((e: Error) => setPdfLoadError(e.message))
        .finally(() => setPdfLoading(false));
      setTimeout(() => setKeySuccess(false), 4_000);
    },
    onError: (err: Error) => {
      const msg = err.message ?? "";
      if (msg.toLowerCase().includes("network") || msg.toLowerCase().includes("econnrefused")) {
        setKeyError("Upload failed — server not reachable. Check your backend connection.");
      } else if (msg.includes("413") || msg.toLowerCase().includes("too large")) {
        setKeyError("File is too large (max 50 MB). Please compress or split the PDF.");
      } else {
        setKeyError(msg || "Upload failed. Please try again.");
      }
    },
  });

  function handleKeyFileChange(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0] ?? null;
    setKeyError(null);
    if (!file) return;
    if (file.type !== "application/pdf") {
      setKeyError("Only PDF files are accepted for answer keys.");
      return;
    }
    if (file.size > 50 * 1024 * 1024) {
      setKeyError("File is too large. Max 50 MB.");
      return;
    }
    setKeyFile(file);
  }

  // ── Derived flags ──────────────────────────────────────────────────────────
  const isBusy        = saveMutation.isPending || uploadKeyMutation.isPending
    || uploadQpMutation.isPending || ocrMutation.isPending || ocrQuestionsMutation.isPending;
  const pipelineStage = (exam?.pipeline_stage ?? "draft") as ExamPipelineStage;
  const hasEdited     = questions.some((q) => q._edited);
  const lowConfCount  = questions.filter((q) => getConfidenceLevel(q.ocr_confidence) === "low").length;

  // ── Loading / error ────────────────────────────────────────────────────────
  if (isLoading) {
    return (
      <DashboardLayout title="Exam">
        <div className="flex items-center justify-center min-h-[50vh]">
          <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
        </div>
      </DashboardLayout>
    );
  }

  if (isError || !exam) {
    return (
      <DashboardLayout title="Exam Not Found">
        <div className="text-center py-20">
          <BookOpen className="h-10 w-10 mx-auto mb-4 text-muted-foreground opacity-30" />
          <h3 className="font-semibold text-lg mb-2">Exam not found</h3>
          <p className="text-sm text-muted-foreground mb-4">
            This exam may have been deleted or you don't have access to it.
          </p>
          <Button asChild variant="outline">
            <Link href="/exams"><ArrowLeft className="h-4 w-4 mr-2" />Back to Exams</Link>
          </Button>
        </div>
      </DashboardLayout>
    );
  }

  return (
    <DashboardLayout title={exam.exam_name} fullWidth>
      <div className="flex flex-col gap-3">

        {/* ── Top bar ─────────────────────────────────────────────────────── */}
        <div className="flex flex-col sm:flex-row sm:items-start gap-3">
          {/* Title + status */}
          <div className="flex items-center gap-2 min-w-0 flex-1">
            <Button asChild variant="ghost" size="icon" className="h-8 w-8 shrink-0">
              <Link href="/exams"><ArrowLeft className="h-4 w-4" /></Link>
            </Button>
            <div className="min-w-0">
              <h2 className="text-base font-bold truncate">{exam.exam_name}</h2>
              <p className="text-xs text-muted-foreground">
                {exam.subject} · {exam.class_name} · {exam.academic_year || "—"}
              </p>
            </div>
            <StatusBadge value={examStatus} />
          </div>

          {/* Pipeline badges */}
          <div className="overflow-x-auto shrink-0 max-w-full">
            <PipelineProgress stage={pipelineStage} />
          </div>

          {/* Save controls */}
          <div className="flex items-center gap-2 shrink-0">
            {autoSavedAt && !isDirty && (
              <span className="text-xs text-muted-foreground flex items-center gap-1">
                <Clock className="h-3 w-3" />
                Saved {autoSavedAt.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
              </span>
            )}
            {isDirty && !saveMutation.isPending && (
              <span className="text-xs text-amber-600 flex items-center gap-1">
                <div className="h-1.5 w-1.5 rounded-full bg-amber-500 animate-pulse" />
                Unsaved
              </span>
            )}
            <Button
              onClick={() => { setSaveError(null); saveMutation.mutate("manual"); }}
              disabled={isBusy}
              size="sm"
              variant={isDirty ? "default" : "outline"}
            >
              {saveMutation.isPending
                ? <><Loader2 className="h-3.5 w-3.5 mr-1.5 animate-spin" />
                    {savingLabel === "auto" ? "Auto-saving…" : "Saving…"}</>
                : <><Save className="h-3.5 w-3.5 mr-1.5" />Save</>}
            </Button>
          </div>
        </div>

        {/* ── OCR result banner ─────────────────────────────────────────── */}
        {ocrMessage && (
          <div className="flex items-start gap-2 px-4 py-3 rounded-xl border border-green-200 bg-green-50 text-green-800 text-sm">
            <CheckCircle2 className="h-4 w-4 mt-0.5 shrink-0" />
            <span className="flex-1">{ocrMessage}</span>
            <button onClick={() => setOcrMessage(null)}>
              <X className="h-3.5 w-3.5 opacity-60 hover:opacity-100" />
            </button>
          </div>
        )}

        {/* ── Save error (inline, below header) ────────────────────────── */}
        {saveError && (
          <div className="flex items-start gap-2 px-4 py-2.5 rounded-xl border border-destructive/40 bg-destructive/5 text-destructive text-sm">
            <AlertTriangle className="h-4 w-4 mt-0.5 shrink-0" />
            <span className="flex-1">{saveError}</span>
            <button onClick={() => setSaveError(null)}>
              <X className="h-3.5 w-3.5 opacity-60 hover:opacity-100" />
            </button>
          </div>
        )}

        {/* ── Two-column layout ────────────────────────────────────────────── */}
        <div className="flex gap-4" style={{ height: "calc(100vh - 230px)" }}>

          {/* LEFT: PDF viewer ──────────────────────────────────────────────── */}
          <div className="flex-1 min-w-0 flex flex-col gap-2">
            <div className="flex-1 min-h-0 rounded-xl border bg-card overflow-hidden">
              <PdfViewer
                fileData={pdfData}
                loading={pdfLoading}
                error={pdfLoadError ?? undefined}
                activePage={activePdfPage}
                onPageChange={(page) => setActivePdfPage(page)}
              />
            </div>

            {/* Question paper + answer key upload */}
            <div className="shrink-0 space-y-1">
              {!qpFile ? (
                <button
                  type="button"
                  onClick={() => qpFileRef.current?.click()}
                  disabled={isBusy}
                  className="w-full flex items-center justify-center gap-2 py-2 px-4 rounded-lg border border-dashed border-muted-foreground/30 text-sm text-muted-foreground hover:border-primary/40 hover:text-primary hover:bg-muted/20 transition-colors disabled:opacity-50"
                >
                  <Upload className="h-4 w-4" />
                  {exam.has_question_paper
                    ? `Replace question paper${exam.question_paper_pages ? ` (${exam.question_paper_pages} pages)` : ""}`
                    : "Upload question paper PDF"}
                </button>
              ) : (
                <div className="flex items-center gap-2 p-2.5 rounded-lg border bg-muted/30">
                  <FileText className="h-4 w-4 text-primary shrink-0" />
                  <span className="text-sm flex-1 truncate">{qpFile.name}</span>
                  <Button size="sm" className="h-7 text-xs px-3" onClick={() => uploadQpMutation.mutate(qpFile)} disabled={isBusy}>
                    {uploadQpMutation.isPending ? <Loader2 className="h-3 w-3 animate-spin" /> : "Upload"}
                  </Button>
                </div>
              )}
              <input ref={qpFileRef} type="file" accept="application/pdf" className="hidden" onChange={(e) => setQpFile(e.target.files?.[0] ?? null)} />

              {!keyFile ? (
                <button
                  type="button"
                  onClick={() => { setKeyError(null); fileRef.current?.click(); }}
                  disabled={isBusy}
                  className="w-full flex items-center justify-center gap-2 py-2 px-4 rounded-lg border border-dashed border-muted-foreground/30 text-sm text-muted-foreground hover:border-primary/40 hover:text-primary hover:bg-muted/20 transition-colors disabled:opacity-50"
                >
                  <Upload className="h-4 w-4" />
                  {exam.has_answer_key
                    ? `Replace answer key PDF${exam.answer_key_pages ? ` (${exam.answer_key_pages} pages)` : ""}`
                    : "Upload answer key PDF"}
                </button>
              ) : (
                <div className="flex items-center gap-2 p-2.5 rounded-lg border bg-muted/30">
                  <FileText className="h-4 w-4 text-primary shrink-0" />
                  <span className="text-sm flex-1 truncate">{keyFile.name}</span>
                  <button type="button" onClick={() => { setKeyFile(null); if (fileRef.current) fileRef.current.value = ""; }} disabled={isBusy}>
                    <X className="h-3.5 w-3.5 text-muted-foreground hover:text-foreground" />
                  </button>
                  <Button
                    size="sm" className="h-7 text-xs px-3"
                    onClick={() => uploadKeyMutation.mutate(keyFile)}
                    disabled={isBusy}
                  >
                    {uploadKeyMutation.isPending
                      ? <Loader2 className="h-3 w-3 animate-spin" />
                      : "Upload"}
                  </Button>
                </div>
              )}
              {keySuccess && (
                <p className="text-xs text-green-700 flex items-center gap-1 px-1">
                  <CheckCircle2 className="h-3 w-3" /> Answer key uploaded successfully.
                </p>
              )}
              {keyError && (
                <p className="text-xs text-destructive flex items-center gap-1 px-1">
                  <AlertTriangle className="h-3 w-3 shrink-0" /> {keyError}
                </p>
              )}
              <input ref={fileRef} type="file" accept="application/pdf" className="hidden" onChange={handleKeyFileChange} />
            </div>
          </div>

          {/* RIGHT: Exam details + questions ─────────────────────────────── */}
          <div className="w-[460px] shrink-0 flex flex-col gap-3 overflow-y-auto">

            {/* Exam metadata */}
            <Card>
              <CardHeader className="pb-2 pt-3 px-4">
                <CardTitle className="text-sm font-semibold">Exam Details</CardTitle>
              </CardHeader>
              <CardContent className="px-4 pb-4 space-y-3">
                <Field label="Exam Name" required>
                  <Input value={examName} onChange={(e) => onExamNameChange(e.target.value)} className="h-8 text-sm" disabled={isBusy} />
                </Field>
                <div className="grid grid-cols-2 gap-2">
                  <Field label="Subject">
                    <Input value={subject} onChange={(e) => onSubjectChange(e.target.value)} className="h-8 text-sm" disabled={isBusy} />
                  </Field>
                  <Field label="Class">
                    <Input value={className} onChange={(e) => onClassNameChange(e.target.value)} className="h-8 text-sm" disabled={isBusy} />
                  </Field>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <Field label="Total Marks">
                    <Input
                      type="number" min={0}
                      value={totalMarks}
                      onChange={(e) => onTotalMarksChange(parseFloat(e.target.value) || 0)}
                      className="h-8 text-sm" disabled={isBusy}
                    />
                  </Field>
                  <Field label="Status">
                    <select
                      value={examStatus}
                      onChange={(e) => onStatusChange(e.target.value as ExamStatus)}
                      disabled={isBusy}
                      className="flex h-8 w-full rounded-md border border-input bg-background px-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
                    >
                      {STATUS_OPTIONS.map((o) => (
                        <option key={o.value} value={o.value}>{o.label}</option>
                      ))}
                    </select>
                  </Field>
                </div>
                <Field label="Instructions">
                  <Textarea
                    value={instructions}
                    onChange={(e) => onInstructionsChange(e.target.value)}
                    rows={2}
                    className="text-sm resize-none"
                    placeholder="Optional grading instructions…"
                    disabled={isBusy}
                  />
                </Field>
              </CardContent>
            </Card>

            {/* Validation summary */}
            <ValidationPanel
              questions={questions}
              totalMarks={totalMarks}
              onSyncTotal={handleSyncTotal}
            />

            {/* Questions header */}
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 flex-wrap">
                <span className="text-sm font-semibold">Questions</span>
                <span className="text-xs text-muted-foreground">
                  {questions.length} · {totalFromQuestions} marks
                </span>
                {lowConfCount > 0 && (
                  <span className="text-xs text-amber-700 flex items-center gap-0.5">
                    <AlertTriangle className="h-3 w-3" />
                    {lowConfCount} low confidence
                  </span>
                )}
                {hasEdited && (
                  <span className="text-xs text-blue-600 flex items-center gap-0.5">
                    <RefreshCw className="h-3 w-3" />
                    {questions.filter((q) => q._edited).length} edited
                  </span>
                )}
              </div>
              <div className="flex gap-1.5">
                {exam.has_question_paper && (
                  <Button
                    size="sm" variant="outline"
                    className="h-7 text-xs gap-1.5"
                    onClick={() => ocrQuestionsMutation.mutate()}
                    disabled={isBusy || ocrQuestionsMutation.isPending}
                  >
                    {ocrQuestionsMutation.isPending
                      ? <><Loader2 className="h-3 w-3 animate-spin" />Running…</>
                      : <><Cpu className="h-3 w-3" />Extract Questions</>}
                  </Button>
                )}
                {exam.has_answer_key && (
                  <Button
                    size="sm" variant="outline"
                    className="h-7 text-xs gap-1.5"
                    onClick={() => {
                      if (ocrRunningRef.current || ocrMutation.isPending) return;
                      if (
                        hasEdited &&
                        !confirm(
                          `${questions.filter((q) => q._edited).length} question(s) have been manually edited and will be preserved. ` +
                          "OCR will fill in the remaining answers. Continue?"
                        )
                      ) return;
                      ocrRunningRef.current = true;
                      setOcrError(null);
                      ocrMutation.mutate();
                    }}
                    disabled={isBusy}
                    title={hasEdited ? "Edited questions will be preserved" : "Extract expected answers from answer key"}
                  >
                    {ocrMutation.isPending
                      ? <><Loader2 className="h-3 w-3 animate-spin" />Running…</>
                      : <><Cpu className="h-3 w-3" />Extract Answers</>}
                  </Button>
                )}
                <Button
                  size="sm" variant="outline"
                  className="h-7 text-xs gap-1"
                  onClick={handleAddQuestion}
                  disabled={isBusy}
                >
                  <Plus className="h-3 w-3" />Add
                </Button>
              </div>
            </div>

            {/* OCR error — shown inline near the OCR button */}
            {ocrError && (
              <div className="flex items-start gap-2 px-3 py-2 rounded-lg border border-amber-300 bg-amber-50 text-amber-800 text-xs">
                <AlertTriangle className="h-3.5 w-3.5 mt-0.5 shrink-0" />
                <span className="flex-1">{ocrError}</span>
                <button onClick={() => setOcrError(null)}>
                  <X className="h-3 w-3 opacity-60" />
                </button>
              </div>
            )}

            {/* Questions list */}
            <div className="space-y-2 pb-6">
              {questions.length === 0 && (
                <div className="text-center py-10 text-muted-foreground text-sm border-2 border-dashed rounded-xl">
                  {exam.has_answer_key
                    ? <><Cpu className="h-6 w-6 mx-auto mb-2 opacity-40" />Click <strong>Run OCR</strong> to auto-generate questions from the answer key, or add them manually.</>
                    : <><Upload className="h-6 w-6 mx-auto mb-2 opacity-40" />Upload an answer key PDF first, then run OCR to extract questions automatically.</>}
                </div>
              )}

              {questions.map((q, idx) => {
                const remaining = totalMarks - questions.reduce(
                  (s, qq, i) => s + (i !== idx ? qq.max_marks || 0 : 0), 0
                );
                return (
                  <QuestionCard
                    key={`q-${idx}`}
                    index={idx}
                    question={q}
                    isActive={activeQIdx === idx}
                    isManuallyEdited={!!q._edited}
                    maxRemainingMarks={remaining}
                    totalExamMarks={totalMarks}
                    onActivate={handleActivate}
                    onChange={handleQuestionChange}
                    onDelete={handleDeleteQuestion}
                    disabled={isBusy}
                  />
                );
              })}

              {questions.length > 0 && (
                <Button
                  type="button" size="sm" variant="ghost"
                  className="w-full h-8 text-xs text-muted-foreground border border-dashed"
                  onClick={handleAddQuestion}
                  disabled={isBusy}
                >
                  <Plus className="h-3 w-3 mr-1" />Add Question
                </Button>
              )}
            </div>
          </div>
        </div>
      </div>
    </DashboardLayout>
  );
}

"use client";

import {
  useCallback,
  useEffect,
  useMemo,
  useReducer,
  useRef,
  useState,
} from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import {
  AlertCircle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Loader2,
  Plus,
  Save,
  Sparkles,
  User,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";
import { manualEvaluationApi, evaluationPipelineApi } from "@/lib/api";
import type {
  ManualEvaluation,
  ManualEvaluationSave,
  QuestionStatus,
  SheetEvaluationDetail,
} from "@/lib/types";
import { QuestionRow } from "./QuestionRow";

// ─── Local draft type ──────────────────────────────────────────────────────────

export interface QuestionDraft {
  number: number;
  max_marks: number | string;
  awarded: number | string;
  feedback: string;
  teacher_notes: string;
  status: QuestionStatus;
}

// ─── Grade helpers (mirrors backend) ──────────────────────────────────────────

const GRADE_THRESHOLDS: [number, string][] = [
  [90, "A+"], [80, "A"], [70, "B+"],
  [60, "B"],  [50, "C"], [33, "D"],
];

function computeGrade(pct: number): string {
  for (const [t, g] of GRADE_THRESHOLDS) if (pct >= t) return g;
  return "F";
}

const GRADE_COLORS: Record<string, string> = {
  "A+": "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/30 dark:text-emerald-400",
  "A":  "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/30 dark:text-emerald-400",
  "B+": "bg-blue-100 text-blue-800 dark:bg-blue-900/30 dark:text-blue-400",
  "B":  "bg-blue-100 text-blue-800 dark:bg-blue-900/30 dark:text-blue-400",
  "C":  "bg-yellow-100 text-yellow-800 dark:bg-yellow-900/30 dark:text-yellow-400",
  "D":  "bg-orange-100 text-orange-800 dark:bg-orange-900/30 dark:text-orange-400",
  "F":  "bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-400",
};
const getGradeColor = (g: string) => GRADE_COLORS[g] ?? "bg-muted text-muted-foreground";

// ─── Form state ────────────────────────────────────────────────────────────────

interface FormState {
  studentName:   string;
  rollNumber:    string;
  className:     string;
  section:       string;
  subject:       string;
  examName:      string;
  studentEmail:  string;
  teacherName:   string;
  teacherEmail:  string;
  evaluationDate: string;
  notes:         string;
  questions:     QuestionDraft[];
}

type FormAction =
  | { type: "INIT"; payload: FormState }
  | { type: "SET"; field: keyof Omit<FormState, "questions">; value: string }
  | { type: "SET_Q"; index: number; field: keyof QuestionDraft; value: string | number | QuestionStatus }
  | { type: "ADD_Q" }
  | { type: "REMOVE_Q"; index: number };

function nextNum(qs: QuestionDraft[]) {
  return qs.length === 0 ? 1 : Math.max(...qs.map((q) => Number(q.number))) + 1;
}

function reduce(s: FormState, a: FormAction): FormState {
  switch (a.type) {
    case "INIT":  return a.payload;
    case "SET":   return { ...s, [a.field]: a.value };
    case "SET_Q": {
      const qs = [...s.questions];
      qs[a.index] = { ...qs[a.index], [a.field]: a.value };
      return { ...s, questions: qs };
    }
    case "ADD_Q":
      return {
        ...s,
        questions: [
          ...s.questions,
          { number: nextNum(s.questions), max_marks: 10, awarded: 0, feedback: "", teacher_notes: "", status: "" },
        ],
      };
    case "REMOVE_Q":
      return {
        ...s,
        questions: s.questions.filter((_, i) => i !== a.index).map((q, i) => ({ ...q, number: i + 1 })),
      };
  }
}

function todayStr(): string {
  return new Date().toISOString().substring(0, 10);
}

function initState(detail: SheetEvaluationDetail, ev?: ManualEvaluation | null): FormState {
  const base = {
    studentName:    detail.student_name ?? "",
    rollNumber:     detail.roll_number  ?? "",
    className:      detail.class_name   ?? "",
    section:        detail.section      ?? "",
    subject:        detail.subject      ?? "",
    studentEmail:   detail.student_email ?? "",
  };
  if (ev) {
    return {
      studentName:    ev.student_name   ?? base.studentName,
      rollNumber:     ev.roll_number    ?? base.rollNumber,
      className:      ev.class_name     ?? base.className,
      section:        ev.section        ?? base.section,
      subject:        ev.subject        ?? base.subject,
      examName:       ev.exam_name      ?? "",
      studentEmail:   ev.student_email  ?? base.studentEmail,
      teacherName:    ev.teacher_name   ?? "",
      teacherEmail:   ev.teacher_email  ?? "",
      evaluationDate: ev.evaluation_date ? String(ev.evaluation_date).substring(0, 10) : todayStr(),
      notes:          ev.notes          ?? "",
      questions: ev.questions.map((q) => ({
        number:        q.number,
        max_marks:     q.max_marks,
        awarded:       q.awarded,
        feedback:      q.feedback,
        teacher_notes: q.teacher_notes,
        status:        q.status as QuestionStatus,
      })),
    };
  }
  return {
    ...base,
    examName:       "",
    teacherName:    "",
    teacherEmail:   "",
    evaluationDate: todayStr(),
    notes:          "",
    questions:      [{ number: 1, max_marks: 10, awarded: 0, feedback: "", teacher_notes: "", status: "" }],
  };
}

// ─── Stable field helper ─────────────────────────────────────────────────────
// IMPORTANT: defined at module scope, NOT inside EvaluationPanel.
// Defining a component inside a render function creates a new type on every
// render → React unmounts & remounts the input → cursor jumps after each
// keystroke.  Module-level definition gives a stable identity.

interface FormFieldProps {
  label:       string;
  value:       string;
  onChange:    (v: string) => void;
  placeholder?: string;
  type?:        string;
  ocrConfidence?: number;
}

function FormField({ label, value, onChange, placeholder, type = "text", ocrConfidence }: FormFieldProps) {
  return (
    <div className="space-y-1">
      <label className="text-xs font-medium text-muted-foreground flex items-center gap-1.5">
        {label}
        {ocrConfidence != null && ocrConfidence > 0 && (
          <span className="text-[10px] font-normal text-blue-600/80">
            OCR {Math.round(ocrConfidence <= 1 ? ocrConfidence * 100 : ocrConfidence)}%
          </span>
        )}
      </label>
      <Input
        type={type}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        className="h-8 text-sm"
      />
    </div>
  );
}

// ─── Props ────────────────────────────────────────────────────────────────────

interface EvaluationPanelProps {
  sheetId: string;
  detail:  SheetEvaluationDetail;
}

// ─── Component ────────────────────────────────────────────────────────────────

export function EvaluationPanel({ sheetId, detail }: EvaluationPanelProps) {
  const qc = useQueryClient();
  const router = useRouter();
  const [saveOk, setSaveOk] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [notesOpen, setNotesOpen] = useState(false);
  const initialised = useRef(false);

  // ── Load existing ───────────────────────────────────────────────────────────
  const { data: existing, isLoading } = useQuery<ManualEvaluation | null>({
    queryKey: ["manual-evaluation", sheetId],
    queryFn: async () => {
      try {
        const { data } = await manualEvaluationApi.getBySheet(sheetId);
        return data;
      } catch (err: unknown) {
        if ((err as { response?: { status?: number } }).response?.status === 404) return null;
        throw err;
      }
    },
    enabled: Boolean(sheetId),
    retry:   false,
    staleTime: 60_000,
  });

  // ── Form reducer ─────────────────────────────────────────────────────────────
  const [form, dispatch] = useReducer(reduce, initState(detail, null));

  useEffect(() => {
    if (isLoading) return;
    if (!initialised.current) {
      dispatch({ type: "INIT", payload: initState(detail, existing ?? null) });
      initialised.current = true;
    }
  }, [isLoading, existing, detail]);

  // ── Computed totals ──────────────────────────────────────────────────────────
  const summary = useMemo(() => {
    const awarded = form.questions.reduce((s, q) => s + (parseFloat(String(q.awarded)) || 0), 0);
    const max     = form.questions.reduce((s, q) => s + (parseFloat(String(q.max_marks)) || 0), 0);
    const pct     = max > 0 ? parseFloat(((awarded / max) * 100).toFixed(2)) : 0;
    return { awarded, max, pct, grade: computeGrade(pct), pass: pct >= 33 };
  }, [form.questions]);

  // ── Validation ───────────────────────────────────────────────────────────────
  const errors = useMemo(() =>
    form.questions
      .filter((q) => (parseFloat(String(q.awarded)) || 0) > (parseFloat(String(q.max_marks)) || 0))
      .map((q) => `Q${q.number}: awarded exceeds max marks`),
    [form.questions],
  );

  const [saveError, setSaveError] = useState<string | null>(null);
  const [aiError, setAiError] = useState<string | null>(null);
  const [savedEvalId, setSavedEvalId] = useState<string | null>(null);

  const { mutate: runAiEvaluation, isPending: aiStarting } = useMutation({
    mutationFn: async () => {
      const evalId = existing?.id ?? savedEvalId;
      if (!evalId) throw new Error("Save the evaluation before running AI.");
      if (existing?.evaluation_job_id) {
        return { id: existing.evaluation_job_id };
      }
      const { data } = await evaluationPipelineApi.fromManual(evalId);
      return data;
    },
    onSuccess: (job) => {
      setAiError(null);
      qc.invalidateQueries({ queryKey: ["manual-evaluation", sheetId] });
      router.push(`/evaluations/${job.id}`);
    },
    onError: (err: unknown) => {
      const axErr = err as { response?: { data?: { detail?: string } }; message?: string };
      setAiError(axErr.response?.data?.detail ?? axErr.message ?? "Could not start AI evaluation.");
    },
  });

  // ── Field change helper ───────────────────────────────────────────────────
  // Stable callback — FormField onChange props call this instead of
  // creating per-field lambdas that capture stale closures.
  const setField = useCallback(
    (field: keyof Omit<FormState, "questions">, value: string) =>
      dispatch({ type: "SET", field, value }),
    [],
  );

  // ── Mutation ─────────────────────────────────────────────────────────────────
  // Always use POST (upsert) — the backend handles create-or-update atomically.
  // This eliminates the POST→PATCH race condition where `existing` might be
  // stale if the previous save's refetch hasn't settled yet.
  const { mutate: save, isPending: saving } = useMutation({
    mutationFn: async (status: "draft" | "saved") => {
      // Send every field exactly as typed — never convert "" to null.
      // Empty string IS a valid value (clears the field).
      // The backend uses model_fields_set so only sent keys are written.
      const payload: ManualEvaluationSave = {
        sheet_id:        sheetId,
        student_name:    form.studentName,
        roll_number:     form.rollNumber,
        class_name:      form.className,
        section:         form.section,
        subject:         form.subject,
        exam_name:       form.examName,
        student_email:   form.studentEmail,
        teacher_name:    form.teacherName,
        teacher_email:   form.teacherEmail,
        evaluation_date: form.evaluationDate || null,
        notes:           form.notes,
        status,
        questions: form.questions.map((q, i) => ({
          number:        Number(q.number) || i + 1,
          max_marks:     parseFloat(String(q.max_marks)) || 0,
          awarded:       parseFloat(String(q.awarded))   || 0,
          feedback:      q.feedback,
          teacher_notes: q.teacher_notes,
          status:        q.status,
        })),
      };
      // Always POST — backend upserts on sheet_id uniqueness
      const { data } = await manualEvaluationApi.save(payload);
      return data.evaluation;
    },
    onSuccess: (savedEval) => {
      setSavedEvalId(savedEval.id);
      // Update this evaluation in cache immediately (no round-trip)
      qc.setQueryData(["manual-evaluation", sheetId], savedEval);
      qc.invalidateQueries({ queryKey: ["teacher-results"] });
      qc.invalidateQueries({ queryKey: ["teacher-results-page"] });
      qc.invalidateQueries({ queryKey: ["teacher-dashboard"] });
      qc.invalidateQueries({ queryKey: ["evaluations"] });
      setSaveError(null);
      setSaveOk(true);
      if (timer.current) clearTimeout(timer.current);
      timer.current = setTimeout(() => setSaveOk(false), 3000);
    },
    onError: (err: unknown) => {
      const axErr = err as { response?: { data?: { detail?: string }; status?: number }; message?: string };
      const msg =
        axErr.response?.data?.detail ??
        axErr.message ??
        "Save failed. Please try again.";
      setSaveError(msg);
    },
  });

  const onQChange = useCallback(
    (i: number, f: keyof QuestionDraft, v: string | number | QuestionStatus) =>
      dispatch({ type: "SET_Q", index: i, field: f, value: v }),
    [],
  );
  const onAddQ    = useCallback(() => dispatch({ type: "ADD_Q" }), []);
  const onRemoveQ = useCallback((i: number) => dispatch({ type: "REMOVE_Q", index: i }), []);

  if (isLoading) {
    return (
      <Card><CardContent className="flex min-h-[320px] items-center justify-center">
        <Loader2 className="h-7 w-7 animate-spin text-muted-foreground" />
      </CardContent></Card>
    );
  }

  const hasErrors = errors.length > 0;
  const ocrConf = detail.extracted_student_info?.confidence ?? {};

  return (
    <Card className="border shadow-sm">
      <CardHeader className="border-b pb-3">
        <div className="flex items-start justify-between gap-2">
          <div>
            <CardTitle className="text-base">Evaluation</CardTitle>
            {existing && (
              <p className="mt-0.5 text-xs text-muted-foreground">
                {existing.status === "saved" ? "✓ Saved" : "Draft"} · {new Date(existing.updated_at).toLocaleDateString()}
              </p>
            )}
          </div>
          {summary.max > 0 && (
            <div className="flex items-center gap-1.5 flex-shrink-0">
              <Badge className={cn("text-sm font-bold px-2.5 py-0.5", getGradeColor(summary.grade))}>
                {summary.grade}
              </Badge>
              <span className={cn("text-xs font-semibold px-2 py-0.5 rounded-full",
                summary.pass
                  ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/30 dark:text-emerald-400"
                  : "bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-400")}>
                {summary.pass ? "Pass" : "Fail"}
              </span>
            </div>
          )}
        </div>
      </CardHeader>

      <CardContent className="pt-4 space-y-5 overflow-y-auto">

        {/* ── Student Information ───────────────────────────────────────── */}
        <section className="space-y-3">
          <div className="flex items-center gap-2">
            <User className="h-3.5 w-3.5 text-muted-foreground" />
            <p className="text-xs font-semibold uppercase tracking-widest text-muted-foreground">
              Student Information
            </p>
          </div>

          <FormField label="Student Name" value={form.studentName} onChange={(v) => setField("studentName", v)} placeholder="Full name" ocrConfidence={!existing?.student_name ? ocrConf.student_name : undefined} />
          <div className="grid grid-cols-2 gap-2">
            <FormField label="Roll Number" value={form.rollNumber} onChange={(v) => setField("rollNumber", v)} placeholder="e.g. R001" ocrConfidence={!existing?.roll_number ? ocrConf.roll_number : undefined} />
            <FormField label="Class" value={form.className} onChange={(v) => setField("className", v)} placeholder="e.g. 10" ocrConfidence={!existing?.class_name ? ocrConf.class_name : undefined} />
          </div>
          <div className="grid grid-cols-2 gap-2">
            <FormField label="Section" value={form.section} onChange={(v) => setField("section", v)} placeholder="e.g. A" ocrConfidence={!existing?.section ? ocrConf.section : undefined} />
            <FormField label="Subject" value={form.subject} onChange={(v) => setField("subject", v)} placeholder="e.g. Maths" />
          </div>
          <FormField label="Student Email" value={form.studentEmail} onChange={(v) => setField("studentEmail", v)} placeholder="student@school.edu" type="email" ocrConfidence={!existing?.student_email ? ocrConf.email : undefined} />
          <FormField label="Exam Name"      value={form.examName}       onChange={(v) => setField("examName", v)}       placeholder="e.g. Mid-Term 2024" />
          <div className="grid grid-cols-2 gap-2">
            <FormField label="Teacher Name" value={form.teacherName}    onChange={(v) => setField("teacherName", v)}    placeholder="Your name" />
            <FormField label="Email"        value={form.teacherEmail}   onChange={(v) => setField("teacherEmail", v)}   placeholder="you@school.edu" type="email" />
          </div>
          <FormField label="Evaluation Date" value={form.evaluationDate} onChange={(v) => setField("evaluationDate", v)} type="date" />
        </section>

        {/* ── Questions ────────────────────────────────────────────────── */}
        <section className="space-y-3">
          <div className="flex items-center justify-between">
            <p className="text-xs font-semibold uppercase tracking-widest text-muted-foreground">
              Questions ({form.questions.length})
            </p>
            <Button type="button" variant="outline" size="sm" className="h-7 gap-1.5 text-xs"
              onClick={onAddQ}>
              <Plus className="h-3.5 w-3.5" /> Add Question
            </Button>
          </div>
          <div className="space-y-3">
            {form.questions.map((q, i) => (
              <QuestionRow
                key={`q-${i}`}
                question={q}
                index={i}
                onChange={onQChange}
                onRemove={onRemoveQ}
                canRemove={form.questions.length > 1}
              />
            ))}
          </div>
        </section>

        {/* ── Summary Card ─────────────────────────────────────────────── */}
        <section className="rounded-xl border bg-gradient-to-br from-muted/40 to-muted/20 p-4 space-y-4">
          <p className="text-xs font-semibold uppercase tracking-widest text-muted-foreground">
            Marks Summary
          </p>

          <div className="grid grid-cols-2 gap-3">
            {[
              { label: "Maximum Marks", value: summary.max.toFixed(1) },
              { label: "Obtained Marks", value: summary.awarded.toFixed(1) },
            ].map(({ label, value }) => (
              <div key={label} className="rounded-lg bg-background border px-3 py-2">
                <p className="text-xs text-muted-foreground">{label}</p>
                <p className="text-lg font-bold tabular-nums">{value}</p>
              </div>
            ))}
          </div>

          <div className="rounded-lg bg-background border px-3 py-2 flex items-center justify-between">
            <div>
              <p className="text-xs text-muted-foreground">Percentage</p>
              <p className="text-xl font-bold tabular-nums">{summary.pct.toFixed(1)}%</p>
            </div>
            <div className="text-right">
              <p className="text-xs text-muted-foreground">Result</p>
              <div className="flex items-center gap-2 mt-0.5">
                <Badge className={cn("text-base font-bold px-3 py-1", getGradeColor(summary.grade))}>
                  {summary.grade}
                </Badge>
                <span className={cn("text-sm font-semibold px-2.5 py-1 rounded-full border",
                  summary.pass
                    ? "border-emerald-300 bg-emerald-50 text-emerald-700 dark:border-emerald-700 dark:bg-emerald-950 dark:text-emerald-400"
                    : "border-red-300 bg-red-50 text-red-700 dark:border-red-700 dark:bg-red-950 dark:text-red-400")}>
                  {summary.pass ? "✓ Pass" : "✗ Fail"}
                </span>
              </div>
            </div>
          </div>

          {/* Score bar */}
          <div className="space-y-1">
            <div className="h-2.5 rounded-full bg-muted overflow-hidden">
              <div
                className={cn("h-full rounded-full transition-all duration-500",
                  summary.pct >= 80 ? "bg-emerald-500"
                    : summary.pct >= 50 ? "bg-yellow-400"
                      : summary.pct >= 33 ? "bg-orange-400"
                        : "bg-red-500")}
                style={{ width: `${Math.min(summary.pct, 100)}%` }}
              />
            </div>
            <div className="flex justify-between text-xs text-muted-foreground">
              {GRADE_THRESHOLDS.map(([t, g]) => (
                <span key={g} className={cn(summary.grade === g && "font-bold text-foreground")}>
                  {g}
                </span>
              ))}
              <span className={cn(summary.grade === "F" && "font-bold text-foreground")}>F</span>
            </div>
          </div>
        </section>

        {/* ── Teacher Notes (collapsible) ───────────────────────────────── */}
        <section className="border rounded-lg overflow-hidden">
          <button type="button"
            className="flex w-full items-center justify-between px-4 py-2.5 text-xs font-semibold uppercase tracking-widest text-muted-foreground hover:bg-muted/40 transition-colors"
            onClick={() => setNotesOpen((o) => !o)}>
            General Notes
            {notesOpen ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
          </button>
          {notesOpen && (
            <div className="px-4 pb-4 pt-2">
              <Textarea
                value={form.notes}
                onChange={(e) => dispatch({ type: "SET", field: "notes", value: e.target.value })}
                placeholder="Internal notes visible only to you…"
                className="min-h-[80px] text-sm"
              />
            </div>
          )}
        </section>

        {/* ── Validation errors ─────────────────────────────────────────── */}
        {hasErrors && (
          <div className="rounded-lg border border-destructive/50 bg-destructive/5 p-3 space-y-1">
            <p className="text-xs font-semibold text-destructive flex items-center gap-1.5">
              <AlertCircle className="h-3.5 w-3.5" /> Fix before saving:
            </p>
            {errors.map((e, i) => <p key={i} className="text-xs text-destructive pl-5">{e}</p>)}
          </div>
        )}

        {/* ── Save error ────────────────────────────────────────────────── */}
        {saveError && (
          <div className="rounded-lg border border-destructive/50 bg-destructive/5 p-3 flex items-start gap-2">
            <AlertCircle className="h-4 w-4 text-destructive flex-shrink-0 mt-0.5" />
            <div>
              <p className="text-xs font-semibold text-destructive">Save failed</p>
              <p className="text-xs text-destructive/80 mt-0.5">{saveError}</p>
            </div>
          </div>
        )}

        {/* ── Actions ──────────────────────────────────────────────────── */}
        <div className="flex flex-col gap-2 pt-1">
          <Button type="button" className="w-full gap-2"
            disabled={saving || hasErrors}
            onClick={() => save("saved")}>
            {saving ? <Loader2 className="h-4 w-4 animate-spin" />
              : saveOk ? <CheckCircle2 className="h-4 w-4" />
                : <Save className="h-4 w-4" />}
            {saving ? "Saving…" : saveOk ? "Saved!" : "Save Evaluation"}
          </Button>
          <Button
            type="button"
            variant="secondary"
            className="w-full gap-2"
            disabled={saving || aiStarting || hasErrors || !(existing?.id || savedEvalId)}
            onClick={() => runAiEvaluation()}
          >
            {aiStarting
              ? <Loader2 className="h-4 w-4 animate-spin" />
              : <Sparkles className="h-4 w-4" />}
            Run AI Evaluation
          </Button>
          {aiError && (
            <p className="text-xs text-destructive">{aiError}</p>
          )}
          <Button type="button" variant="outline" size="sm"
            className="w-full text-xs text-muted-foreground"
            disabled={saving}
            onClick={() => save("draft")}>
            Save as Draft
          </Button>
        </div>

      </CardContent>
    </Card>
  );
}

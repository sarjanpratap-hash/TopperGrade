"use client";

/**
 * /evaluations/[id] — AI Evaluation Review Screen
 *
 * Left  : PDF viewer of the uploaded student answer sheet
 * Right : AI-generated evaluation panel (editable by teacher)
 *         - Student info (name, roll, class, section)
 *         - Run AI Evaluation button
 *         - Summary card (marks, %, grade, pass/fail)
 *         - Per-question results (awarded marks + feedback — editable)
 *         - Save + Export buttons
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { useParams } from "next/navigation";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import dynamic from "next/dynamic";
import {
  ArrowLeft, Save, Sparkles, Loader2, Download, CheckCircle2,
  AlertTriangle, X, ChevronDown, ChevronRight, BookOpen,
} from "lucide-react";
import Link from "next/link";
import { evaluationPipelineApi, downloadBlob } from "@/lib/api";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { AnswerMappingPanel } from "@/components/evaluation/AnswerMappingPanel";
import type { EvalQuestionResult, EvaluationJobStatus } from "@/lib/types";

// ─── PDF Viewer (SSR-safe) ────────────────────────────────────────────────────

const PdfViewer = dynamic(() => import("@/components/pdf/PdfViewer"), {
  ssr: false,
  loading: () => (
    <div className="flex min-h-[300px] items-center justify-center rounded-xl border bg-muted/20">
      <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
    </div>
  ),
});

// ─── Status badge ─────────────────────────────────────────────────────────────

const STATUS_META: Record<EvaluationJobStatus, { label: string; cls: string }> = {
  uploaded:         { label: "Uploaded",           cls: "bg-slate-100 text-slate-700 border-slate-300" },
  ocr_processing:   { label: "OCR Processing…",    cls: "bg-blue-100 text-blue-700 border-blue-300" },
  ocr_complete:     { label: "OCR Complete",        cls: "bg-sky-100 text-sky-700 border-sky-300" },
  ai_evaluating:    { label: "AI Evaluating…",      cls: "bg-purple-100 text-purple-700 border-purple-300" },
  ready_for_review: { label: "Ready for Review",    cls: "bg-amber-100 text-amber-700 border-amber-300" },
  needs_teacher_review: { label: "Needs Mapping Review", cls: "bg-orange-100 text-orange-700 border-orange-300" },
  completed:        { label: "Completed",           cls: "bg-green-100 text-green-700 border-green-300" },
  failed:           { label: "Failed",              cls: "bg-red-100 text-red-700 border-red-300" },
};

function StatusBadge({ value }: { value: EvaluationJobStatus }) {
  const m = STATUS_META[value] ?? STATUS_META.uploaded;
  return (
    <span className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium border ${m.cls}`}>
      {m.label}
    </span>
  );
}

function gradeColor(grade: string | null | undefined): string {
  const map: Record<string, string> = {
    "A+": "text-emerald-700", "A": "text-green-700",
    "B+": "text-teal-700",    "B": "text-blue-700",
    "C":  "text-yellow-700",  "D": "text-orange-700", "F": "text-red-700",
  };
  return map[grade ?? ""] ?? "text-foreground";
}

const POLLING_STATUSES: EvaluationJobStatus[] = [
  "ocr_processing", "ocr_complete", "ai_evaluating",
];

// ─── Field wrapper ────────────────────────────────────────────────────────────

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="space-y-1">
      <label className="text-[11px] font-medium text-muted-foreground uppercase tracking-wide">{label}</label>
      {children}
    </div>
  );
}

// ─── Question result card ─────────────────────────────────────────────────────

interface QCardProps {
  index:    number;
  result:   EvalQuestionResult;
  isOpen:   boolean;
  onToggle: (i: number) => void;
  onChange: (i: number, patch: Partial<EvalQuestionResult>) => void;
  disabled: boolean;
}

function QuestionResultCard({ index, result, isOpen, onToggle, onChange, disabled }: QCardProps) {
  const pct      = result.max_marks > 0 ? result.awarded_marks / result.max_marks * 100 : 0;
  const isFullMk = result.awarded_marks >= result.max_marks;
  const isZero   = result.awarded_marks === 0;

  return (
    <div className={`rounded-xl border transition-all ${
      isFullMk ? "border-green-200 bg-green-50/30"
      : isZero ? "border-red-200 bg-red-50/20"
               : "border-amber-200 bg-amber-50/20"
    }`}>
      {/* Header */}
      <div
        className="flex items-center gap-2 px-3 py-2.5 cursor-pointer"
        onClick={() => onToggle(index)}
      >
        <span className="h-6 w-6 rounded-full bg-muted flex items-center justify-center text-xs font-bold text-muted-foreground shrink-0">
          {result.question_number}
        </span>
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 flex-wrap">
            <span className={`text-xs font-semibold ${isFullMk ? "text-green-700" : isZero ? "text-red-700" : "text-amber-700"}`}>
              {result.awarded_marks}/{result.max_marks} marks
            </span>
            <span className="text-[10px] text-muted-foreground">({pct.toFixed(0)}%)</span>
            {result.mapping_confidence != null && (
              <span className={`text-[10px] px-1.5 py-0.5 rounded border ${
                result.mapping_confidence >= 80 ? "bg-green-50 text-green-700 border-green-200"
                : "bg-red-50 text-red-700 border-red-200"
              }`}>
                Map {Math.round(result.mapping_confidence)}%
              </span>
            )}
            {result.confidence != null && (
              <span className={`text-[10px] px-1.5 py-0.5 rounded border ${
                result.confidence >= 75 ? "bg-green-50 text-green-700 border-green-200"
                : result.confidence >= 50 ? "bg-amber-50 text-amber-700 border-amber-200"
                                          : "bg-red-50 text-red-700 border-red-200"
              }`}>
                AI {Math.round(result.confidence)}%
              </span>
            )}
          </div>
          <p className="text-[10px] text-muted-foreground truncate mt-0.5">{result.feedback}</p>
        </div>
        {isOpen ? <ChevronDown className="h-3.5 w-3.5 text-muted-foreground shrink-0" /> : <ChevronRight className="h-3.5 w-3.5 text-muted-foreground shrink-0" />}
      </div>

      {/* Expanded editor */}
      {isOpen && (
        <div className="px-3 pb-3 pt-1 border-t space-y-2.5">
          <div className="grid grid-cols-2 gap-2">
            <Field label="Awarded Marks">
              <Input
                type="number" min={0} max={result.max_marks} step={0.5}
                value={result.awarded_marks}
                onChange={(e) => onChange(index, { awarded_marks: Math.min(result.max_marks, parseFloat(e.target.value) || 0) })}
                className="h-7 text-xs"
                disabled={disabled}
              />
            </Field>
            <Field label={`Max Marks (${result.max_marks})`}>
              <Input value={result.max_marks} readOnly className="h-7 text-xs bg-muted/20" />
            </Field>
          </div>

          <Field label="Correct Answer (from key)">
            <Textarea value={result.correct_answer} readOnly rows={2} className="text-xs resize-none bg-muted/20" />
          </Field>

          <Field label="Student's Answer (OCR extracted)">
            <Textarea
              value={result.student_answer}
              onChange={(e) => onChange(index, { student_answer: e.target.value })}
              rows={2} className="text-xs resize-none"
              disabled={disabled}
            />
          </Field>

          <Field label="Feedback (editable)">
            <Textarea
              value={result.feedback}
              onChange={(e) => onChange(index, { feedback: e.target.value })}
              rows={2} className="text-xs resize-none"
              disabled={disabled}
            />
          </Field>
        </div>
      )}
    </div>
  );
}

// ─── Page ─────────────────────────────────────────────────────────────────────

export default function EvaluationReviewPage() {
  const params = useParams<{ id: string }>();
  const jobId  = params.id;
  const qc     = useQueryClient();

  const [runError,   setRunError]   = useState<string | null>(null);
  const [runMessage, setRunMessage] = useState<string | null>(null);
  const [runInFlight, setRunInFlight] = useState(false);

  const { data: job, isLoading, isError } = useQuery({
    queryKey: ["evalJob", jobId],
    queryFn:  () => evaluationPipelineApi.get(jobId).then((r) => r.data),
    enabled:  Boolean(jobId),
    staleTime: 5_000,
    retry: 1,
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      if (runInFlight) return 2_000;
      return status && POLLING_STATUSES.includes(status) ? 2_000 : false;
    },
  });

  // ── PDF state ──────────────────────────────────────────────────────────────
  const [pdfData,      setPdfData]      = useState<ArrayBuffer | null>(null);
  const [pdfLoading,   setPdfLoading]   = useState(false);
  const [pdfError,     setPdfError]     = useState<string | null>(null);

  useEffect(() => {
    if (!jobId) return;
    let cancelled = false;
    setPdfLoading(true);
    setPdfError(null);
    evaluationPipelineApi.fetchPdf(jobId)
      .then(({ arrayBuffer }) => {
        if (!cancelled) setPdfData(arrayBuffer);
      })
      .catch((e: unknown) => {
        const msg = e instanceof Error ? e.message : String(e);
        if (!cancelled) {
          if (msg.includes("404") || msg.toLowerCase().includes("not found")) {
            setPdfError("Original uploaded PDF not found. The file may have been moved or deleted.");
          } else {
            setPdfError(msg || "Could not load PDF.");
          }
        }
      })
      .finally(() => { if (!cancelled) setPdfLoading(false); });
    return () => { cancelled = true; };
  }, [jobId]);

  // ── Editable state ─────────────────────────────────────────────────────────
  const [studentName,    setStudentName]    = useState("");
  const [studentRoll,    setStudentRoll]    = useState("");
  const [studentClass,   setStudentClass]   = useState("");
  const [studentSection, setStudentSection] = useState("");
  const [results,        setResults]        = useState<EvalQuestionResult[]>([]);
  const [openIdx,        setOpenIdx]        = useState(-1);
  const [isDirty,        setIsDirty]        = useState(false);

  const initialised = useRef(false);
  useEffect(() => {
    if (!job || initialised.current) return;
    initialised.current = true;
    setStudentName(job.student_name    ?? "");
    setStudentRoll(job.student_roll    ?? "");
    setStudentClass(job.student_class  ?? "");
    setStudentSection(job.student_section ?? "");
    setResults(job.question_results ?? []);
  }, [job]);

  // Sync UI when backend status advances (polling during OCR / AI grading)
  const prevStatusRef = useRef<EvaluationJobStatus | null>(null);
  useEffect(() => {
    if (!job) return;
    const prev = prevStatusRef.current;
    prevStatusRef.current = job.status;

    if (
      POLLING_STATUSES.includes(job.status) ||
      (prev && POLLING_STATUSES.includes(prev) && !POLLING_STATUSES.includes(job.status))
    ) {
      if (job.question_results && job.question_results.length > 0) {
        setResults(job.question_results);
      }
      if (job.student_name) setStudentName(job.student_name);
      if (job.student_roll) setStudentRoll(job.student_roll);
      if (job.student_class) setStudentClass(job.student_class);
      if (job.student_section) setStudentSection(job.student_section);
    }

    if (job.status === "ready_for_review" || job.status === "completed") {
      setRunError(null);
    }
    if (job.status === "failed" && job.error_message) {
      setRunError(job.error_message);
    }
  }, [job]);

  const formRef = useRef({ studentName, studentRoll, studentClass, studentSection, results });
  useEffect(() => {
    formRef.current = { studentName, studentRoll, studentClass, studentSection, results };
  });

  function markDirty() { setIsDirty(true); }

  const onResultChange = useCallback((idx: number, patch: Partial<EvalQuestionResult>) => {
    setResults((prev) => {
      const updated = [...prev];
      updated[idx]  = { ...updated[idx], ...patch };
      return updated;
    });
    markDirty();
  }, []);

  const toggleOpen = useCallback((idx: number) => {
    setOpenIdx((prev) => (prev === idx ? -1 : idx));
  }, []);

  // Derived: recalculate from current results
  const totalAwarded = results.reduce((s, r) => s + (r.awarded_marks || 0), 0);
  const totalMax     = results.reduce((s, r) => s + (r.max_marks || 0), 0);
  const pct          = totalMax > 0 ? Math.round(totalAwarded / totalMax * 100) : 0;
  const grade        = pct >= 90 ? "A+" : pct >= 80 ? "A" : pct >= 70 ? "B+" : pct >= 60 ? "B" : pct >= 50 ? "C" : pct >= 33 ? "D" : "F";
  const passFail     = pct >= 33 ? "Pass" : "Fail";

  // ── Save mutation ──────────────────────────────────────────────────────────
  const [saveError,   setSaveError]   = useState<string | null>(null);
  const [saveSuccess, setSaveSuccess] = useState(false);

  const saveMutation = useMutation({
    mutationFn: () => {
      const f = formRef.current;
      return evaluationPipelineApi.update(jobId, {
        student_name:     f.studentName    || null,
        student_roll:     f.studentRoll    || null,
        student_class:    f.studentClass   || null,
        student_section:  f.studentSection || null,
        question_results: f.results,
        status: f.results.length > 0 ? "completed" : undefined,
      }).then((r) => r.data);
    },
    onSuccess: (updated) => {
      qc.setQueryData(["evalJob", jobId], updated);
      qc.invalidateQueries({ queryKey: ["evaluations"] });
      qc.invalidateQueries({ queryKey: ["teacher-dashboard"] });
      qc.invalidateQueries({ queryKey: ["teacher-results"] });
      qc.invalidateQueries({ queryKey: ["teacher-results-page"] });
      if (job?.sheet_id) {
        qc.invalidateQueries({ queryKey: ["manual-evaluation", job.sheet_id] });
      }
      setIsDirty(false);
      setSaveError(null);
      setSaveSuccess(true);
      setTimeout(() => setSaveSuccess(false), 3_000);
    },
    onError: (err: Error) => setSaveError(err.message ?? "Save failed."),
  });

  // ── Run AI evaluation ──────────────────────────────────────────────────────
  const runMutation = useMutation({
    mutationFn: () => evaluationPipelineApi.run(jobId).then((r) => r.data),
    onMutate: () => {
      setRunInFlight(true);
      setRunError(null);
      qc.invalidateQueries({ queryKey: ["evalJob", jobId] });
    },
    onSuccess: (data) => {
      qc.setQueryData(["evalJob", jobId], data.job);
      qc.invalidateQueries({ queryKey: ["evaluations"] });
      qc.invalidateQueries({ queryKey: ["teacher-dashboard"] });
      qc.invalidateQueries({ queryKey: ["teacher-results"] });
      qc.invalidateQueries({ queryKey: ["teacher-results-page"] });
      if (data.job?.sheet_id) {
        qc.invalidateQueries({ queryKey: ["manual-evaluation", data.job.sheet_id] });
      }
      setResults(data.job.question_results ?? []);
      setStudentName(data.job.student_name    ?? studentName);
      setRunMessage(data.message);
      setRunError(null);
      setIsDirty(true);
      setTimeout(() => setRunMessage(null), 8_000);
    },
    onError: (err: Error) => {
      const msg = err.message ?? "";
      if (msg.toLowerCase().includes("network") || msg.toLowerCase().includes("econnrefused")) {
        setRunError("Server not reachable. Make sure the backend is running and try again.");
      } else {
        setRunError(msg || "AI evaluation failed. Please try again.");
      }
      qc.invalidateQueries({ queryKey: ["evalJob", jobId] });
    },
    onSettled: () => {
      setRunInFlight(false);
    },
  });

  const isBusy = saveMutation.isPending || runMutation.isPending || runInFlight
    || (job ? POLLING_STATUSES.includes(job.status) : false);

  // ── Loading / error states ─────────────────────────────────────────────────
  if (isLoading) {
    return (
      <DashboardLayout title="Evaluation Review">
        <div className="flex items-center justify-center min-h-[50vh]">
          <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
        </div>
      </DashboardLayout>
    );
  }

  if (isError || !job) {
    return (
      <DashboardLayout title="Not Found">
        <div className="text-center py-20">
          <BookOpen className="h-10 w-10 mx-auto mb-4 opacity-30" />
          <h3 className="font-semibold text-lg mb-2">Evaluation job not found</h3>
          <Button asChild variant="outline">
            <Link href="/evaluations"><ArrowLeft className="h-4 w-4 mr-2" />Back to Queue</Link>
          </Button>
        </div>
      </DashboardLayout>
    );
  }

  return (
    <DashboardLayout title="AI Evaluation Review" fullWidth>
      <div className="flex flex-col gap-3">

        {/* ── Top bar ─────────────────────────────────────────────────────── */}
        <div className="flex flex-col sm:flex-row sm:items-center gap-3">
          <div className="flex items-center gap-2 min-w-0 flex-1">
            <Button asChild variant="ghost" size="icon" className="h-8 w-8 shrink-0">
              <Link href="/evaluations"><ArrowLeft className="h-4 w-4" /></Link>
            </Button>
            <div className="min-w-0">
              <h2 className="text-base font-bold truncate flex items-center gap-2">
                <Sparkles className="h-4 w-4 text-primary shrink-0" />
                {job.display_name || job.student_name || job.original_filename || "Evaluation Review"}
              </h2>
              <p className="text-xs text-muted-foreground">
                {job.exam_name || "—"}
                {job.student_roll ? ` · Roll: ${job.student_roll}` : ""}
              </p>
            </div>
            <StatusBadge value={job.status} />
          </div>

          <div className="flex items-center gap-2 shrink-0">
            {job.sheet_id && (
              <Button asChild variant="outline" size="sm">
                <Link href={`/dashboard/evaluation/${job.sheet_id}`}>
                  Open Manual Evaluation
                </Link>
              </Button>
            )}
            {isDirty && !saveMutation.isPending && (
              <span className="text-xs text-amber-600 flex items-center gap-1">
                <div className="h-1.5 w-1.5 rounded-full bg-amber-500 animate-pulse" />
                Unsaved changes
              </span>
            )}
            {saveSuccess && (
              <span className="text-xs text-green-700 flex items-center gap-1">
                <CheckCircle2 className="h-3 w-3" /> Saved
              </span>
            )}
            <Button
              variant="outline" size="sm"
              onClick={async () => {
                const blob = await evaluationPipelineApi.exportSingle(jobId).then((r) => r.data);
                const name = job.student_name || job.original_filename || jobId;
                downloadBlob(blob, `evaluation_${name}.xlsx`);
              }}
              disabled={isBusy}
            >
              <Download className="h-3.5 w-3.5 mr-1.5" />Export
            </Button>
            <Button
              onClick={() => saveMutation.mutate()}
              disabled={isBusy}
              size="sm"
              variant={isDirty ? "default" : "outline"}
            >
              {saveMutation.isPending
                ? <><Loader2 className="h-3.5 w-3.5 mr-1.5 animate-spin" />Saving…</>
                : <><Save className="h-3.5 w-3.5 mr-1.5" />Save</>}
            </Button>
          </div>
        </div>

        {/* Banners */}
        {runMessage && (
          <div className="flex items-start gap-2 px-4 py-2.5 rounded-xl border border-green-200 bg-green-50 text-green-800 text-sm">
            <CheckCircle2 className="h-4 w-4 mt-0.5 shrink-0" />
            <span className="flex-1">{runMessage}</span>
            <button onClick={() => setRunMessage(null)}><X className="h-3.5 w-3.5 opacity-60 hover:opacity-100" /></button>
          </div>
        )}
        {runError && (
          <div className="flex items-start gap-2 px-4 py-2.5 rounded-xl border border-amber-300 bg-amber-50 text-amber-800 text-sm">
            <AlertTriangle className="h-4 w-4 mt-0.5 shrink-0" />
            <span className="flex-1">{runError}</span>
            <button onClick={() => setRunError(null)}><X className="h-3.5 w-3.5 opacity-60 hover:opacity-100" /></button>
          </div>
        )}
        {saveError && (
          <div className="flex items-start gap-2 px-4 py-2.5 rounded-xl border border-destructive/40 bg-destructive/5 text-destructive text-sm">
            <AlertTriangle className="h-4 w-4 mt-0.5 shrink-0" />
            <span className="flex-1">{saveError}</span>
            <button onClick={() => setSaveError(null)}><X className="h-3.5 w-3.5 opacity-60 hover:opacity-100" /></button>
          </div>
        )}

        {/* ── Two-column layout ──────────────────────────────────────────── */}
        <div className="flex gap-4" style={{ height: "calc(100vh - 230px)" }}>

          {/* LEFT: PDF viewer ───────────────────────────────────────────── */}
          <div className="flex-1 min-w-0 rounded-xl border bg-card overflow-hidden">
            <PdfViewer
              fileData={pdfData}
              loading={pdfLoading}
              error={pdfError ?? undefined}
            />
          </div>

          {/* RIGHT: Evaluation panel ────────────────────────────────────── */}
          <div className="w-[460px] shrink-0 flex flex-col gap-3 overflow-y-auto">

            {/* Student info */}
            <Card>
              <CardHeader className="pb-2 pt-3 px-4">
                <CardTitle className="text-sm font-semibold">Student Information</CardTitle>
              </CardHeader>
              <CardContent className="px-4 pb-4 grid grid-cols-2 gap-2.5">
                <Field label="Student Name">
                  <Input value={studentName}    onChange={(e) => { setStudentName(e.target.value);    markDirty(); }} className="h-8 text-sm" disabled={isBusy} placeholder="e.g. Rahul Sharma" />
                </Field>
                <Field label="Roll Number">
                  <Input value={studentRoll}    onChange={(e) => { setStudentRoll(e.target.value);    markDirty(); }} className="h-8 text-sm" disabled={isBusy} placeholder="e.g. 24CS101" />
                </Field>
                <Field label="Class">
                  <Input value={studentClass}   onChange={(e) => { setStudentClass(e.target.value);   markDirty(); }} className="h-8 text-sm" disabled={isBusy} placeholder="e.g. 10A" />
                </Field>
                <Field label="Section">
                  <Input value={studentSection} onChange={(e) => { setStudentSection(e.target.value); markDirty(); }} className="h-8 text-sm" disabled={isBusy} placeholder="e.g. B" />
                </Field>
              </CardContent>
            </Card>

            {(job.status === "ready_for_review" || job.status === "completed" || job.status === "needs_teacher_review") && (
              <AnswerMappingPanel
                jobId={jobId}
                onApplied={() => {
                  void qc.invalidateQueries({ queryKey: ["evalJob", jobId] });
                  setRunMessage("Mapping applied and evaluation re-graded.");
                }}
              />
            )}

            {/* Run AI evaluation */}
            {(job.status === "uploaded" || job.status === "ocr_complete" || job.status === "failed") && (
              <div className="flex flex-col gap-2 p-4 rounded-xl border border-dashed border-primary/30 bg-primary/3">
                <div className="flex items-center gap-2">
                  <Sparkles className="h-4 w-4 text-primary" />
                  <span className="text-sm font-medium">Run AI Evaluation</span>
                </div>
                <p className="text-xs text-muted-foreground">
                  The AI will grade each question against the exam answer key and generate feedback per question.
                </p>
                <Button
                  size="sm"
                  onClick={() => { setRunError(null); runMutation.mutate(); }}
                  disabled={isBusy}
                  className="self-start"
                >
                  {runMutation.isPending
                    ? <><Loader2 className="h-3.5 w-3.5 mr-1.5 animate-spin" />Evaluating…</>
                    : <><Sparkles className="h-3.5 w-3.5 mr-1.5" />Run AI Evaluation</>}
                </Button>
              </div>
            )}

            {/* Re-run button (when already evaluated) */}
            {(job.status === "ready_for_review" || job.status === "completed") && (
              <div className="flex items-center justify-between px-1">
                <span className="text-xs text-muted-foreground">AI evaluation complete. Edit marks below or re-run.</span>
                <Button
                  size="sm" variant="outline" className="h-7 text-xs"
                  onClick={() => {
                    if (confirm("Re-run AI evaluation? This will overwrite current results.")) {
                      setRunError(null);
                      runMutation.mutate();
                    }
                  }}
                  disabled={isBusy}
                >
                  {runMutation.isPending ? <Loader2 className="h-3 w-3 animate-spin" /> : "Re-run AI"}
                </Button>
              </div>
            )}

            {/* Summary card */}
            {results.length > 0 && (
              <Card className={`border-2 ${passFail === "Pass" ? "border-green-200" : "border-red-200"}`}>
                <CardContent className="pt-4 pb-3 px-4">
                  <div className="flex items-center justify-between mb-3">
                    <span className="text-sm font-semibold">Summary</span>
                    <span className={`text-xs font-bold px-2 py-0.5 rounded-full ${
                      passFail === "Pass" ? "bg-green-100 text-green-700" : "bg-red-100 text-red-700"
                    }`}>{passFail}</span>
                  </div>
                  <div className="grid grid-cols-3 gap-2 text-center">
                    <div className="bg-muted/30 rounded-lg py-2 px-1">
                      <div className="text-lg font-bold">{totalAwarded.toFixed(1)}</div>
                      <div className="text-[10px] text-muted-foreground">Marks</div>
                    </div>
                    <div className="bg-muted/30 rounded-lg py-2 px-1">
                      <div className="text-lg font-bold">{pct}%</div>
                      <div className="text-[10px] text-muted-foreground">Percentage</div>
                    </div>
                    <div className="bg-muted/30 rounded-lg py-2 px-1">
                      <div className={`text-lg font-bold ${gradeColor(grade)}`}>{grade}</div>
                      <div className="text-[10px] text-muted-foreground">Grade</div>
                    </div>
                  </div>
                  <div className="text-xs text-muted-foreground text-center mt-2">
                    Out of {totalMax.toFixed(1)} marks · {results.length} question{results.length !== 1 ? "s" : ""}
                  </div>
                </CardContent>
              </Card>
            )}

            {/* Question results */}
            {results.length > 0 && (
              <>
                <div className="flex items-center justify-between px-1">
                  <span className="text-sm font-semibold">Question Results</span>
                  <span className="text-xs text-muted-foreground">{results.length} questions · editable</span>
                </div>
                <div className="space-y-2 pb-6">
                  {results.map((r, i) => (
                    <QuestionResultCard
                      key={`qr-${i}`}
                      index={i}
                      result={r}
                      isOpen={openIdx === i}
                      onToggle={toggleOpen}
                      onChange={onResultChange}
                      disabled={isBusy}
                    />
                  ))}
                </div>
              </>
            )}

            {/* Empty state */}
            {results.length === 0 && !runMutation.isPending && job.status !== "ai_evaluating" && (
              <div className="text-center py-12 text-muted-foreground text-sm border-2 border-dashed rounded-xl">
                <Sparkles className="h-8 w-8 mx-auto mb-2 opacity-20" />
                <p>No evaluation results yet.</p>
                <p className="text-xs mt-1">Click <strong>Run AI Evaluation</strong> above to start grading.</p>
              </div>
            )}

            {/* AI evaluating placeholder */}
            {runMutation.isPending && (
              <div className="flex flex-col items-center justify-center py-12 gap-3 text-muted-foreground">
                <Loader2 className="h-8 w-8 animate-spin text-primary" />
                <p className="text-sm font-medium">AI is evaluating answer sheet…</p>
                <p className="text-xs">Grading each question against the answer key.</p>
              </div>
            )}
          </div>
        </div>
      </div>
    </DashboardLayout>
  );
}

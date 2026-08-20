"use client";

/**
 * /upload — 4-step AI evaluation upload workflow
 *
 * 1. Question Paper (required)
 * 2. Answer Key / Rubric (optional)
 * 3. Student answer sheets
 * 4. Review & Run AI Evaluation
 */

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useDropzone } from "react-dropzone";
import { useQueryClient } from "@tanstack/react-query";
import {
  Upload, Loader2, ChevronRight, ArrowLeft, SkipForward,
  Clock, Sparkles, AlertTriangle, BookOpen,
} from "lucide-react";
import { examApi, evaluationPipelineApi } from "@/lib/api";
import { getApiErrorMessage } from "@/lib/errors";
import {
  distributeMarks,
  estimateProcessingSeconds,
  formatDuration,
  getPdfPageCount,
  parseQuestionsFromText,
  mapAnswerKeyToQuestions,
  type AnswerKeyMappingResult,
} from "@/lib/eval-upload-utils";
import { useToast } from "@/hooks/use-toast";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import { WorkflowStepper, type UploadWorkflowStep } from "@/components/upload/WorkflowStepper";
import { PasteOrUploadBox, StepSectionHeader } from "@/components/upload/UploadStepParts";
import { StudentFileList, type StudentFileRow } from "@/components/upload/StudentFileList";
import type { ExamCreate, ExamDifficulty, ExamQuestionItem } from "@/lib/types";

const CURRENT_YEAR = new Date().getFullYear();
const ACADEMIC_YEARS = [
  `${CURRENT_YEAR - 1}-${String(CURRENT_YEAR).slice(2)}`,
  `${CURRENT_YEAR}-${String(CURRENT_YEAR + 1).slice(2)}`,
];

const MAX_STUDENT_FILES = 20;
const MAX_FILE_BYTES = 25 * 1024 * 1024;

interface EditableQuestion {
  question_number: number;
  question_text: string;
  correct_answer: string;
  max_marks: number;
  difficulty: ExamDifficulty;
}

function toQuestionItems(rows: EditableQuestion[], totalMarks: number): ExamQuestionItem[] {
  const marks = distributeMarks(totalMarks, rows.length);
  return rows.map((q, i) => ({
    question_number: q.question_number,
    question_text: q.question_text.trim() || null,
    correct_answer: q.correct_answer.trim(),
    max_marks: q.max_marks > 0 ? q.max_marks : marks[i],
    difficulty: q.difficulty,
  }));
}

function rowsFromParsed(
  parsed: Array<{ number: number; text: string }>,
  totalMarks: number,
): EditableQuestion[] {
  const marks = distributeMarks(totalMarks, parsed.length || 1);
  return parsed.map((p, i) => ({
    question_number: p.number,
    question_text: p.text,
    correct_answer: "",
    max_marks: marks[i] ?? 1,
    difficulty: "medium",
  }));
}

export default function UploadPage() {
  const router = useRouter();
  const qc = useQueryClient();
  const { error: toastError, success: toastSuccess } = useToast();

  const [step, setStep] = useState<UploadWorkflowStep>(1);
  const [examId, setExamId] = useState<string | null>(null);
  const [examMeta, setExamMeta] = useState<ExamCreate>({
    exam_name: "",
    subject: "",
    class_name: "",
    total_marks: 100,
    academic_year: ACADEMIC_YEARS[1],
  });

  const [questionPaperText, setQuestionPaperText] = useState("");
  const [questions, setQuestions] = useState<EditableQuestion[]>([]);
  const [answerKeyText, setAnswerKeyText] = useState("");
  const [answerKeySkipped, setAnswerKeySkipped] = useState(false);
  const [hasAnswerKey, setHasAnswerKey] = useState(false);
  const [answerKeyValidation, setAnswerKeyValidation] = useState<AnswerKeyMappingResult | null>(null);

  const [studentFiles, setStudentFiles] = useState<StudentFileRow[]>([]);
  const [busy, setBusy] = useState(false);
  const [stepError, setStepError] = useState("");

  const ensureExam = useCallback(async (): Promise<string> => {
    if (examId) return examId;
    if (!examMeta.exam_name.trim()) throw new Error("Exam name is required.");
    if (!examMeta.subject.trim()) throw new Error("Subject is required.");
    if (!examMeta.class_name.trim()) throw new Error("Class is required.");
    const exam = await examApi.create(examMeta).then((r) => r.data);
    setExamId(exam.id);
    return exam.id;
  }, [examId, examMeta]);

  const saveQuestions = useCallback(
    async (id: string, rows: EditableQuestion[]) => {
      await examApi.update(id, {
        questions: toQuestionItems(rows, examMeta.total_marks),
        pipeline_stage: "questions_extracted",
        status: "active",
      });
    },
    [examMeta.total_marks],
  );

  const processQuestionPaperPdf = async (file: File) => {
    setStepError("");
    setBusy(true);
    try {
      const id = await ensureExam();
      await examApi.uploadQuestionPaper(id, file);
      const ocr = await examApi.triggerOcrQuestions(id);
      setQuestions(
        ocr.data.exam.questions.map((q) => ({
          question_number: q.question_number,
          question_text: q.question_text ?? "",
          correct_answer: q.correct_answer ?? "",
          max_marks: q.max_marks,
          difficulty: (q.difficulty as ExamDifficulty) ?? "medium",
        })),
      );
      setQuestionPaperText("");
      toastSuccess(`Extracted ${ocr.data.questions_created} question(s) from ${ocr.data.pages_detected} page(s).`);
    } catch (err) {
      setStepError(getApiErrorMessage(err, "Question paper OCR failed."));
    } finally {
      setBusy(false);
    }
  };

  const handleParsePastedQuestions = () => {
    setStepError("");
    const parsed = parseQuestionsFromText(questionPaperText);
    if (!parsed.length) {
      setStepError("Paste question paper text or upload a PDF.");
      return;
    }
    setQuestions(rowsFromParsed(parsed, examMeta.total_marks));
  };

  const handleStep1Continue = async () => {
    setStepError("");
    if (!questions.length) {
      setStepError("Add at least one question before continuing.");
      return;
    }
    const empty = questions.filter((q) => !q.question_text.trim());
    if (empty.length) {
      setStepError(`Enter question text for Q${empty.map((q) => q.question_number).join(", Q")}.`);
      return;
    }
    setBusy(true);
    try {
      const id = await ensureExam();
      await saveQuestions(id, questions);
      setStep(2);
    } catch (err) {
      setStepError(getApiErrorMessage(err, "Could not save questions."));
    } finally {
      setBusy(false);
    }
  };

  const processAnswerKeyPdf = async (file: File) => {
    setStepError("");
    setBusy(true);
    try {
      const id = await ensureExam();
      await examApi.uploadAnswerKey(id, file);
      const ocr = await examApi.triggerOcr(id);
      setQuestions(
        ocr.data.exam.questions.map((q) => ({
          question_number: q.question_number,
          question_text: q.question_text ?? "",
          correct_answer: q.correct_answer ?? "",
          max_marks: q.max_marks,
          difficulty: (q.difficulty as ExamDifficulty) ?? "medium",
        })),
      );
      setHasAnswerKey(true);
      setAnswerKeySkipped(false);
      toastSuccess("Answer key extracted from PDF.");
    } catch (err) {
      setStepError(getApiErrorMessage(err, "Answer key OCR failed."));
    } finally {
      setBusy(false);
    }
  };

  const applyPastedAnswerKey = () => {
    setStepError("");
    const questionNumbers = questions.map((q) => q.question_number);
    const result = mapAnswerKeyToQuestions(answerKeyText, questionNumbers);

    if (result.detectedCount === 0) {
      setAnswerKeyValidation(null);
      setStepError(
        "Could not parse answers. Use Answer 1, Ans 1, Q1, Question 1, or 1. format.",
      );
      return;
    }

    setQuestions((prev) =>
      prev.map((q) => ({
        ...q,
        correct_answer: result.answers.get(q.question_number) ?? q.correct_answer,
      })),
    );
    setAnswerKeyValidation(result);
    setHasAnswerKey(true);
    setAnswerKeySkipped(false);

    if (result.warning) {
      setStepError(result.warning);
    }
  };

  const handleSkipAnswerKey = async () => {
    setStepError("");
    setBusy(true);
    try {
      const id = await ensureExam();
      await saveQuestions(id, questions);
      const res = await examApi.generateModelAnswers(id);
      setQuestions(
        res.data.exam.questions.map((q) => ({
          question_number: q.question_number,
          question_text: q.question_text ?? "",
          correct_answer: q.correct_answer ?? "",
          max_marks: q.max_marks,
          difficulty: (q.difficulty as ExamDifficulty) ?? "medium",
        })),
      );
      setHasAnswerKey(true);
      setAnswerKeySkipped(true);
      toastSuccess("AI model answers generated — review before continuing.");
    } catch (err) {
      setStepError(getApiErrorMessage(err, "Could not generate model answers."));
    } finally {
      setBusy(false);
    }
  };

  const handleStep2Continue = async () => {
    setStepError("");
    const missing = questions.filter((q) => !q.correct_answer.trim());
    if (missing.length) {
      setStepError(
        `Expected answers missing for Q${missing.map((q) => q.question_number).join(", Q")}. ` +
          "Paste/upload an answer key, skip to generate AI answers, or enter manually.",
      );
      return;
    }
    setBusy(true);
    try {
      const id = await ensureExam();
      await examApi.update(id, {
        questions: toQuestionItems(questions, examMeta.total_marks),
        pipeline_stage: "answers_extracted",
        status: "active",
      });
      setHasAnswerKey(true);
      setStep(3);
    } catch (err) {
      setStepError(getApiErrorMessage(err, "Could not save answer key."));
    } finally {
      setBusy(false);
    }
  };

  const addStudentFiles = useCallback((incoming: File[]) => {
    setStepError("");
    const invalid = incoming.filter(
      (f) => !f.type.includes("pdf") && !f.name.toLowerCase().endsWith(".pdf"),
    );
    if (invalid.length) {
      setStepError(`Only PDF files: ${invalid.map((f) => f.name).join(", ")}`);
      return;
    }
    const tooBig = incoming.filter((f) => f.size > MAX_FILE_BYTES);
    if (tooBig.length) {
      setStepError(`Max 25 MB per file: ${tooBig.map((f) => f.name).join(", ")}`);
      return;
    }
    setStudentFiles((prev) => {
      const names = new Set(prev.map((f) => f.file.name));
      const room = MAX_STUDENT_FILES - prev.length;
      if (room <= 0) {
        setStepError(`Maximum ${MAX_STUDENT_FILES} files allowed.`);
        return prev;
      }
      const toAdd = incoming.filter((f) => !names.has(f.name)).slice(0, room);
      return [
        ...prev,
        ...toAdd.map((file) => ({
          id: `${file.name}-${Date.now()}-${Math.random()}`,
          file,
          pages: null,
          status: "pending" as const,
          progress: 0,
        })),
      ];
    });
  }, []);

  useEffect(() => {
    studentFiles.forEach((item) => {
      if (item.pages !== null || item.status !== "pending") return;
      void getPdfPageCount(item.file).then((pages) => {
        setStudentFiles((prev) =>
          prev.map((f) => (f.id === item.id ? { ...f, pages, status: "ready" } : f)),
        );
      });
    });
  }, [studentFiles]);

  const onStudentDrop = useCallback(
    (accepted: File[]) => addStudentFiles(accepted),
    [addStudentFiles],
  );

  const { getRootProps, getInputProps, isDragActive } = useDropzone({
    onDrop: onStudentDrop,
    accept: { "application/pdf": [".pdf"] },
    maxSize: MAX_FILE_BYTES,
    disabled: busy || studentFiles.length >= MAX_STUDENT_FILES,
  });

  const totalStudentPages = studentFiles.reduce((s, f) => s + (f.pages ?? 0), 0);
  const estSeconds = estimateProcessingSeconds(
    studentFiles.length,
    questions.length,
    totalStudentPages,
  );

  const answerKeyStatus = answerKeySkipped
    ? "AI-generated (review recommended)"
    : hasAnswerKey
      ? "Provided"
      : "Not set";

  const handleRunEvaluation = async () => {
    if (!examId || !studentFiles.length) return;
    setStepError("");
    setBusy(true);

    setStudentFiles((prev) =>
      prev.map((f) =>
        f.status === "ready" || f.status === "pending"
          ? { ...f, status: "uploading", progress: 15 }
          : f,
      ),
    );

    try {
      await examApi.update(examId, {
        questions: toQuestionItems(questions, examMeta.total_marks),
        status: "ready",
        pipeline_stage: "ready",
      });

      setStudentFiles((prev) => prev.map((f) => ({ ...f, progress: 40 })));

      const jobs = await evaluationPipelineApi
        .create(examId, studentFiles.map((f) => f.file))
        .then((r) => r.data);

      setStudentFiles((prev) => prev.map((f) => ({ ...f, progress: 70, status: "evaluating" })));

      for (const job of jobs) {
        await evaluationPipelineApi.run(job.id);
      }

      setStudentFiles((prev) => prev.map((f) => ({ ...f, progress: 100, status: "done" })));

      qc.invalidateQueries({ queryKey: ["teacher-dashboard"] });
      qc.invalidateQueries({ queryKey: ["teacher-results"] });
      qc.invalidateQueries({ queryKey: ["evaluations"] });
      toastSuccess(
        jobs.length === 1
          ? "AI evaluation complete."
          : `${jobs.length} evaluations complete.`,
      );

      if (jobs.length === 1) {
        router.push(`/evaluations/${jobs[0].id}`);
      } else {
        router.push("/evaluations");
      }
    } catch (err) {
      const msg = getApiErrorMessage(err, "Evaluation failed.");
      setStepError(msg);
      toastError(msg);
      setStudentFiles((prev) =>
        prev.map((f) =>
          f.status === "uploading" || f.status === "evaluating"
            ? { ...f, status: "error", error: msg, progress: 0 }
            : f,
        ),
      );
    } finally {
      setBusy(false);
    }
  };

  return (
    <DashboardLayout title="Upload">
      <div className="max-w-3xl mx-auto space-y-6">
        <div>
          <h1 className="text-xl font-bold tracking-tight">What are you grading?</h1>
          <p className="text-sm text-muted-foreground mt-1">
            Set up your question paper, answer key, and student sheets — then run AI evaluation.
          </p>
        </div>

        <WorkflowStepper current={step} />

        {stepError && (
          <div className="rounded-lg bg-destructive/10 border border-destructive/20 px-4 py-3 text-sm text-destructive flex items-start gap-2">
            <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" />
            {stepError}
          </div>
        )}

        {/* ── STEP 1 ─────────────────────────────────────────────────────── */}
        {step === 1 && (
          <Card>
            <CardContent className="pt-6 space-y-4">
              <StepSectionHeader
                step={1}
                title="Question Paper"
                required
                description="Paste your assignment instructions or upload a PDF. Every page is OCR-scanned."
              />

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div className="space-y-1">
                  <label className="text-xs font-medium">Exam name *</label>
                  <Input
                    value={examMeta.exam_name}
                    onChange={(e) => setExamMeta((m) => ({ ...m, exam_name: e.target.value }))}
                    placeholder="Mid Term Examination"
                    disabled={busy}
                  />
                </div>
                <div className="space-y-1">
                  <label className="text-xs font-medium">Total marks *</label>
                  <Input
                    type="number"
                    min={1}
                    value={examMeta.total_marks}
                    onChange={(e) =>
                      setExamMeta((m) => ({ ...m, total_marks: parseFloat(e.target.value) || 0 }))
                    }
                    disabled={busy}
                  />
                </div>
                <div className="space-y-1">
                  <label className="text-xs font-medium">Subject *</label>
                  <Input
                    value={examMeta.subject}
                    onChange={(e) => setExamMeta((m) => ({ ...m, subject: e.target.value }))}
                    placeholder="Mathematics"
                    disabled={busy}
                  />
                </div>
                <div className="space-y-1">
                  <label className="text-xs font-medium">Class *</label>
                  <Input
                    value={examMeta.class_name}
                    onChange={(e) => setExamMeta((m) => ({ ...m, class_name: e.target.value }))}
                    placeholder="Class 10"
                    disabled={busy}
                  />
                </div>
              </div>

              <PasteOrUploadBox
                value={questionPaperText}
                onChange={setQuestionPaperText}
                placeholder="Paste your assignment instructions or questions…"
                onFileSelect={(f) => void processQuestionPaperPdf(f)}
                loading={busy}
                disabled={busy}
              />

              {questionPaperText.trim() && !questions.length && (
                <Button type="button" variant="outline" size="sm" onClick={handleParsePastedQuestions} disabled={busy}>
                  Parse pasted text
                </Button>
              )}

              {questions.length > 0 && (
                <div className="space-y-2">
                  <p className="text-sm font-medium flex items-center gap-2">
                    <BookOpen className="h-4 w-4 text-primary" />
                    {questions.length} question{questions.length !== 1 ? "s" : ""} — edit before continuing
                  </p>
                  <div className="space-y-2 max-h-72 overflow-y-auto pr-1">
                    {questions.map((q, idx) => (
                      <div key={q.question_number} className="rounded-lg border p-3 bg-muted/10 space-y-2">
                        <div className="flex items-center gap-2">
                          <Badge variant="outline" className="text-[10px]">Q{q.question_number}</Badge>
                          <Input
                            type="number"
                            min={0}
                            className="h-7 w-20 text-xs ml-auto"
                            value={q.max_marks}
                            onChange={(e) => {
                              const v = parseFloat(e.target.value) || 0;
                              setQuestions((prev) =>
                                prev.map((row, i) => (i === idx ? { ...row, max_marks: v } : row)),
                              );
                            }}
                            disabled={busy}
                          />
                          <span className="text-xs text-muted-foreground">marks</span>
                        </div>
                        <Textarea
                          value={q.question_text}
                          onChange={(e) => {
                            const v = e.target.value;
                            setQuestions((prev) =>
                              prev.map((row, i) => (i === idx ? { ...row, question_text: v } : row)),
                            );
                          }}
                          rows={2}
                          className="text-sm resize-y"
                          disabled={busy}
                        />
                      </div>
                    ))}
                  </div>
                </div>
              )}

              <div className="flex justify-end pt-2">
                <Button onClick={() => void handleStep1Continue()} disabled={busy || !questions.length}>
                  {busy && <Loader2 className="h-4 w-4 mr-1.5 animate-spin" />}
                  Continue <ChevronRight className="h-4 w-4 ml-1" />
                </Button>
              </div>
            </CardContent>
          </Card>
        )}

        {/* ── STEP 2 ─────────────────────────────────────────────────────── */}
        {step === 2 && (
          <Card>
            <CardContent className="pt-6 space-y-4">
              <StepSectionHeader
                step={2}
                title="Rubric / Answer Key"
                description="Paste your rubric criteria or upload a PDF. You can skip to generate AI model answers."
              />

              <PasteOrUploadBox
                value={answerKeyText}
                onChange={(v) => {
                  setAnswerKeyText(v);
                  setAnswerKeyValidation(null);
                  if (stepError.includes("detected")) setStepError("");
                }}
                placeholder="Paste your rubric criteria or leave blank for AI to generate"
                onFileSelect={(f) => void processAnswerKeyPdf(f)}
                loading={busy}
                disabled={busy}
              />

              <div className="flex flex-wrap gap-2">
                {answerKeyText.trim() && (
                  <Button type="button" variant="outline" size="sm" onClick={applyPastedAnswerKey} disabled={busy}>
                    Apply pasted answers
                  </Button>
                )}
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => void handleSkipAnswerKey()}
                  disabled={busy}
                >
                  <SkipForward className="h-3.5 w-3.5 mr-1.5" />
                  Skip — generate AI model answers
                </Button>
              </div>

              {answerKeyValidation && (
                <div className="rounded-lg border bg-muted/20 px-3 py-2 text-xs space-y-1">
                  <div className="flex flex-wrap gap-x-4 gap-y-0.5">
                    <span>Questions: <strong>{answerKeyValidation.questionCount}</strong></span>
                    <span>Answers detected: <strong>{answerKeyValidation.detectedCount}</strong></span>
                    <span>Mapped: <strong>{answerKeyValidation.mappedCount}</strong></span>
                    <span>Missing: <strong>{answerKeyValidation.missingCount}</strong></span>
                  </div>
                  {answerKeyValidation.warning && (
                    <p className="text-amber-700 dark:text-amber-400">{answerKeyValidation.warning}</p>
                  )}
                </div>
              )}

              {questions.length > 0 && (
                <div className="space-y-2 max-h-64 overflow-y-auto">
                  <p className="text-sm font-medium">Review expected answers</p>
                  {questions.map((q, idx) => (
                    <div key={q.question_number} className="rounded-lg border p-3 bg-muted/10 space-y-1.5">
                      <div className="flex items-center gap-2">
                        <Badge variant="outline" className="text-[10px]">Q{q.question_number}</Badge>
                        <span className="text-xs text-muted-foreground truncate flex-1">
                          {q.question_text.slice(0, 100)}
                        </span>
                      </div>
                      <Textarea
                        value={q.correct_answer}
                        onChange={(e) => {
                          const v = e.target.value;
                          setQuestions((prev) =>
                            prev.map((row, i) => (i === idx ? { ...row, correct_answer: v } : row)),
                          );
                        }}
                        placeholder="Expected answer…"
                        rows={2}
                        className="text-sm resize-y"
                        disabled={busy}
                      />
                    </div>
                  ))}
                </div>
              )}

              <div className="flex justify-between pt-2">
                <Button variant="ghost" size="sm" onClick={() => setStep(1)} disabled={busy}>
                  <ArrowLeft className="h-4 w-4 mr-1" />Back
                </Button>
                <Button onClick={() => void handleStep2Continue()} disabled={busy}>
                  Continue <ChevronRight className="h-4 w-4 ml-1" />
                </Button>
              </div>
            </CardContent>
          </Card>
        )}

        {/* ── STEP 3 ─────────────────────────────────────────────────────── */}
        {step === 3 && (
          <Card>
            <CardContent className="pt-6 space-y-4">
              <StepSectionHeader
                step={3}
                title="Upload student work"
                required
                description={`PDF only · Up to ${MAX_STUDENT_FILES} files, 25 MB each`}
              />

              <div
                {...getRootProps()}
                className={cn(
                  "flex flex-col items-center justify-center gap-2 border-2 border-dashed rounded-xl py-12 px-6 text-center cursor-pointer transition-colors",
                  isDragActive
                    ? "border-primary bg-primary/5"
                    : "border-muted-foreground/30 hover:border-primary/40 hover:bg-muted/10",
                )}
              >
                <input {...getInputProps()} />
                <div className="h-12 w-12 rounded-full bg-muted flex items-center justify-center">
                  <Upload className="h-5 w-5 text-muted-foreground" />
                </div>
                <p className="text-sm font-semibold">Drop student files here or click to browse</p>
                <p className="text-xs text-muted-foreground">
                  PDF · Up to {MAX_STUDENT_FILES} files, 25 MB each
                </p>
              </div>

              <StudentFileList
                files={studentFiles}
                onRemove={(id) => setStudentFiles((prev) => prev.filter((f) => f.id !== id))}
                disabled={busy}
              />

              <div className="flex justify-between pt-2">
                <Button variant="ghost" size="sm" onClick={() => setStep(2)} disabled={busy}>
                  <ArrowLeft className="h-4 w-4 mr-1" />Back
                </Button>
                <Button
                  onClick={() => { setStepError(""); setStep(4); }}
                  disabled={!studentFiles.length || busy}
                >
                  Continue <ChevronRight className="h-4 w-4 ml-1" />
                </Button>
              </div>
            </CardContent>
          </Card>
        )}

        {/* ── STEP 4 ─────────────────────────────────────────────────────── */}
        {step === 4 && (
          <Card>
            <CardContent className="pt-6 space-y-4">
              <StepSectionHeader
                step={4}
                title="Review & Start"
                description="Confirm your setup, then run AI evaluation on all uploaded sheets."
              />

              <div className="grid grid-cols-2 gap-3">
                <div className="rounded-xl border p-4 bg-muted/20">
                  <p className="text-xs text-muted-foreground">Question count</p>
                  <p className="text-2xl font-bold mt-1">{questions.length}</p>
                </div>
                <div className="rounded-xl border p-4 bg-muted/20">
                  <p className="text-xs text-muted-foreground">Answer key status</p>
                  <p className="text-sm font-semibold mt-1">{answerKeyStatus}</p>
                </div>
                <div className="rounded-xl border p-4 bg-muted/20">
                  <p className="text-xs text-muted-foreground">Student files</p>
                  <p className="text-2xl font-bold mt-1">{studentFiles.length}</p>
                </div>
                <div className="rounded-xl border p-4 bg-muted/20">
                  <p className="text-xs text-muted-foreground flex items-center gap-1">
                    <Clock className="h-3 w-3" /> Est. processing time
                  </p>
                  <p className="text-sm font-semibold mt-1">{formatDuration(estSeconds)}</p>
                </div>
              </div>

              <div className="rounded-xl border p-3 bg-muted/10 text-sm space-y-1">
                <p><span className="text-muted-foreground">Exam:</span> {examMeta.exam_name}</p>
                <p><span className="text-muted-foreground">Subject:</span> {examMeta.subject} · {examMeta.class_name}</p>
                <p><span className="text-muted-foreground">Total marks:</span> {examMeta.total_marks}</p>
              </div>

              <StudentFileList files={studentFiles} onRemove={() => {}} disabled />

              <div className="flex justify-between pt-2">
                <Button variant="ghost" size="sm" onClick={() => setStep(3)} disabled={busy}>
                  <ArrowLeft className="h-4 w-4 mr-1" />Back
                </Button>
                <Button
                  variant="gradient"
                  size="lg"
                  onClick={() => void handleRunEvaluation()}
                  disabled={busy || !studentFiles.length}
                  loading={busy}
                >
                  <Sparkles className="h-4 w-4 mr-2" />
                  {busy ? "Running AI Evaluation…" : "Run AI Evaluation"}
                </Button>
              </div>
            </CardContent>
          </Card>
        )}
      </div>
    </DashboardLayout>
  );
}

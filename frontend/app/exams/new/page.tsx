"use client";

import { useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { BookOpen, Upload, X, FileText, Loader2 } from "lucide-react";
import { examApi } from "@/lib/api";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { ExamCreate } from "@/lib/types";

// ─── Current year helpers ─────────────────────────────────────────────────────

const CURRENT_YEAR = new Date().getFullYear();
const ACADEMIC_YEARS = [
  `${CURRENT_YEAR - 1}-${String(CURRENT_YEAR).slice(2)}`,
  `${CURRENT_YEAR}-${String(CURRENT_YEAR + 1).slice(2)}`,
  `${CURRENT_YEAR + 1}-${String(CURRENT_YEAR + 2).slice(2)}`,
];

// ─── Field wrapper ────────────────────────────────────────────────────────────
// Defined at module scope so it is never remounted between re-renders.

interface FieldProps {
  label: string;
  required?: boolean;
  hint?: string;
  children: React.ReactNode;
}

function Field({ label, required, hint, children }: FieldProps) {
  return (
    <div className="space-y-1.5">
      <label className="text-sm font-medium leading-none">
        {label}
        {required && <span className="text-destructive ml-0.5">*</span>}
      </label>
      {children}
      {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
    </div>
  );
}

// ─── Page ─────────────────────────────────────────────────────────────────────

export default function NewExamPage() {
  const router   = useRouter();
  const qc       = useQueryClient();
  const fileRef  = useRef<HTMLInputElement>(null);

  const [form, setForm] = useState<ExamCreate>({
    exam_name:     "",
    subject:       "",
    class_name:    "",
    total_marks:   100,
    academic_year: ACADEMIC_YEARS[1],
    instructions:  "",
  });
  const [answerKeyFile, setAnswerKeyFile] = useState<File | null>(null);
  const [formError, setFormError]         = useState<string | null>(null);

  const setField = <K extends keyof ExamCreate>(key: K, value: ExamCreate[K]) =>
    setForm((prev) => ({ ...prev, [key]: value }));

  // Step 1: create the exam
  const createMutation = useMutation({
    mutationFn: (data: ExamCreate) => examApi.create(data).then((r) => r.data),
    onError: (err: Error) => setFormError(err.message ?? "Failed to create exam."),
  });

  // Step 2: upload answer key (only if file chosen)
  const uploadKeyMutation = useMutation({
    mutationFn: ({ id, file }: { id: string; file: File }) =>
      examApi.uploadAnswerKey(id, file).then((r) => r.data),
    onError: (err: Error) => setFormError(err.message ?? "Failed to upload answer key."),
  });

  function handleFileChange(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0] ?? null;
    if (file && file.type !== "application/pdf") {
      setFormError("Only PDF files are accepted for answer keys.");
      return;
    }
    setFormError(null);
    setAnswerKeyFile(file);
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setFormError(null);

    if (!form.exam_name.trim()) { setFormError("Exam name is required."); return; }
    if (!form.subject.trim())   { setFormError("Subject is required."); return; }
    if (!form.class_name.trim()) { setFormError("Class is required."); return; }

    try {
      const exam = await createMutation.mutateAsync(form);

      if (answerKeyFile) {
        await uploadKeyMutation.mutateAsync({ id: exam.id, file: answerKeyFile });
      }

      qc.invalidateQueries({ queryKey: ["exams"] });
      router.push(`/exams/${exam.id}`);
    } catch {
      // errors are handled inside mutation callbacks
    }
  }

  const isBusy = createMutation.isPending || uploadKeyMutation.isPending;

  return (
    <DashboardLayout title="Create New Exam">
      <div className="max-w-2xl mx-auto space-y-6">
        {/* Header */}
        <div className="flex items-center gap-3">
          <div className="h-10 w-10 rounded-xl bg-primary/10 flex items-center justify-center">
            <BookOpen className="h-5 w-5 text-primary" />
          </div>
          <div>
            <h2 className="text-xl font-bold">Create New Exam</h2>
            <p className="text-sm text-muted-foreground">
              Fill in the details and optionally upload an answer key PDF.
            </p>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="space-y-5">
          {/* Basic Info */}
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-base">Exam Details</CardTitle>
            </CardHeader>
            <CardContent className="space-y-4">
              <Field label="Exam Name" required>
                <Input
                  value={form.exam_name}
                  onChange={(e) => setField("exam_name", e.target.value)}
                  placeholder="e.g. Mid Term Examination"
                  disabled={isBusy}
                  autoFocus
                />
              </Field>

              <div className="grid grid-cols-2 gap-4">
                <Field label="Subject" required>
                  <Input
                    value={form.subject}
                    onChange={(e) => setField("subject", e.target.value)}
                    placeholder="e.g. Mathematics"
                    disabled={isBusy}
                  />
                </Field>
                <Field label="Class" required>
                  <Input
                    value={form.class_name}
                    onChange={(e) => setField("class_name", e.target.value)}
                    placeholder="e.g. Class 10"
                    disabled={isBusy}
                  />
                </Field>
              </div>

              <div className="grid grid-cols-2 gap-4">
                <Field label="Total Marks" required>
                  <Input
                    type="number"
                    min={0}
                    max={10000}
                    value={form.total_marks}
                    onChange={(e) =>
                      setField("total_marks", parseFloat(e.target.value) || 0)
                    }
                    disabled={isBusy}
                  />
                </Field>
                <Field label="Academic Year">
                  <select
                    className="flex h-9 w-full rounded-md border border-input bg-background px-3 py-2 text-sm ring-offset-background focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
                    value={form.academic_year}
                    onChange={(e) => setField("academic_year", e.target.value)}
                    disabled={isBusy}
                  >
                    {ACADEMIC_YEARS.map((y) => (
                      <option key={y} value={y}>{y}</option>
                    ))}
                    <option value="">Other</option>
                  </select>
                </Field>
              </div>

              <Field label="Instructions" hint="Optional — shown to teachers when grading.">
                <Textarea
                  value={form.instructions ?? ""}
                  onChange={(e) => setField("instructions", e.target.value)}
                  placeholder="Any special grading instructions…"
                  rows={3}
                  disabled={isBusy}
                  className="resize-none"
                />
              </Field>
            </CardContent>
          </Card>

          {/* Answer Key Upload */}
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-base">Answer Key PDF</CardTitle>
            </CardHeader>
            <CardContent>
              {!answerKeyFile ? (
                <button
                  type="button"
                  onClick={() => fileRef.current?.click()}
                  disabled={isBusy}
                  className="w-full border-2 border-dashed border-muted-foreground/25 rounded-xl py-10 flex flex-col items-center gap-3 hover:border-primary/40 hover:bg-muted/30 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  <div className="h-12 w-12 rounded-xl bg-muted flex items-center justify-center">
                    <Upload className="h-5 w-5 text-muted-foreground" />
                  </div>
                  <div className="text-center">
                    <p className="font-medium text-sm">Click to upload answer key</p>
                    <p className="text-xs text-muted-foreground mt-1">
                      PDF only · max 50 MB · optional (can be added later)
                    </p>
                  </div>
                </button>
              ) : (
                <div className="flex items-center gap-3 p-4 rounded-xl border bg-muted/30">
                  <div className="h-10 w-10 rounded-lg bg-primary/10 flex items-center justify-center flex-shrink-0">
                    <FileText className="h-5 w-5 text-primary" />
                  </div>
                  <div className="flex-1 min-w-0">
                    <p className="text-sm font-medium truncate">{answerKeyFile.name}</p>
                    <p className="text-xs text-muted-foreground">
                      {(answerKeyFile.size / 1_024 / 1_024).toFixed(2)} MB
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      setAnswerKeyFile(null);
                      if (fileRef.current) fileRef.current.value = "";
                    }}
                    className="text-muted-foreground hover:text-destructive transition-colors"
                    disabled={isBusy}
                  >
                    <X className="h-4 w-4" />
                  </button>
                </div>
              )}
              <input
                ref={fileRef}
                type="file"
                accept="application/pdf"
                className="hidden"
                onChange={handleFileChange}
              />
            </CardContent>
          </Card>

          {/* Error */}
          {formError && (
            <p className="text-sm text-destructive bg-destructive/10 rounded-lg px-4 py-3">
              {formError}
            </p>
          )}

          {/* Actions */}
          <div className="flex gap-3 justify-end">
            <Button
              type="button"
              variant="outline"
              onClick={() => router.back()}
              disabled={isBusy}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={isBusy}>
              {isBusy ? (
                <>
                  <Loader2 className="h-4 w-4 mr-2 animate-spin" />
                  {createMutation.isPending ? "Creating…" : "Uploading…"}
                </>
              ) : (
                <>
                  <BookOpen className="h-4 w-4 mr-2" />
                  Create Exam
                </>
              )}
            </Button>
          </div>
        </form>
      </div>
    </DashboardLayout>
  );
}

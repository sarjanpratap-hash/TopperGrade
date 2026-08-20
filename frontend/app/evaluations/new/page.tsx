"use client";



/**

 * /evaluations/new — Create Evaluation Jobs

 *

 * Step 1: Select an exam (required — provides the answer key)

 * Step 2: Upload one or more student PDF answer sheets

 * Step 3: Redirect to the queue after successful upload

 */



import { useCallback, useRef, useState } from "react";

import { useRouter } from "next/navigation";

import { useQuery, useMutation } from "@tanstack/react-query";

import {

  ArrowLeft, Upload, FileText, X, Loader2, ChevronRight,

  CheckCircle2, BookOpen, Sparkles, Search, User,

} from "lucide-react";

import Link from "next/link";

import { evaluationPipelineApi, examApi, manualEvaluationApi } from "@/lib/api";

import { DashboardLayout } from "@/components/layout/DashboardLayout";

import { Button } from "@/components/ui/button";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

import { Badge } from "@/components/ui/badge";

import type { ExamListItem, ManualEvaluationListItem } from "@/lib/types";



// ─── Helpers ──────────────────────────────────────────────────────────────────



function formatDate(iso?: string | null): string {

  if (!iso) return "—";

  try {

    return new Date(iso).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });

  } catch {

    return "—";

  }

}



function aiStatusLabel(status?: string | null): string {

  if (!status) return "Not started";

  const map: Record<string, string> = {

    uploaded: "Uploaded",

    ocr_processing: "OCR…",

    ocr_complete: "OCR done",

    ai_evaluating: "AI grading…",

    ready_for_review: "Ready for review",

    completed: "Completed",

    failed: "Failed",

  };

  return map[status] ?? status;

}



function formatBytes(b: number): string {

  if (b < 1024) return `${b} B`;

  if (b < 1024 * 1024) return `${(b / 1024).toFixed(0)} KB`;

  return `${(b / (1024 * 1024)).toFixed(1)} MB`;

}



// ─── Page ─────────────────────────────────────────────────────────────────────



export default function NewEvaluationPage() {

  const router = useRouter();



  const [step,        setStep]        = useState<1 | 2>(1);

  const [selectedExam, setSelectedExam] = useState<ExamListItem | null>(null);

  const [files,       setFiles]       = useState<File[]>([]);

  const [uploadError, setUploadError] = useState<string | null>(null);

  const [examSearch,  setExamSearch]  = useState("");

  const [manualSearch, setManualSearch] = useState("");

  const [manualSubject, setManualSubject] = useState("");

  const [manualStatus, setManualStatus] = useState("");

  const [manualError, setManualError] = useState<string | null>(null);

  const [selectingManualId, setSelectingManualId] = useState<string | null>(null);



  const fileRef = useRef<HTMLInputElement>(null);



  // Load exams

  const { data: examData, isLoading: examsLoading } = useQuery({

    queryKey: ["exams", "all"],

    queryFn:  () => examApi.list({ page: 1, page_size: 100 }).then((r) => r.data),

    staleTime: 60_000,

  });

  const exams = examData?.exams ?? [];



  const filteredExams = exams.filter((e) => {

    const q = examSearch.toLowerCase();

    return (

      e.exam_name.toLowerCase().includes(q) ||

      e.subject.toLowerCase().includes(q) ||

      e.class_name.toLowerCase().includes(q)

    );

  });



  const { data: manualData, isLoading: manualLoading } = useQuery({

    queryKey: ["manual-evaluation-list", manualSearch, manualSubject, manualStatus],

    queryFn: () =>

      manualEvaluationApi

        .list({

          search: manualSearch || undefined,

          subject: manualSubject || undefined,

          status: manualStatus || undefined,

          page: 1,

          page_size: 50,

        })

        .then((r) => r.data),

    staleTime: 30_000,

  });

  const manualItems = manualData?.items ?? [];



  const fromManualMutation = useMutation({

    mutationFn: (item: ManualEvaluationListItem) =>

      evaluationPipelineApi.fromManual(item.id).then((r) => r.data),

    onSuccess: (job) => router.push(`/evaluations/${job.id}`),

    onError: (err: Error) => {

      setManualError(err.message ?? "Could not load manual evaluation.");

      setSelectingManualId(null);

    },

  });



  const handleSelectManual = (item: ManualEvaluationListItem) => {

    setManualError(null);

    if (item.evaluation_job_id) {

      router.push(`/evaluations/${item.evaluation_job_id}`);

      return;

    }

    setSelectingManualId(item.id);

    fromManualMutation.mutate(item);

  };



  // Upload mutation

  const uploadMutation = useMutation({

    mutationFn: () => evaluationPipelineApi.create(selectedExam!.id, files).then((r) => r.data),

    onSuccess: (jobs) => {

      // Navigate to the first created job (or the queue if batch)

      if (jobs.length === 1) {

        router.push(`/evaluations/${jobs[0].id}`);

      } else {

        router.push("/evaluations");

      }

    },

    onError: (err: Error) => {

      setUploadError(err.message ?? "Upload failed. Please try again.");

    },

  });



  const handleFileChange = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {

    const selected = Array.from(e.target.files ?? []);

    setUploadError(null);

    const invalid = selected.filter((f) => !f.type.includes("pdf") && !f.name.toLowerCase().endsWith(".pdf"));

    if (invalid.length > 0) {

      setUploadError(`Only PDF files are accepted. Rejected: ${invalid.map((f) => f.name).join(", ")}`);

      return;

    }

    const tooBig = selected.filter((f) => f.size > 50 * 1024 * 1024);

    if (tooBig.length > 0) {

      setUploadError(`Files exceeding 50 MB are not allowed: ${tooBig.map((f) => f.name).join(", ")}`);

      return;

    }

    setFiles((prev) => {

      const names = new Set(prev.map((f) => f.name));

      const newFiles = selected.filter((f) => !names.has(f.name));

      return [...prev, ...newFiles];

    });

  }, []);



  const removeFile = (idx: number) => {

    setFiles((prev) => prev.filter((_, i) => i !== idx));

  };



  const isBusy = uploadMutation.isPending;



  return (

    <DashboardLayout title="New Evaluation">

      <div className="max-w-3xl mx-auto space-y-6">



        {/* ── Back + title ─────────────────────────────────────────────── */}

        <div className="flex items-center gap-3">

          <Button asChild variant="ghost" size="icon" className="h-8 w-8">

            <Link href="/evaluations"><ArrowLeft className="h-4 w-4" /></Link>

          </Button>

          <div>

            <h1 className="text-lg font-bold flex items-center gap-2">

              <Sparkles className="h-5 w-5 text-primary" />

              New AI Evaluation

            </h1>

            <p className="text-xs text-muted-foreground">Select an exam, then upload student answer sheets.</p>

          </div>

        </div>



        {/* ── Select Previous Manual Evaluation ─────────────────────────── */}

        <Card>

          <CardHeader className="pb-3">

            <CardTitle className="text-base">Select Previous Manual Evaluation</CardTitle>

            <p className="text-xs text-muted-foreground">

              Reuse a manually evaluated answer sheet — student info, questions, and PDF load automatically.

            </p>

          </CardHeader>

          <CardContent className="space-y-3">

            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">

              <div className="relative sm:col-span-1">

                <Search className="absolute left-2.5 top-2 h-3.5 w-3.5 text-muted-foreground" />

                <input

                  type="text"

                  placeholder="Search name, roll, exam…"

                  value={manualSearch}

                  onChange={(e) => setManualSearch(e.target.value)}

                  className="flex h-8 w-full rounded-md border border-input bg-background pl-8 pr-3 text-sm placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"

                />

              </div>

              <input

                type="text"

                placeholder="Filter by subject"

                value={manualSubject}

                onChange={(e) => setManualSubject(e.target.value)}

                className="flex h-8 w-full rounded-md border border-input bg-background px-3 text-sm placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"

              />

              <select

                value={manualStatus}

                onChange={(e) => setManualStatus(e.target.value)}

                className="flex h-8 w-full rounded-md border border-input bg-background px-3 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"

              >

                <option value="">All statuses</option>

                <option value="saved">Saved</option>

                <option value="draft">Draft</option>

              </select>

            </div>



            {manualLoading ? (

              <div className="flex justify-center py-8">

                <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />

              </div>

            ) : manualItems.length === 0 ? (

              <div className="text-center py-8 text-muted-foreground text-sm">

                <User className="h-8 w-8 mx-auto mb-2 opacity-30" />

                No manual evaluations found. Complete a manual evaluation first.

              </div>

            ) : (

              <div className="overflow-x-auto rounded-lg border">

                <table className="w-full text-sm">

                  <thead>

                    <tr className="border-b bg-muted/40 text-left text-xs text-muted-foreground">

                      <th className="px-3 py-2 font-medium">Student</th>

                      <th className="px-3 py-2 font-medium">Roll</th>

                      <th className="px-3 py-2 font-medium">Exam</th>

                      <th className="px-3 py-2 font-medium">Subject</th>

                      <th className="px-3 py-2 font-medium">Uploaded</th>

                      <th className="px-3 py-2 font-medium">Status</th>

                      <th className="px-3 py-2 font-medium"></th>

                    </tr>

                  </thead>

                  <tbody>

                    {manualItems.map((item) => (

                      <tr key={item.id} className="border-b last:border-0 hover:bg-muted/20">

                        <td className="px-3 py-2 font-medium">{item.student_name || "—"}</td>

                        <td className="px-3 py-2 text-muted-foreground">{item.roll_number || "—"}</td>

                        <td className="px-3 py-2">{item.exam_name || "—"}</td>

                        <td className="px-3 py-2 text-muted-foreground">{item.subject || "—"}</td>

                        <td className="px-3 py-2 text-muted-foreground whitespace-nowrap">{formatDate(item.upload_date)}</td>

                        <td className="px-3 py-2">

                          <div className="flex flex-col gap-0.5">

                            <Badge variant="outline" className="text-[10px] w-fit">

                              {item.status === "saved" ? "Saved" : "Draft"}

                            </Badge>

                            {item.ai_status && (

                              <span className="text-[10px] text-muted-foreground">{aiStatusLabel(item.ai_status)}</span>

                            )}

                          </div>

                        </td>

                        <td className="px-3 py-2 text-right">

                          <Button

                            size="sm"

                            variant="outline"

                            className="h-7 text-xs"

                            disabled={selectingManualId === item.id}

                            onClick={() => handleSelectManual(item)}

                          >

                            {selectingManualId === item.id

                              ? <Loader2 className="h-3 w-3 animate-spin" />

                              : "Use this"}

                          </Button>

                        </td>

                      </tr>

                    ))}

                  </tbody>

                </table>

              </div>

            )}



            {manualError && (

              <p className="text-xs text-destructive">{manualError}</p>

            )}

          </CardContent>

        </Card>



        {/* ── Step indicator ───────────────────────────────────────────── */}

        <div className="flex items-center gap-2 text-sm">

          <span className={`flex items-center gap-1.5 font-medium ${step === 1 ? "text-primary" : "text-green-600"}`}>

            {step > 1 ? <CheckCircle2 className="h-4 w-4" /> : <span className="h-5 w-5 rounded-full border-2 border-primary flex items-center justify-center text-xs font-bold">1</span>}

            Select Exam

          </span>

          <ChevronRight className="h-4 w-4 text-muted-foreground" />

          <span className={`flex items-center gap-1.5 font-medium ${step === 2 ? "text-primary" : "text-muted-foreground"}`}>

            <span className={`h-5 w-5 rounded-full border-2 flex items-center justify-center text-xs font-bold ${step === 2 ? "border-primary text-primary" : "border-muted-foreground text-muted-foreground"}`}>2</span>

            Upload Sheets

          </span>

        </div>



        {/* ── Step 1: Select Exam ──────────────────────────────────────── */}

        {step === 1 && (

          <Card>

            <CardHeader className="pb-3">

              <CardTitle className="text-base">Select Exam</CardTitle>

              <p className="text-xs text-muted-foreground">Choose the exam whose answer key will be used for AI grading.</p>

            </CardHeader>

            <CardContent className="space-y-3">

              <input

                type="text"

                placeholder="Search exam name, subject, class…"

                value={examSearch}

                onChange={(e) => setExamSearch(e.target.value)}

                className="flex h-8 w-full rounded-md border border-input bg-background px-3 text-sm placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"

              />



              {examsLoading ? (

                <div className="flex justify-center py-8">

                  <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />

                </div>

              ) : filteredExams.length === 0 ? (

                <div className="text-center py-8 text-muted-foreground text-sm">

                  <BookOpen className="h-8 w-8 mx-auto mb-2 opacity-30" />

                  No exams found. <Link href="/exams/new" className="text-primary underline">Create one</Link> first.

                </div>

              ) : (

                <div className="space-y-2 max-h-96 overflow-y-auto pr-1">

                  {filteredExams.map((exam) => {

                    const isSelected = selectedExam?.id === exam.id;

                    const hasKey     = exam.has_answer_key;

                    return (

                      <div

                        key={exam.id}

                        onClick={() => setSelectedExam(exam)}

                        className={`flex items-start gap-3 p-3 rounded-xl border cursor-pointer transition-all ${

                          isSelected

                            ? "border-primary bg-primary/5 shadow-sm"

                            : "hover:border-primary/30 hover:bg-muted/20"

                        }`}

                      >

                        <div className={`h-8 w-8 rounded-lg flex items-center justify-center shrink-0 ${isSelected ? "bg-primary text-primary-foreground" : "bg-muted"}`}>

                          <BookOpen className="h-4 w-4" />

                        </div>

                        <div className="flex-1 min-w-0">

                          <div className="flex items-center gap-2 flex-wrap">

                            <span className="font-medium text-sm">{exam.exam_name}</span>

                            {!hasKey && (

                              <Badge variant="outline" className="text-amber-600 border-amber-300 text-[10px]">

                                No Answer Key

                              </Badge>

                            )}

                          </div>

                          <p className="text-xs text-muted-foreground mt-0.5">

                            {exam.subject} · {exam.class_name}

                            {exam.total_marks ? ` · ${exam.total_marks} marks` : ""}

                            {exam.question_count ? ` · ${exam.question_count} questions` : ""}

                          </p>

                        </div>

                        {isSelected && <CheckCircle2 className="h-4 w-4 text-primary shrink-0 mt-0.5" />}

                      </div>

                    );

                  })}

                </div>

              )}



              {selectedExam && !selectedExam.has_answer_key && (

                <div className="flex items-start gap-2 px-3 py-2 rounded-lg bg-amber-50 border border-amber-200 text-amber-800 text-xs">

                  <span>⚠ This exam has no answer key. AI evaluation requires questions to be configured. </span>

                  <Link href={`/exams/${selectedExam.id}`} className="underline shrink-0">Configure now</Link>

                </div>

              )}



              <div className="flex justify-end pt-2">

                <Button

                  onClick={() => setStep(2)}

                  disabled={!selectedExam}

                >

                  Continue <ChevronRight className="h-4 w-4 ml-1" />

                </Button>

              </div>

            </CardContent>

          </Card>

        )}



        {/* ── Step 2: Upload ───────────────────────────────────────────── */}

        {step === 2 && selectedExam && (

          <>

            {/* Selected exam summary */}

            <div className="flex items-center gap-3 p-3 rounded-xl border bg-muted/30">

              <CheckCircle2 className="h-4 w-4 text-green-600 shrink-0" />

              <div className="flex-1 min-w-0 text-sm">

                <span className="font-medium">{selectedExam.exam_name}</span>

                <span className="text-muted-foreground ml-2">

                  {selectedExam.subject} · {selectedExam.class_name}

                  {selectedExam.total_marks ? ` · ${selectedExam.total_marks} marks` : ""}

                  {selectedExam.question_count ? ` · ${selectedExam.question_count} Qs` : ""}

                </span>

              </div>

              <Button variant="ghost" size="sm" className="text-xs h-7" onClick={() => setStep(1)}>

                Change

              </Button>

            </div>



            <Card>

              <CardHeader className="pb-3">

                <CardTitle className="text-base">Upload Answer Sheets</CardTitle>

                <p className="text-xs text-muted-foreground">

                  Upload one or more student answer-sheet PDFs. Each becomes a separate evaluation job.

                </p>

              </CardHeader>

              <CardContent className="space-y-3">



                {/* Drop zone */}

                <div

                  className="flex flex-col items-center justify-center gap-2 border-2 border-dashed border-muted-foreground/30 rounded-xl py-10 px-6 text-center hover:border-primary/40 hover:bg-muted/10 transition-colors cursor-pointer"

                  onClick={() => fileRef.current?.click()}

                  onDragOver={(e) => e.preventDefault()}

                  onDrop={(e) => {

                    e.preventDefault();

                    const dt = e.dataTransfer;

                    if (dt.files) {

                      const synth = { target: { files: dt.files } } as unknown as React.ChangeEvent<HTMLInputElement>;

                      handleFileChange(synth);

                    }

                  }}

                >

                  <div className="h-10 w-10 rounded-full bg-primary/10 flex items-center justify-center">

                    <Upload className="h-5 w-5 text-primary" />

                  </div>

                  <div>

                    <p className="text-sm font-medium">Click or drag PDFs here</p>

                    <p className="text-xs text-muted-foreground mt-0.5">PDF only · max 50 MB per file · multiple allowed</p>

                  </div>

                  <Button type="button" size="sm" variant="outline" className="mt-1">

                    Browse Files

                  </Button>

                </div>

                <input

                  ref={fileRef}

                  type="file"

                  accept="application/pdf"

                  multiple

                  className="hidden"

                  onChange={handleFileChange}

                />



                {/* File list */}

                {files.length > 0 && (

                  <div className="space-y-1.5">

                    {files.map((f, i) => (

                      <div key={`${f.name}-${i}`} className="flex items-center gap-2 py-1.5 px-3 rounded-lg border bg-muted/20">

                        <FileText className="h-4 w-4 text-primary shrink-0" />

                        <span className="text-sm flex-1 truncate">{f.name}</span>

                        <span className="text-xs text-muted-foreground shrink-0">{formatBytes(f.size)}</span>

                        <button

                          type="button"

                          onClick={() => removeFile(i)}

                          disabled={isBusy}

                          className="h-5 w-5 flex items-center justify-center rounded text-muted-foreground hover:text-destructive hover:bg-destructive/10 transition-colors"

                        >

                          <X className="h-3 w-3" />

                        </button>

                      </div>

                    ))}

                    <p className="text-xs text-muted-foreground px-1">

                      {files.length} file{files.length > 1 ? "s" : ""} selected

                    </p>

                  </div>

                )}



                {uploadError && (

                  <p className="text-xs text-destructive flex items-start gap-1.5 px-1">

                    <span className="shrink-0">⚠</span>{uploadError}

                  </p>

                )}



                <div className="flex justify-between pt-2">

                  <Button variant="ghost" size="sm" onClick={() => setStep(1)} disabled={isBusy}>

                    <ArrowLeft className="h-4 w-4 mr-1" />Back

                  </Button>

                  <Button

                    onClick={() => { setUploadError(null); uploadMutation.mutate(); }}

                    disabled={files.length === 0 || isBusy}

                  >

                    {isBusy

                      ? <><Loader2 className="h-4 w-4 mr-1.5 animate-spin" />Uploading…</>

                      : <><Sparkles className="h-4 w-4 mr-1.5" />Upload & Start</>}

                  </Button>

                </div>

              </CardContent>

            </Card>

          </>

        )}

      </div>

    </DashboardLayout>

  );

}


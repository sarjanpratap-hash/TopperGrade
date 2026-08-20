"use client";

/**
 * /papers/new — AI Exam Paper Generator wizard (Steps 1–5 + Generate)
 */

import { useCallback, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import {
  ArrowLeft, ChevronRight, Loader2, Upload, SkipForward, Sparkles, AlertTriangle,
} from "lucide-react";
import { paperGeneratorApi } from "@/lib/api";
import { getApiErrorMessage } from "@/lib/errors";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import {
  EXAM_TYPES, QUESTION_TYPE_OPTIONS, BLOOM_LEVELS, GENERATION_RULES_DEFAULT,
  type PaperCreatePayload, type QuestionTypeSpec,
} from "@/lib/paper-generator-types";

const BOARDS = ["CBSE", "ICSE", "State Board", "University", "Other"];
const CURRENT_YEAR = new Date().getFullYear();
const ACADEMIC_YEARS = [
  `${CURRENT_YEAR - 1}-${String(CURRENT_YEAR).slice(2)}`,
  `${CURRENT_YEAR}-${String(CURRENT_YEAR + 1).slice(2)}`,
];

const STEPS = [
  "Exam Details", "Syllabus", "Previous Papers", "Blueprint", "Rules", "Generate",
];

const SYLLABUS_ACCEPT = ".pdf,.docx,.txt,.png,.jpg,.jpeg";
const SYLLABUS_EXT = new Set(["pdf", "docx", "txt", "png", "jpg", "jpeg"]);

export default function NewPaperWizardPage() {
  const router = useRouter();
  const [step, setStep] = useState(1);
  const [paperId, setPaperId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [syllabusReady, setSyllabusReady] = useState(false);
  const [syllabusFile, setSyllabusFile] = useState<File | null>(null);
  const [manualSyllabusText, setManualSyllabusText] = useState("");
  const [syllabusBusy, setSyllabusBusy] = useState(false);
  const [prevCount, setPrevCount] = useState(0);

  const syllabusRef = useRef<HTMLInputElement>(null);
  const prevRef = useRef<HTMLInputElement>(null);

  const [form, setForm] = useState<PaperCreatePayload>({
    school_name: "",
    board: "CBSE",
    class_name: "",
    subject: "",
    exam_name: "Untitled Exam",
    exam_type: "Unit Test",
    academic_year: ACADEMIC_YEARS[1],
    max_marks: 100,
    passing_marks: 33,
    language: "English",
    duration_minutes: 180,
  });

  const [difficultyPreset, setDifficultyPreset] = useState("balanced");
  const [customDiff, setCustomDiff] = useState({ easy: 30, medium: 40, hard: 30 });
  const [questionTypes, setQuestionTypes] = useState<QuestionTypeSpec[]>([
    { type: "mcq", count: 10, marks_each: 1, total: 10 },
    { type: "short_answer", count: 5, marks_each: 2, total: 10 },
    { type: "long_answer", count: 4, marks_each: 5, total: 20 },
  ]);
  const [rules, setRules] = useState(GENERATION_RULES_DEFAULT);
  const [bloom, setBloom] = useState<Record<string, number>>({});

  const marksTotal = questionTypes.reduce((s, q) => s + q.count * q.marks_each, 0);

  const ensurePaper = useCallback(async () => {
    if (paperId) return paperId;
    const res = await paperGeneratorApi.create(form);
    setPaperId(res.data.id);
    return res.data.id;
  }, [paperId, form]);

  const handleStep1 = async () => {
    setError("");
    if (!form.subject.trim() || !form.class_name.trim()) {
      setError("Subject and class are required.");
      return;
    }
    setBusy(true);
    try {
      const id = await ensurePaper();
      await paperGeneratorApi.update(id, { ...form, wizard_step: 2 });
      setStep(2);
    } catch (e) {
      setError(getApiErrorMessage(e, "Could not save exam details."));
    } finally {
      setBusy(false);
    }
  };

  const uploadSyllabus = async (file: File) => {
    const ext = file.name.split(".").pop()?.toLowerCase() ?? "";
    if (!SYLLABUS_EXT.has(ext)) {
      setError(`Unsupported file type (.${ext}). Use PDF, DOCX, TXT, or images.`);
      return;
    }
    setSyllabusFile(file);
    setError("");
  };

  const submitSyllabusStep = async () => {
    const hasFile = Boolean(syllabusFile);
    const hasText = Boolean(manualSyllabusText.trim());
    if (!hasFile && !hasText) {
      setError("Please upload a syllabus or paste the syllabus text.");
      return;
    }
    setError("");
    setSyllabusBusy(true);
    try {
      const id = await ensurePaper();
      await paperGeneratorApi.uploadSyllabus(id, {
        file: syllabusFile,
        manualText: manualSyllabusText,
      });
      setSyllabusReady(true);
      setStep(3);
    } catch (e) {
      setError(getApiErrorMessage(e, "Syllabus upload failed."));
    } finally {
      setSyllabusBusy(false);
    }
  };

  const syllabusCanContinue = Boolean(syllabusFile || manualSyllabusText.trim());

  const uploadPrev = async (file: File) => {
    setBusy(true);
    try {
      const id = await ensurePaper();
      await paperGeneratorApi.uploadPreviousPaper(id, file);
      setPrevCount((c) => c + 1);
    } catch (e) {
      setError(getApiErrorMessage(e, "Upload failed."));
    } finally {
      setBusy(false);
    }
  };

  const handleBlueprint = async () => {
    setError("");
    if (difficultyPreset === "custom") {
      const sum = customDiff.easy + customDiff.medium + customDiff.hard;
      if (Math.abs(sum - 100) > 0.5) {
        setError("Custom difficulty must sum to 100%.");
        return;
      }
    }
    setBusy(true);
    try {
      const id = await ensurePaper();
      await paperGeneratorApi.updateBlueprint(id, {
        difficulty_preset: difficultyPreset,
        difficulty_custom: difficultyPreset === "custom" ? customDiff : undefined,
        bloom_distribution: Object.keys(bloom).length ? bloom : undefined,
        question_types: questionTypes.map((q) => ({
          ...q,
          total: q.count * q.marks_each,
        })),
      });
      await paperGeneratorApi.update(id, { max_marks: marksTotal, wizard_step: 5 });
      setStep(5);
    } catch (e) {
      setError(getApiErrorMessage(e, "Could not save blueprint."));
    } finally {
      setBusy(false);
    }
  };

  const handleGenerate = async () => {
    if (!syllabusReady) {
      setError("Please upload a syllabus or paste the syllabus text.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const id = await ensurePaper();
      await paperGeneratorApi.update(id, { generation_rules: rules, wizard_step: 6 });
      await paperGeneratorApi.generate(id, { regenerate_all: true });
      router.push(`/papers/${id}`);
    } catch (e) {
      setError(getApiErrorMessage(e, "Generation failed."));
    } finally {
      setBusy(false);
    }
  };

  const updateQType = (idx: number, patch: Partial<QuestionTypeSpec>) => {
    setQuestionTypes((prev) =>
      prev.map((q, i) => (i === idx ? { ...q, ...patch, total: (patch.count ?? q.count) * (patch.marks_each ?? q.marks_each) } : q)),
    );
  };

  return (
    <DashboardLayout title="New Paper" fullWidth>
      <div className="max-w-3xl mx-auto space-y-6">
        <div className="flex items-center gap-3">
          <Button asChild variant="ghost" size="icon" className="h-8 w-8">
            <Link href="/papers"><ArrowLeft className="h-4 w-4" /></Link>
          </Button>
          <div>
            <h1 className="text-lg font-bold">Create Exam Paper</h1>
            <p className="text-xs text-muted-foreground">Step {step} of {STEPS.length}: {STEPS[step - 1]}</p>
          </div>
        </div>

        <div className="flex flex-wrap gap-2">
          {STEPS.map((label, i) => (
            <Badge
              key={label}
              variant={step === i + 1 ? "default" : step > i + 1 ? "outline" : "secondary"}
              className={cn("text-[10px]", step > i + 1 && "text-primary border-primary/40")}
            >
              {i + 1}. {label}
            </Badge>
          ))}
        </div>

        {error && (
          <div className="rounded-lg bg-destructive/10 border border-destructive/20 px-4 py-3 text-sm text-destructive flex gap-2">
            <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" />
            {error}
          </div>
        )}

        {/* Step 1 */}
        {step === 1 && (
          <Card>
            <CardContent className="pt-6 space-y-4">
              <h2 className="font-semibold">Exam Details</h2>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div className="space-y-1 sm:col-span-2">
                  <label className="text-xs font-medium">School Name</label>
                  <Input value={form.school_name ?? ""} onChange={(e) => setForm((f) => ({ ...f, school_name: e.target.value }))} />
                </div>
                <div className="space-y-1">
                  <label className="text-xs font-medium">Board *</label>
                  <select className="flex h-9 w-full rounded-md border border-input bg-background px-3 text-sm" value={form.board} onChange={(e) => setForm((f) => ({ ...f, board: e.target.value }))}>
                    {BOARDS.map((b) => <option key={b} value={b}>{b}</option>)}
                  </select>
                </div>
                <div className="space-y-1">
                  <label className="text-xs font-medium">Class / Grade *</label>
                  <Input value={form.class_name} onChange={(e) => setForm((f) => ({ ...f, class_name: e.target.value }))} placeholder="Class 10" />
                </div>
                <div className="space-y-1">
                  <label className="text-xs font-medium">Subject *</label>
                  <Input value={form.subject} onChange={(e) => setForm((f) => ({ ...f, subject: e.target.value }))} />
                </div>
                <div className="space-y-1">
                  <label className="text-xs font-medium">Exam Name</label>
                  <Input value={form.exam_name} onChange={(e) => setForm((f) => ({ ...f, exam_name: e.target.value }))} />
                </div>
                <div className="space-y-1">
                  <label className="text-xs font-medium">Exam Type</label>
                  <select className="flex h-9 w-full rounded-md border border-input bg-background px-3 text-sm" value={form.exam_type} onChange={(e) => setForm((f) => ({ ...f, exam_type: e.target.value }))}>
                    {EXAM_TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
                  </select>
                </div>
                <div className="space-y-1">
                  <label className="text-xs font-medium">Academic Year</label>
                  <Input value={form.academic_year} onChange={(e) => setForm((f) => ({ ...f, academic_year: e.target.value }))} />
                </div>
                <div className="space-y-1">
                  <label className="text-xs font-medium">Exam Date</label>
                  <Input type="date" onChange={(e) => setForm((f) => ({ ...f, exam_date: e.target.value }))} />
                </div>
                <div className="space-y-1">
                  <label className="text-xs font-medium">Duration (min)</label>
                  <Input type="number" value={form.duration_minutes ?? ""} onChange={(e) => setForm((f) => ({ ...f, duration_minutes: parseInt(e.target.value, 10) || undefined }))} />
                </div>
                <div className="space-y-1">
                  <label className="text-xs font-medium">Max Marks</label>
                  <Input type="number" value={form.max_marks} onChange={(e) => setForm((f) => ({ ...f, max_marks: parseFloat(e.target.value) || 0 }))} />
                </div>
                <div className="space-y-1">
                  <label className="text-xs font-medium">Passing Marks</label>
                  <Input type="number" value={form.passing_marks ?? ""} onChange={(e) => setForm((f) => ({ ...f, passing_marks: parseFloat(e.target.value) || undefined }))} />
                </div>
                <div className="space-y-1">
                  <label className="text-xs font-medium">Language</label>
                  <Input value={form.language} onChange={(e) => setForm((f) => ({ ...f, language: e.target.value }))} />
                </div>
              </div>
              <div className="flex justify-end">
                <Button onClick={() => void handleStep1()} disabled={busy}>
                  {busy && <Loader2 className="h-4 w-4 mr-1 animate-spin" />}
                  Continue <ChevronRight className="h-4 w-4 ml-1" />
                </Button>
              </div>
            </CardContent>
          </Card>
        )}

        {/* Step 2 — Syllabus */}
        {step === 2 && (
          <Card>
            <CardContent className="pt-6 space-y-4">
              <div className="flex items-center gap-2">
                <h2 className="font-semibold">Latest Syllabus</h2>
                <Badge variant="outline" className="text-[10px] text-destructive border-destructive/30">Required</Badge>
              </div>
              <p className="text-xs text-muted-foreground">
                Upload the latest syllabus (PDF, DOCX, TXT, or image) or paste it below.
                Provide at least one — if both are given, the file is used as the primary source and pasted text is extra context.
              </p>

              <div
                className={cn(
                  "border-2 border-dashed rounded-xl py-10 text-center cursor-pointer hover:border-primary/40 transition-colors",
                  syllabusFile && "border-primary/50 bg-primary/5",
                )}
                onClick={() => !syllabusBusy && syllabusRef.current?.click()}
              >
                {syllabusBusy ? (
                  <>
                    <Loader2 className="h-8 w-8 mx-auto text-primary mb-2 animate-spin" />
                    <p className="text-sm font-medium">Extracting syllabus content…</p>
                    <p className="text-xs text-muted-foreground mt-1">This may take a moment for PDFs and images</p>
                  </>
                ) : (
                  <>
                    <Upload className="h-8 w-8 mx-auto text-muted-foreground mb-2" />
                    <p className="text-sm font-medium">
                      {syllabusFile ? syllabusFile.name : "Upload syllabus file"}
                    </p>
                    <p className="text-xs text-muted-foreground mt-1">PDF · DOCX · TXT · JPG · PNG</p>
                  </>
                )}
              </div>
              <input
                ref={syllabusRef}
                type="file"
                className="hidden"
                accept={SYLLABUS_ACCEPT}
                disabled={syllabusBusy}
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) void uploadSyllabus(f);
                  e.target.value = "";
                }}
              />

              <div className="relative">
                <div className="absolute inset-x-0 top-1/2 -translate-y-1/2 flex items-center gap-3">
                  <div className="flex-1 border-t" />
                  <span className="text-[10px] uppercase tracking-wide text-muted-foreground bg-card px-2">or paste manually</span>
                  <div className="flex-1 border-t" />
                </div>
              </div>

              <div className="space-y-1 pt-4">
                <label className="text-xs font-medium">Syllabus text</label>
                <textarea
                  className="flex min-h-[180px] w-full rounded-md border border-input bg-background px-3 py-2 text-sm resize-y disabled:opacity-50"
                  placeholder="Paste or type the full syllabus here (units, chapters, topics)…"
                  value={manualSyllabusText}
                  disabled={syllabusBusy}
                  onChange={(e) => {
                    setManualSyllabusText(e.target.value);
                    if (error === "Please upload a syllabus or paste the syllabus text.") {
                      setError("");
                    }
                  }}
                />
              </div>

              {!syllabusCanContinue && !syllabusBusy && (
                <p className="text-xs text-amber-700 bg-amber-50 border border-amber-200 rounded-lg px-3 py-2">
                  Please upload a syllabus or paste the syllabus text.
                </p>
              )}

              <div className="flex justify-between">
                <Button variant="ghost" onClick={() => setStep(1)} disabled={syllabusBusy}>Back</Button>
                <Button
                  disabled={!syllabusCanContinue || syllabusBusy}
                  onClick={() => void submitSyllabusStep()}
                >
                  {syllabusBusy && <Loader2 className="h-4 w-4 mr-1 animate-spin" />}
                  Continue
                </Button>
              </div>
            </CardContent>
          </Card>
        )}

        {/* Step 3 — Previous papers */}
        {step === 3 && (
          <Card>
            <CardContent className="pt-6 space-y-4">
              <div className="flex items-center gap-2">
                <h2 className="font-semibold">Previous Year Papers</h2>
                <Badge variant="outline" className="text-[10px]">Optional</Badge>
              </div>
              <p className="text-xs text-muted-foreground">
                Upload previous papers for pattern analysis only. Questions are never copied — only style, structure, and marks distribution are learned.
              </p>
              <div className="border-2 border-dashed rounded-xl py-10 text-center cursor-pointer hover:border-primary/40" onClick={() => prevRef.current?.click()}>
                <Upload className="h-6 w-6 mx-auto text-muted-foreground mb-2" />
                <p className="text-sm">Upload previous paper ({prevCount} added)</p>
              </div>
              <input ref={prevRef} type="file" className="hidden" accept=".pdf,.docx,.png,.jpg,.jpeg" onChange={(e) => { const f = e.target.files?.[0]; if (f) void uploadPrev(f); e.target.value = ""; }} />
              <div className="flex justify-between">
                <Button variant="ghost" onClick={() => setStep(2)}>Back</Button>
                <div className="flex gap-2">
                  <Button variant="outline" onClick={() => setStep(4)}><SkipForward className="h-3.5 w-3.5 mr-1" />Skip</Button>
                  <Button onClick={() => setStep(4)}>Continue</Button>
                </div>
              </div>
            </CardContent>
          </Card>
        )}

        {/* Step 4 — Blueprint */}
        {step === 4 && (
          <Card>
            <CardContent className="pt-6 space-y-4">
              <h2 className="font-semibold">Blueprint</h2>
              <div className="space-y-2">
                <label className="text-xs font-medium">Difficulty</label>
                <div className="flex flex-wrap gap-2">
                  {["easy", "balanced", "hard", "competitive", "custom"].map((d) => (
                    <Button key={d} size="sm" variant={difficultyPreset === d ? "default" : "outline"} onClick={() => setDifficultyPreset(d)} className="capitalize text-xs">{d}</Button>
                  ))}
                </div>
                {difficultyPreset === "custom" && (
                  <div className="grid grid-cols-3 gap-2 mt-2">
                    {(["easy", "medium", "hard"] as const).map((k) => (
                      <div key={k}>
                        <label className="text-[10px] capitalize">{k} %</label>
                        <Input type="number" value={customDiff[k]} onChange={(e) => setCustomDiff((d) => ({ ...d, [k]: parseFloat(e.target.value) || 0 }))} />
                      </div>
                    ))}
                    <p className="col-span-3 text-xs text-muted-foreground">Total: {customDiff.easy + customDiff.medium + customDiff.hard}%</p>
                  </div>
                )}
              </div>
              <div className="space-y-2">
                <label className="text-xs font-medium">Question Types</label>
                {questionTypes.map((qt, i) => (
                  <div key={i} className="grid grid-cols-4 gap-2 items-end">
                    <select className="h-9 rounded-md border px-2 text-sm" value={qt.type} onChange={(e) => updateQType(i, { type: e.target.value })}>
                      {QUESTION_TYPE_OPTIONS.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}
                    </select>
                    <Input type="number" placeholder="Count" value={qt.count} onChange={(e) => updateQType(i, { count: parseInt(e.target.value, 10) || 0 })} />
                    <Input type="number" placeholder="Marks" value={qt.marks_each} onChange={(e) => updateQType(i, { marks_each: parseFloat(e.target.value) || 0 })} />
                    <span className="text-xs text-muted-foreground pb-2">= {qt.count * qt.marks_each} marks</span>
                  </div>
                ))}
                <p className="text-sm font-medium">Live total: {marksTotal} marks</p>
              </div>
              <div className="flex justify-between">
                <Button variant="ghost" onClick={() => setStep(3)}>Back</Button>
                <Button onClick={() => void handleBlueprint()} disabled={busy}>Continue</Button>
              </div>
            </CardContent>
          </Card>
        )}

        {/* Step 5 — Rules */}
        {step === 5 && (
          <Card>
            <CardContent className="pt-6 space-y-4">
              <h2 className="font-semibold">AI Generation Rules</h2>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                {Object.entries(rules).map(([key, val]) => (
                  <label key={key} className="flex items-center gap-2 text-sm cursor-pointer">
                    <input type="checkbox" checked={val} onChange={(e) => setRules((r) => ({ ...r, [key]: e.target.checked }))} className="rounded" />
                    <span className="text-xs">{key.replace(/_/g, " ")}</span>
                  </label>
                ))}
              </div>
              <div className="flex justify-between">
                <Button variant="ghost" onClick={() => setStep(4)}>Back</Button>
                <Button onClick={() => setStep(6)}>Continue</Button>
              </div>
            </CardContent>
          </Card>
        )}

        {/* Step 6 — Generate */}
        {step === 6 && (
          <Card>
            <CardContent className="pt-6 space-y-4 text-center">
              <Sparkles className="h-12 w-12 mx-auto text-primary" />
              <h2 className="font-semibold text-lg">Ready to Generate</h2>
              <p className="text-sm text-muted-foreground">
                AI will create a completely original paper from your syllabus
                {prevCount > 0 ? ` using patterns from ${prevCount} previous paper(s).` : "."}
              </p>
              {!syllabusReady && (
                <p className="text-sm text-destructive">Please upload a syllabus or paste the syllabus text.</p>
              )}
              <div className="flex justify-center gap-3">
                <Button variant="ghost" onClick={() => setStep(5)}>Back</Button>
                <Button variant="gradient" size="lg" onClick={() => void handleGenerate()} disabled={busy || !syllabusReady}>
                  {busy ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : <Sparkles className="h-4 w-4 mr-2" />}
                  Generate Paper
                </Button>
              </div>
            </CardContent>
          </Card>
        )}
      </div>
    </DashboardLayout>
  );
}

"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import Link from "next/link";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeft, Loader2, Save, Sparkles, Download, CheckCircle2,
  RefreshCw, Trash2, Plus, Wand2,
} from "lucide-react";
import { paperGeneratorApi, downloadBlob } from "@/lib/api";
import { getApiErrorMessage } from "@/lib/errors";
import { useToast } from "@/hooks/use-toast";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import type { GeneratedQuestionItem } from "@/lib/paper-generator-types";

export default function PaperEditorPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const qc = useQueryClient();
  const { success: toastOk, error: toastErr } = useToast();

  const [questions, setQuestions] = useState<GeneratedQuestionItem[]>([]);
  const [dirty, setDirty] = useState(false);
  const [savedAt, setSavedAt] = useState<Date | null>(null);
  const autosaveRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const { data: paper, isLoading } = useQuery({
    queryKey: ["generated-paper", id],
    queryFn: () => paperGeneratorApi.get(id).then((r) => r.data),
    enabled: !!id,
  });

  useEffect(() => {
    if (paper?.questions) {
      setQuestions(paper.questions);
    }
  }, [paper?.questions]);

  const saveMutation = useMutation({
    mutationFn: () => paperGeneratorApi.saveQuestions(id, questions),
    onSuccess: () => {
      setDirty(false);
      setSavedAt(new Date());
      qc.invalidateQueries({ queryKey: ["generated-paper", id] });
    },
    onError: (e) => toastErr(getApiErrorMessage(e, "Save failed.")),
  });

  const qualityMutation = useMutation({
    mutationFn: () => paperGeneratorApi.qualityCheck(id),
    onSuccess: (res) => {
      toastOk(`Quality score: ${res.data.score}/100`);
      qc.invalidateQueries({ queryKey: ["generated-paper", id] });
    },
  });

  const generateMutation = useMutation({
    mutationFn: (questionId?: string) =>
      paperGeneratorApi.generate(id, { regenerate_all: !questionId, question_id: questionId }),
    onSuccess: () => {
      toastOk("Regenerated.");
      qc.invalidateQueries({ queryKey: ["generated-paper", id] });
    },
  });

  const publishMutation = useMutation({
    mutationFn: () => paperGeneratorApi.saveAsExam(id),
    onSuccess: (res) => {
      toastOk("Published as exam.");
      router.push(`/exams/${res.data.exam_id}`);
    },
  });

  const doSave = useCallback(() => {
    if (questions.length && dirty) saveMutation.mutate();
  }, [questions, dirty, saveMutation]);

  useEffect(() => {
    autosaveRef.current = setInterval(doSave, 10_000);
    return () => { if (autosaveRef.current) clearInterval(autosaveRef.current); };
  }, [doSave]);

  const updateQ = (idx: number, patch: Partial<GeneratedQuestionItem>) => {
    setQuestions((prev) => prev.map((q, i) => (i === idx ? { ...q, ...patch } : q)));
    setDirty(true);
  };

  const removeQ = (idx: number) => {
    setQuestions((prev) => prev.filter((_, i) => i !== idx).map((q, i) => ({ ...q, question_number: i + 1, sort_order: i + 1 })));
    setDirty(true);
  };

  const duplicateQ = (idx: number) => {
    const src = questions[idx];
    const copy = { ...src, id: undefined, question_number: questions.length + 1, sort_order: questions.length + 1 };
    setQuestions((prev) => [...prev, copy]);
    setDirty(true);
  };

  const exportPdf = async () => {
    try {
      const res = await paperGeneratorApi.exportPdf(id);
      downloadBlob(res.data, `${paper?.exam_name ?? "paper"}.pdf`);
    } catch (e) {
      toastErr(getApiErrorMessage(e, "Export failed."));
    }
  };

  const totalMarks = questions.reduce((s, q) => s + q.max_marks, 0);

  if (isLoading || !paper) {
    return (
      <DashboardLayout title="Paper Editor">
        <div className="flex justify-center py-20"><Loader2 className="h-8 w-8 animate-spin" /></div>
      </DashboardLayout>
    );
  }

  const quality = paper.quality_report;

  return (
    <DashboardLayout title={paper.exam_name} fullWidth>
      <div className="max-w-4xl mx-auto space-y-6">
        <div className="flex items-start justify-between gap-4 flex-wrap">
          <div className="flex items-center gap-3">
            <Button asChild variant="ghost" size="icon" className="h-8 w-8">
              <Link href="/papers"><ArrowLeft className="h-4 w-4" /></Link>
            </Button>
            <div>
              <h1 className="text-lg font-bold flex items-center gap-2">
                <Wand2 className="h-5 w-5 text-primary" />
                {paper.exam_name}
              </h1>
              <p className="text-xs text-muted-foreground">
                {paper.subject} · {paper.class_name} · v{paper.current_version}
                {savedAt && ` · Saved ${savedAt.toLocaleTimeString()}`}
              </p>
            </div>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="outline" onClick={() => doSave()} disabled={saveMutation.isPending || !dirty}>
              <Save className="h-3.5 w-3.5 mr-1" />Save
            </Button>
            <Button size="sm" variant="outline" onClick={() => qualityMutation.mutate()} disabled={qualityMutation.isPending}>
              Quality Check
            </Button>
            <Button size="sm" variant="outline" onClick={() => generateMutation.mutate(undefined)} disabled={generateMutation.isPending}>
              <RefreshCw className="h-3.5 w-3.5 mr-1" />Regenerate All
            </Button>
            <Button size="sm" variant="outline" onClick={() => void exportPdf()}>
              <Download className="h-3.5 w-3.5 mr-1" />PDF
            </Button>
            <Button size="sm" variant="gradient" onClick={() => publishMutation.mutate()} disabled={publishMutation.isPending}>
              Publish as Exam
            </Button>
          </div>
        </div>

        {quality && (
          <Card>
            <CardHeader className="pb-2">
              <CardTitle className="text-sm flex items-center gap-2">
                Quality Score: <span className="text-primary">{quality.score}/100</span>
              </CardTitle>
            </CardHeader>
            <CardContent className="text-xs space-y-1">
              <div className="flex flex-wrap gap-3">
                {[
                  ["Chapters", quality.chapters_covered],
                  ["Difficulty", quality.difficulty_match],
                  ["Marks", quality.marks_correct],
                  ["Numbering", quality.numbering_sequential],
                  ["No dupes", quality.no_duplicates],
                ].map(([label, ok]) => (
                  <span key={String(label)} className={ok ? "text-green-700" : "text-amber-700"}>
                    {ok ? "✓" : "○"} {label}
                  </span>
                ))}
              </div>
              {quality.suggestions.map((s) => (
                <p key={s} className="text-muted-foreground">• {s}</p>
              ))}
            </CardContent>
          </Card>
        )}

        <div className="flex items-center justify-between text-sm">
          <span>{questions.length} questions · {totalMarks} marks (target {paper.max_marks})</span>
          <Badge variant="outline">{paper.status}</Badge>
        </div>

        <div className="space-y-3">
          {questions.map((q, idx) => (
            <Card key={q.id ?? idx}>
              <CardContent className="pt-4 space-y-2">
                <div className="flex items-center gap-2 flex-wrap">
                  <Badge variant="outline">Q{q.question_number}</Badge>
                  <Badge variant="secondary" className="text-[10px]">{q.question_type}</Badge>
                  <Badge variant="secondary" className="text-[10px]">{q.difficulty}</Badge>
                  {q.topic && <span className="text-[10px] text-muted-foreground truncate">{q.topic}</span>}
                  <Input type="number" className="h-7 w-16 ml-auto text-xs" value={q.max_marks} onChange={(e) => updateQ(idx, { max_marks: parseFloat(e.target.value) || 0 })} />
                  <span className="text-xs text-muted-foreground">marks</span>
                  <Button size="icon" variant="ghost" className="h-7 w-7" onClick={() => generateMutation.mutate(q.id)} title="Regenerate">
                    <RefreshCw className="h-3 w-3" />
                  </Button>
                  <Button size="icon" variant="ghost" className="h-7 w-7" onClick={() => duplicateQ(idx)} title="Duplicate">
                    <Plus className="h-3 w-3" />
                  </Button>
                  <Button size="icon" variant="ghost" className="h-7 w-7 text-destructive" onClick={() => removeQ(idx)}>
                    <Trash2 className="h-3 w-3" />
                  </Button>
                </div>
                <Textarea value={q.question_text} onChange={(e) => updateQ(idx, { question_text: e.target.value })} rows={2} className="text-sm" />
                {q.correct_answer != null && (
                  <Textarea value={q.correct_answer ?? ""} onChange={(e) => updateQ(idx, { correct_answer: e.target.value })} rows={2} className="text-sm" placeholder="Expected answer / key" />
                )}
                {q.marking_scheme && (
                  <p className="text-[10px] text-muted-foreground bg-muted/30 rounded px-2 py-1">{q.marking_scheme}</p>
                )}
              </CardContent>
            </Card>
          ))}
        </div>

        {questions.length === 0 && (
          <Card>
            <CardContent className="py-12 text-center">
              <Sparkles className="h-10 w-10 mx-auto text-muted-foreground/30 mb-3" />
              <p className="text-sm text-muted-foreground">No questions yet. Run generation from the wizard.</p>
              <Button className="mt-4" onClick={() => generateMutation.mutate(undefined)}>Generate Now</Button>
            </CardContent>
          </Card>
        )}
      </div>
    </DashboardLayout>
  );
}

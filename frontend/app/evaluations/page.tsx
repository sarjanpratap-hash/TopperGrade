"use client";

/**
 * /evaluations — AI Evaluation Queue
 *
 * Shows all EvaluationJobs for the logged-in teacher.
 * Filters: exam, status.  Click a row → review screen.
 */

import { useState } from "react";
import Link from "next/link";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import {
  Plus, Sparkles, Loader2, Search, Trash2,
  Clock, CheckCircle2, AlertTriangle, PlayCircle, Download,
} from "lucide-react";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { evaluationPipelineApi, examApi, downloadBlob } from "@/lib/api";
import type { EvaluationJobStatus } from "@/lib/types";

// ─── Status display ───────────────────────────────────────────────────────────

const STATUS_META: Record<EvaluationJobStatus, { label: string; cls: string; icon: React.ElementType }> = {
  uploaded:        { label: "Uploaded",          cls: "bg-slate-100 text-slate-700 border-slate-300",  icon: Clock },
  ocr_processing:  { label: "OCR Processing",    cls: "bg-blue-100 text-blue-700 border-blue-300",     icon: Loader2 },
  ocr_complete:    { label: "OCR Complete",       cls: "bg-sky-100 text-sky-700 border-sky-300",        icon: CheckCircle2 },
  ai_evaluating:   { label: "AI Evaluating",      cls: "bg-purple-100 text-purple-700 border-purple-300", icon: Sparkles },
  ready_for_review:{ label: "Ready for Review",   cls: "bg-amber-100 text-amber-700 border-amber-300", icon: AlertTriangle },
  completed:       { label: "Completed",          cls: "bg-green-100 text-green-700 border-green-300", icon: CheckCircle2 },
  failed:          { label: "Failed",             cls: "bg-red-100 text-red-700 border-red-300",       icon: AlertTriangle },
};

function StatusBadge({ value }: { value: EvaluationJobStatus }) {
  const m = STATUS_META[value] ?? STATUS_META.uploaded;
  const Icon = m.icon;
  return (
    <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium border ${m.cls}`}>
      <Icon className={`h-3 w-3 ${value === "ocr_processing" || value === "ai_evaluating" ? "animate-spin" : ""}`} />
      {m.label}
    </span>
  );
}

function GradeBadge({ grade, pct }: { grade?: string | null; pct?: number | null }) {
  if (!grade) return <span className="text-muted-foreground text-xs">—</span>;
  const colorMap: Record<string, string> = {
    "A+": "bg-emerald-100 text-emerald-800",
    "A":  "bg-green-100 text-green-800",
    "B+": "bg-teal-100 text-teal-800",
    "B":  "bg-blue-100 text-blue-800",
    "C":  "bg-yellow-100 text-yellow-800",
    "D":  "bg-orange-100 text-orange-800",
    "F":  "bg-red-100 text-red-800",
  };
  return (
    <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded text-xs font-bold ${colorMap[grade] ?? "bg-muted"}`}>
      {grade}
      {pct != null && <span className="font-normal opacity-80">{pct.toFixed(0)}%</span>}
    </span>
  );
}

const POLLING_STATUSES: EvaluationJobStatus[] = [
  "ocr_processing", "ocr_complete", "ai_evaluating",
];

// ─── Page ─────────────────────────────────────────────────────────────────────

const STATUS_FILTERS = [
  { key: "all",             label: "All" },
  { key: "uploaded",        label: "Uploaded" },
  { key: "ready_for_review",label: "Ready for Review" },
  { key: "completed",       label: "Completed" },
  { key: "failed",          label: "Failed" },
] as const;

export default function EvaluationsPage() {
  const qc = useQueryClient();
  const [search,       setSearch]       = useState("");
  const [examFilter,   setExamFilter]   = useState<string>("all");
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [page, setPage] = useState(1);

  // Load jobs
  const { data, isLoading } = useQuery({
    queryKey: ["evaluations", examFilter, statusFilter, page],
    queryFn: () =>
      evaluationPipelineApi.list({
        exam_id:   examFilter  !== "all" ? examFilter  : undefined,
        status:    statusFilter !== "all" ? statusFilter : undefined,
        page,
        page_size: 25,
      }).then((r) => r.data),
    staleTime: 5_000,
    refetchInterval: (query) => {
      const jobs = query.state.data?.jobs ?? [];
      const processing = jobs.some((j) => POLLING_STATUSES.includes(j.status));
      return processing ? 3_000 : false;
    },
  });

  // Load exam list for filter dropdown
  const { data: examListData } = useQuery({
    queryKey: ["exams", "all-for-filter"],
    queryFn:  () => examApi.list({ page: 1, page_size: 100 }).then((r) => r.data),
    staleTime: 60_000,
  });
  const examOptions = examListData?.exams ?? [];

  // Delete mutation
  const deleteMutation = useMutation({
    mutationFn: (id: string) => evaluationPipelineApi.delete(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["evaluations"] }),
  });

  const jobs = data?.jobs ?? [];

  const filtered = jobs.filter((j) => {
    if (!search) return true;
    const q = search.toLowerCase();
    return (
      (j.display_name || "").toLowerCase().includes(q) ||
      (j.student_name || "").toLowerCase().includes(q) ||
      (j.student_roll || "").toLowerCase().includes(q) ||
      (j.exam_name    || "").toLowerCase().includes(q) ||
      (j.original_filename || "").toLowerCase().includes(q)
    );
  });

  return (
    <DashboardLayout title="AI Evaluation Queue">
      <div className="space-y-5">

        {/* ── Header ──────────────────────────────────────────────────────── */}
        <div className="flex flex-col sm:flex-row sm:items-center gap-3">
          <div className="flex-1">
            <h1 className="text-xl font-bold flex items-center gap-2">
              <Sparkles className="h-5 w-5 text-primary" />
              AI Evaluation Queue
            </h1>
            <p className="text-sm text-muted-foreground mt-0.5">
              Upload student answer sheets and run AI evaluation against exam answer keys.
            </p>
          </div>
          <div className="flex gap-2">
            <Button
              variant="outline" size="sm"
              onClick={async () => {
                const blob = await evaluationPipelineApi.exportAll(
                  examFilter !== "all" ? examFilter : undefined
                ).then((r) => r.data);
                downloadBlob(blob, "evaluations.xlsx");
              }}
            >
              <Download className="h-4 w-4 mr-1.5" />Export All
            </Button>
            <Button asChild size="sm">
              <Link href="/evaluations/new">
                <Plus className="h-4 w-4 mr-1.5" />New Evaluation
              </Link>
            </Button>
          </div>
        </div>

        {/* ── Filters ─────────────────────────────────────────────────────── */}
        <div className="flex flex-wrap gap-3 items-center">
          <div className="relative flex-1 min-w-[200px] max-w-xs">
            <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-muted-foreground" />
            <Input
              placeholder="Search student, exam…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="pl-8 h-8 text-sm"
            />
          </div>

          <select
            value={examFilter}
            onChange={(e) => { setExamFilter(e.target.value); setPage(1); }}
            className="h-8 rounded-md border border-input bg-background px-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            <option value="all">All Exams</option>
            {examOptions.map((e) => (
              <option key={e.id} value={e.id}>{e.exam_name}</option>
            ))}
          </select>

          <div className="flex gap-1">
            {STATUS_FILTERS.map((f) => (
              <Button
                key={f.key}
                size="sm" variant={statusFilter === f.key ? "default" : "outline"}
                className="h-8 text-xs"
                onClick={() => { setStatusFilter(f.key); setPage(1); }}
              >
                {f.label}
              </Button>
            ))}
          </div>
        </div>

        {/* ── Table ───────────────────────────────────────────────────────── */}
        {isLoading ? (
          <div className="flex justify-center py-16">
            <Loader2 className="h-7 w-7 animate-spin text-muted-foreground" />
          </div>
        ) : filtered.length === 0 ? (
          <div className="text-center py-20 text-muted-foreground">
            <Sparkles className="h-10 w-10 mx-auto mb-3 opacity-20" />
            <p className="font-semibold">No evaluation jobs yet</p>
            <p className="text-sm mt-1">Click <strong>New Evaluation</strong> to upload student answer sheets.</p>
          </div>
        ) : (
          <>
            <div className="rounded-xl border overflow-hidden">
              <table className="w-full text-sm">
                <thead className="bg-muted/40">
                  <tr>
                    {["Student", "Exam", "File", "Status", "Score", "Grade", "Date", ""].map((h) => (
                      <th key={h} className="text-left px-3 py-2.5 text-xs font-semibold text-muted-foreground">
                        {h}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {filtered.map((job) => (
                    <tr
                      key={job.id}
                      className="hover:bg-muted/20 transition-colors cursor-pointer"
                      onClick={() => window.location.href = `/evaluations/${job.id}`}
                    >
                      <td className="px-3 py-2.5">
                        <div className="font-medium">{job.display_name || job.student_name || <span className="text-muted-foreground italic">Unknown Student</span>}</div>
                        {job.student_roll && !job.display_name?.includes(job.student_roll) && (
                          <div className="text-xs text-muted-foreground">{job.student_roll}</div>
                        )}
                      </td>
                      <td className="px-3 py-2.5">
                        <span className="text-xs">{job.exam_name || "—"}</span>
                      </td>
                      <td className="px-3 py-2.5 max-w-[150px]">
                        <span className="text-xs text-muted-foreground truncate block" title={job.original_filename || ""}>
                          {job.display_name || job.original_filename || "—"}
                        </span>
                      </td>
                      <td className="px-3 py-2.5">
                        <StatusBadge value={job.status} />
                      </td>
                      <td className="px-3 py-2.5 text-xs">
                        {job.total_marks != null && job.max_marks != null
                          ? <span>{job.total_marks}/{job.max_marks}</span>
                          : <span className="text-muted-foreground">—</span>}
                      </td>
                      <td className="px-3 py-2.5">
                        <GradeBadge grade={job.grade} pct={job.percentage} />
                      </td>
                      <td className="px-3 py-2.5 text-xs text-muted-foreground whitespace-nowrap">
                        {new Date(job.created_at).toLocaleDateString()}
                      </td>
                      <td className="px-3 py-2.5">
                        <div className="flex items-center gap-1" onClick={(e) => e.stopPropagation()}>
                          <Button asChild size="icon" variant="ghost" className="h-7 w-7">
                            <Link href={`/evaluations/${job.id}`}>
                              <PlayCircle className="h-3.5 w-3.5" />
                            </Link>
                          </Button>
                          <button
                            type="button"
                            className="h-7 w-7 flex items-center justify-center rounded hover:bg-destructive/10 hover:text-destructive transition-colors"
                            onClick={() => {
                              if (confirm("Delete this evaluation job?")) deleteMutation.mutate(job.id);
                            }}
                            disabled={deleteMutation.isPending}
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {/* Pagination */}
            {(data?.pages ?? 1) > 1 && (
              <div className="flex items-center justify-between text-xs text-muted-foreground">
                <span>Page {page} of {data?.pages} · {data?.total} total</span>
                <div className="flex gap-1">
                  <Button size="sm" variant="outline" disabled={page <= 1} onClick={() => setPage(p => p - 1)}>Prev</Button>
                  <Button size="sm" variant="outline" disabled={page >= (data?.pages ?? 1)} onClick={() => setPage(p => p + 1)}>Next</Button>
                </div>
              </div>
            )}
          </>
        )}
      </div>
    </DashboardLayout>
  );
}

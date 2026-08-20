"use client";

import { useState } from "react";
import Link from "next/link";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import {
  BookOpen, Plus, Trash2, Edit3, Upload, Eye,
  Search, Filter, Calendar, Hash, Award,
} from "lucide-react";
import { examApi } from "@/lib/api";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { formatDate } from "@/lib/utils";
import type { ExamListItem, ExamStatus } from "@/lib/types";

// ─── Status helpers ───────────────────────────────────────────────────────────

function StatusBadge({ status, hasKey }: { status: ExamStatus; hasKey: boolean }) {
  if (status === "archived") {
    return <Badge variant="outline" className="text-muted-foreground">Archived</Badge>;
  }
  if (status === "ready") {
    return <Badge className="bg-green-500/10 text-green-700 border-green-300">Ready for AI</Badge>;
  }
  if (hasKey) {
    return <Badge className="bg-blue-500/10 text-blue-700 border-blue-200">Answer Key Uploaded</Badge>;
  }
  return <Badge className="bg-amber-500/10 text-amber-600 border-amber-200">Pending Setup</Badge>;
}

// ─── Exam card ────────────────────────────────────────────────────────────────

function ExamCard({
  exam,
  onDelete,
  deleting,
}: {
  exam: ExamListItem;
  onDelete: (id: string) => void;
  deleting: boolean;
}) {
  return (
    <Card className="group hover:shadow-md transition-all duration-200 border hover:border-primary/20">
      <CardContent className="p-5">
        {/* Header row */}
        <div className="flex items-start justify-between gap-3 mb-3">
          <div className="min-w-0 flex-1">
            <h3 className="font-semibold text-base truncate" title={exam.exam_name}>
              {exam.exam_name}
            </h3>
            <p className="text-sm text-muted-foreground mt-0.5 truncate">
              {exam.subject} · {exam.class_name}
            </p>
          </div>
          <StatusBadge status={exam.status} hasKey={exam.has_answer_key} />
        </div>

        {/* Metadata chips */}
        <div className="flex flex-wrap gap-3 text-xs text-muted-foreground mb-4">
          <span className="flex items-center gap-1">
            <Award className="h-3 w-3" />
            {exam.total_marks} marks
          </span>
          <span className="flex items-center gap-1">
            <Hash className="h-3 w-3" />
            {exam.question_count} question{exam.question_count !== 1 ? "s" : ""}
          </span>
          <span className="flex items-center gap-1">
            <Calendar className="h-3 w-3" />
            {exam.academic_year || "—"}
          </span>
          <span className="flex items-center gap-1">
            <BookOpen className="h-3 w-3" />
            {formatDate(exam.created_at)}
          </span>
        </div>

        {/* Actions */}
        <div className="flex items-center gap-2 pt-3 border-t">
          <Button asChild size="sm" variant="outline" className="flex-1 text-xs h-8">
            <Link href={`/exams/${exam.id}`}>
              <Eye className="h-3.5 w-3.5 mr-1.5" />
              {exam.has_answer_key ? "View / Edit" : "Setup"}
            </Link>
          </Button>
          <Button
            size="sm"
            variant="ghost"
            className="h-8 w-8 p-0 text-destructive hover:bg-destructive/10 hover:text-destructive opacity-0 group-hover:opacity-100 transition-opacity"
            disabled={deleting}
            onClick={() => {
              if (confirm(`Delete exam "${exam.exam_name}"? This cannot be undone.`)) {
                onDelete(exam.id);
              }
            }}
            title="Delete exam"
          >
            <Trash2 className="h-3.5 w-3.5" />
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}

// ─── Page ─────────────────────────────────────────────────────────────────────

export default function ExamsPage() {
  const qc = useQueryClient();
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState<string>("all");

  const { data, isLoading, isError } = useQuery({
    queryKey: ["exams"],
    queryFn: () => examApi.list({ page_size: 100 }).then((r) => r.data),
    staleTime: 30_000,
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) => examApi.delete(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["exams"] }),
  });

  const exams = data?.exams ?? [];

  const filtered = exams.filter((e) => {
    const matchSearch =
      !search ||
      e.exam_name.toLowerCase().includes(search.toLowerCase()) ||
      e.subject.toLowerCase().includes(search.toLowerCase()) ||
      e.class_name.toLowerCase().includes(search.toLowerCase());
    const matchStatus =
      statusFilter === "all" ||
      (statusFilter === "pending" && !e.has_answer_key && e.status !== "archived") ||
      (statusFilter === "active" && e.has_answer_key && e.status !== "archived" && e.status !== "ready") ||
      (statusFilter === "ready"  && e.status === "ready") ||
      (statusFilter === "archived" && e.status === "archived");
    return matchSearch && matchStatus;
  });

  return (
    <DashboardLayout title="Exam Management">
      <div className="space-y-6">
        {/* Header */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div>
            <h2 className="text-2xl font-bold">Exams</h2>
            <p className="text-muted-foreground text-sm mt-0.5">
              Create and manage exams with answer keys and question marking schemes.
            </p>
          </div>
          <Button asChild className="shrink-0">
            <Link href="/exams/new">
              <Plus className="h-4 w-4 mr-2" />
              Create New Exam
            </Link>
          </Button>
        </div>

        {/* Filters */}
        <div className="flex flex-col sm:flex-row gap-3">
          <div className="relative flex-1 max-w-sm">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
            <Input
              placeholder="Search exams…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="pl-9 h-9"
            />
          </div>
          <div className="flex gap-1.5 flex-wrap">
            {([
              { key: "all", label: "All" },
              { key: "pending", label: "Pending" },
              { key: "active",  label: "Active" },
              { key: "ready",   label: "Ready for AI" },
              { key: "archived",label: "Archived" },
            ] as const).map((s) => (
              <Button
                key={s.key}
                size="sm"
                variant={statusFilter === s.key ? "default" : "outline"}
                className="h-9 text-xs"
                onClick={() => setStatusFilter(s.key)}
              >
                {s.label}
              </Button>
            ))}
          </div>
        </div>

        {/* Content */}
        {isLoading && (
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
            {Array.from({ length: 6 }).map((_, i) => (
              <div key={i} className="h-44 rounded-xl bg-muted animate-pulse" />
            ))}
          </div>
        )}

        {isError && (
          <div className="text-center py-16 text-muted-foreground">
            <BookOpen className="h-10 w-10 mx-auto mb-3 opacity-30" />
            <p className="font-medium">Failed to load exams.</p>
            <p className="text-sm mt-1">Please refresh the page and try again.</p>
          </div>
        )}

        {!isLoading && !isError && filtered.length === 0 && (
          <div className="text-center py-20">
            <div className="h-16 w-16 rounded-2xl bg-muted flex items-center justify-center mx-auto mb-4">
              <BookOpen className="h-7 w-7 text-muted-foreground" />
            </div>
            <h3 className="font-semibold text-lg mb-1">
              {search || statusFilter !== "all" ? "No exams match your filters" : "No exams yet"}
            </h3>
            <p className="text-muted-foreground text-sm mb-6">
              {search || statusFilter !== "all"
                ? "Try adjusting your search or filters."
                : "Create your first exam to get started."}
            </p>
            {!search && statusFilter === "all" && (
              <Button asChild>
                <Link href="/exams/new">
                  <Plus className="h-4 w-4 mr-2" />
                  Create New Exam
                </Link>
              </Button>
            )}
          </div>
        )}

        {!isLoading && filtered.length > 0 && (
          <>
            <p className="text-xs text-muted-foreground">
              Showing {filtered.length} of {exams.length} exam{exams.length !== 1 ? "s" : ""}
            </p>
            <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
              {filtered.map((exam) => (
                <ExamCard
                  key={exam.id}
                  exam={exam}
                  onDelete={(id) => deleteMutation.mutate(id)}
                  deleting={deleteMutation.isPending && deleteMutation.variables === exam.id}
                />
              ))}
            </div>
          </>
        )}
      </div>
    </DashboardLayout>
  );
}

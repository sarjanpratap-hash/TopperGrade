"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { Wand2, Plus, Loader2, FileText, ChevronRight } from "lucide-react";
import { paperGeneratorApi } from "@/lib/api";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";

export default function PapersListPage() {
  const { data, isLoading } = useQuery({
    queryKey: ["generated-papers"],
    queryFn: () => paperGeneratorApi.list().then((r) => r.data),
  });

  const papers = data?.papers ?? [];

  return (
    <DashboardLayout title="AI Exam Paper Generator" fullWidth>
      <div className="max-w-5xl mx-auto space-y-6">
        <div className="flex items-start justify-between gap-4 flex-wrap">
          <div>
            <h1 className="text-2xl font-bold flex items-center gap-2">
              <Wand2 className="h-7 w-7 text-primary" />
              AI Exam Paper Generator
            </h1>
            <p className="text-sm text-muted-foreground mt-1">
              Create original exam papers from your latest syllabus with optional pattern learning from previous years.
            </p>
          </div>
          <Button asChild variant="gradient">
            <Link href="/papers/new">
              <Plus className="h-4 w-4 mr-2" />
              New Paper
            </Link>
          </Button>
        </div>

        {isLoading ? (
          <div className="flex justify-center py-16">
            <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
          </div>
        ) : papers.length === 0 ? (
          <Card>
            <CardContent className="py-16 text-center">
              <Wand2 className="h-12 w-12 mx-auto text-muted-foreground/30 mb-4" />
              <p className="font-medium">No papers yet</p>
              <p className="text-sm text-muted-foreground mt-1 mb-4">
                Start the wizard to generate your first original exam paper.
              </p>
              <Button asChild>
                <Link href="/papers/new">Create Paper</Link>
              </Button>
            </CardContent>
          </Card>
        ) : (
          <div className="space-y-2">
            {papers.map((p) => (
              <Link
                key={p.id}
                href={`/papers/${p.id}`}
                className="flex items-center gap-3 p-4 rounded-xl border bg-card hover:border-primary/40 hover:bg-muted/20 transition-all"
              >
                <div className="h-10 w-10 rounded-lg bg-primary/10 flex items-center justify-center shrink-0">
                  <FileText className="h-5 w-5 text-primary" />
                </div>
                <div className="flex-1 min-w-0">
                  <p className="font-medium truncate">{p.exam_name}</p>
                  <p className="text-xs text-muted-foreground">
                    {p.subject} · {p.class_name} · {p.exam_type} · {p.question_count} Qs · {p.max_marks} marks
                  </p>
                </div>
                <Badge variant="outline" className="text-[10px] shrink-0">{p.status}</Badge>
                {p.quality_score != null && (
                  <span className="text-xs text-muted-foreground shrink-0">Q: {p.quality_score}</span>
                )}
                <ChevronRight className="h-4 w-4 text-muted-foreground shrink-0" />
              </Link>
            ))}
          </div>
        )}
      </div>
    </DashboardLayout>
  );
}

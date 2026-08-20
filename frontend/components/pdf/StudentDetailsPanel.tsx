"use client";

import { FileText, User, BookOpen, Calendar, ScanLine, Sparkles } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { SheetEvaluationDetail } from "@/lib/types";
import { formatDate, getGradeBg, getStatusColor } from "@/lib/utils";

interface StudentDetailsPanelProps {
  detail: SheetEvaluationDetail;
}

function DetailRow({
  icon: Icon,
  label,
  children,
}: {
  icon: React.ElementType;
  label: string;
  children: React.ReactNode;
}) {
  return (
    <div className="flex gap-3 py-3 border-b last:border-0">
      <div className="mt-0.5 flex h-8 w-8 flex-shrink-0 items-center justify-center rounded-lg bg-muted">
        <Icon className="h-4 w-4 text-muted-foreground" />
      </div>
      <div className="min-w-0 flex-1">
        <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
          {label}
        </p>
        <div className="mt-1 text-sm font-medium break-words">{children}</div>
      </div>
    </div>
  );
}

export function StudentDetailsPanel({ detail }: StudentDetailsPanelProps) {
  return (
    <Card className="h-full border shadow-sm">
      <CardHeader className="pb-3">
        <CardTitle className="text-base">Student Details</CardTitle>
      </CardHeader>
      <CardContent className="pt-0">
        <DetailRow icon={User} label="Student">
          {detail.student_name ?? "—"}
          {detail.roll_number && (
            <span className="block text-xs font-normal text-muted-foreground mt-0.5">
              Roll No. {detail.roll_number}
            </span>
          )}
          {detail.class_name && (
            <span className="block text-xs font-normal text-muted-foreground">
              Class {detail.class_name}
            </span>
          )}
        </DetailRow>

        <DetailRow icon={BookOpen} label="Subject">
          {detail.subject || "—"}
        </DetailRow>

        <DetailRow icon={FileText} label="File">
          <span className="break-all">{detail.display_name || detail.original_filename}</span>
        </DetailRow>

        <DetailRow icon={Calendar} label="Upload Date">
          {formatDate(detail.uploaded_at)}
        </DetailRow>

        <DetailRow icon={ScanLine} label="OCR Status">
          <Badge className={getStatusColor(detail.ocr_status)}>
            {detail.ocr_status.replace(/_/g, " ")}
          </Badge>
        </DetailRow>

        <DetailRow icon={Sparkles} label="AI Status">
          <Badge className={getStatusColor(detail.grading_status)}>
            {detail.grading_status.replace(/_/g, " ")}
          </Badge>
        </DetailRow>

        {detail.grade && (
          <div className="mt-4 rounded-lg border bg-muted/30 p-4">
            <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
              Score
            </p>
            <div className="mt-2 flex flex-wrap items-center gap-3">
              <span className="text-2xl font-bold tabular-nums">
                {detail.marks}/{detail.max_marks}
              </span>
              {detail.percentage != null && (
                <span className="text-sm text-muted-foreground">
                  {detail.percentage.toFixed(1)}%
                </span>
              )}
              <Badge className={getGradeBg(detail.grade)}>{detail.grade}</Badge>
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

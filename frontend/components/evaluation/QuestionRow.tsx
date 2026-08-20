"use client";

import { memo, useCallback } from "react";
import { Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";
import type { QuestionDraft } from "./EvaluationPanel";
import type { QuestionStatus } from "@/lib/types";

interface QuestionRowProps {
  question:  QuestionDraft;
  index:     number;
  onChange:  (i: number, f: keyof QuestionDraft, v: string | number | QuestionStatus) => void;
  onRemove:  (i: number) => void;
  canRemove: boolean;
}

const STATUS_OPTIONS: { value: QuestionStatus; label: string; color: string }[] = [
  { value: "correct",   label: "Correct",   color: "bg-emerald-100 text-emerald-700 border-emerald-300 dark:bg-emerald-900/30 dark:text-emerald-400 dark:border-emerald-700" },
  { value: "partial",   label: "Partial",   color: "bg-yellow-100  text-yellow-700  border-yellow-300  dark:bg-yellow-900/30  dark:text-yellow-400  dark:border-yellow-700" },
  { value: "incorrect", label: "Incorrect", color: "bg-red-100     text-red-700     border-red-300     dark:bg-red-900/30     dark:text-red-400     dark:border-red-700" },
];

export const QuestionRow = memo(function QuestionRow({
  question, index, onChange, onRemove, canRemove,
}: QuestionRowProps) {
  const awd    = parseFloat(String(question.awarded))   || 0;
  const maxM   = parseFloat(String(question.max_marks)) || 0;
  const over   = maxM > 0 && awd > maxM;
  const pct    = maxM > 0 ? Math.round((awd / maxM) * 100) : 0;

  const on = useCallback(
    (field: keyof QuestionDraft) =>
      (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => {
        const raw = e.target.value;
        if (field === "max_marks" || field === "awarded") {
          onChange(index, field, raw === "" ? "" : parseFloat(raw) || 0);
        } else {
          onChange(index, field, raw);
        }
      },
    [index, onChange],
  );

  return (
    <div className="rounded-lg border bg-card p-4 space-y-3 transition-shadow hover:shadow-sm">

      {/* ── Header ─────────────────────────────────────────────────────── */}
      <div className="flex items-center justify-between gap-2">
        <span className="text-sm font-semibold">Question {question.number}</span>
        {canRemove && (
          <Button type="button" variant="ghost" size="sm"
            className="h-7 w-7 p-0 text-muted-foreground hover:text-destructive"
            onClick={() => onRemove(index)}
            aria-label={`Remove question ${question.number}`}>
            <Trash2 className="h-3.5 w-3.5" />
          </Button>
        )}
      </div>

      {/* ── Marks ──────────────────────────────────────────────────────── */}
      <div className="grid grid-cols-2 gap-3">
        <div className="space-y-1">
          <label className="text-xs font-medium text-muted-foreground uppercase tracking-wide">
            Max Marks
          </label>
          <Input type="number" min={0} step={0.5}
            value={question.max_marks} onChange={on("max_marks")}
            className="h-8 text-sm" placeholder="0" />
        </div>
        <div className="space-y-1">
          <label className="text-xs font-medium text-muted-foreground uppercase tracking-wide">
            Obtained
          </label>
          <Input type="number" min={0} step={0.5}
            value={question.awarded} onChange={on("awarded")}
            className={cn("h-8 text-sm", over && "border-destructive focus-visible:ring-destructive")}
            placeholder="0" />
        </div>
      </div>

      {/* ── Progress bar ───────────────────────────────────────────────── */}
      {maxM > 0 && (
        <div className="space-y-0.5">
          <div className="h-1.5 rounded-full bg-muted overflow-hidden">
            <div
              className={cn("h-full rounded-full transition-all duration-300",
                over ? "bg-destructive"
                  : pct >= 80 ? "bg-emerald-500"
                    : pct >= 50 ? "bg-yellow-400"
                      : "bg-orange-400")}
              style={{ width: `${Math.min(over ? 100 : pct, 100)}%` }}
            />
          </div>
          {over
            ? <p className="text-xs text-destructive">Awarded exceeds max marks</p>
            : <p className="text-xs text-muted-foreground text-right">{pct}%</p>
          }
        </div>
      )}

      {/* ── Status selector ────────────────────────────────────────────── */}
      <div className="space-y-1">
        <label className="text-xs font-medium text-muted-foreground uppercase tracking-wide">
          Question Status
        </label>
        <div className="flex gap-1.5 flex-wrap">
          {STATUS_OPTIONS.map(({ value, label, color }) => (
            <button
              key={value}
              type="button"
              onClick={() => onChange(index, "status", question.status === value ? "" : value)}
              className={cn(
                "text-xs font-medium px-2.5 py-1 rounded-full border transition-colors",
                question.status === value ? color : "bg-muted/50 text-muted-foreground border-border hover:border-muted-foreground",
              )}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {/* ── Feedback ───────────────────────────────────────────────────── */}
      <div className="space-y-1">
        <label className="text-xs font-medium text-muted-foreground uppercase tracking-wide">
          Feedback (shown to student)
        </label>
        <Textarea value={question.feedback} onChange={on("feedback")}
          placeholder="Write feedback for this question…"
          className="min-h-[52px] text-sm" />
      </div>

      {/* ── Teacher Notes ──────────────────────────────────────────────── */}
      <div className="space-y-1">
        <label className="text-xs font-medium text-muted-foreground uppercase tracking-wide">
          Teacher Notes (internal)
        </label>
        <Textarea value={question.teacher_notes} onChange={on("teacher_notes")}
          placeholder="Internal note — not visible to student…"
          className="min-h-[44px] text-sm bg-muted/30" />
      </div>
    </div>
  );
});

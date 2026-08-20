"use client";

import { useEffect, useState } from "react";
import { Loader2, Link2, AlertTriangle } from "lucide-react";
import { evaluationPipelineApi } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

export interface MappingBlock {
  block_id: string;
  text: string;
  page: number;
  detected_label?: string | null;
  detected_q_number?: number | null;
}

export interface MappingRow {
  question_number: number;
  answer_block_id?: string | null;
  answer_text: string;
  confidence_pct: number;
  needs_review: boolean;
  mapping_method: string;
}

interface Props {
  jobId: string;
  onApplied?: () => void;
}

export function AnswerMappingPanel({ jobId, onApplied }: Props) {
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [blocks, setBlocks] = useState<MappingBlock[]>([]);
  const [mappings, setMappings] = useState<MappingRow[]>([]);
  const [assignments, setAssignments] = useState<Record<number, string>>({});

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    evaluationPipelineApi.getMapping(jobId)
      .then((res) => {
        if (cancelled) return;
        setBlocks(res.data.blocks);
        setMappings(res.data.mappings);
        const init: Record<number, string> = {};
        res.data.mappings.forEach((m) => {
          init[m.question_number] = m.answer_block_id ?? "";
        });
        setAssignments(init);
      })
      .catch((e) => {
        if (!cancelled) setError(e instanceof Error ? e.message : "Could not load mapping.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => { cancelled = true; };
  }, [jobId]);

  const applyMapping = async () => {
    setSaving(true);
    setError("");
    try {
      await evaluationPipelineApi.updateMapping(jobId, {
        assignments: mappings.map((m) => ({
          question_number: m.question_number,
          block_id: assignments[m.question_number] || undefined,
          answer_text: !assignments[m.question_number]
            ? m.answer_text
            : blocks.find((b) => b.block_id === assignments[m.question_number])?.text,
        })),
        regrade: true,
      });
      onApplied?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Mapping update failed.");
    } finally {
      setSaving(false);
    }
  };

  const needsReview = mappings.some((m) => m.needs_review || m.confidence_pct < 80);

  if (loading) {
    return (
      <Card>
        <CardContent className="py-8 flex justify-center">
          <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
        </CardContent>
      </Card>
    );
  }

  if (!mappings.length && !blocks.length) {
    return null;
  }

  return (
    <Card className={cn(needsReview && "border-amber-300 bg-amber-50/30 dark:bg-amber-950/10")}>
      <CardHeader className="pb-3">
        <div className="flex items-center justify-between gap-2">
          <CardTitle className="text-sm flex items-center gap-2">
            <Link2 className="h-4 w-4" />
            Answer Mapping
          </CardTitle>
          {needsReview && (
            <Badge variant="outline" className="text-amber-700 border-amber-300 text-[10px]">
              <AlertTriangle className="h-3 w-3 mr-1" />
              Review required
            </Badge>
          )}
        </div>
        <p className="text-xs text-muted-foreground">
          Reassign OCR answer blocks to questions when mapping confidence is below 80%.
        </p>
      </CardHeader>
      <CardContent className="space-y-3">
        {error && (
          <p className="text-xs text-destructive bg-destructive/10 rounded-lg px-3 py-2">{error}</p>
        )}

        <div className="space-y-2 max-h-64 overflow-y-auto">
          {mappings.map((m) => (
            <div key={m.question_number} className="grid grid-cols-1 sm:grid-cols-3 gap-2 items-start rounded-lg border p-2 bg-card">
              <div>
                <p className="text-xs font-semibold">Q{m.question_number}</p>
                <p className={cn(
                  "text-[10px] mt-0.5",
                  m.confidence_pct >= 80 ? "text-emerald-600" : "text-amber-700",
                )}>
                  Mapping {m.confidence_pct}% · {m.mapping_method || "auto"}
                </p>
              </div>
              <div className="sm:col-span-2">
                <select
                  className="w-full h-8 rounded-md border bg-background px-2 text-xs"
                  value={assignments[m.question_number] ?? ""}
                  onChange={(e) => setAssignments((prev) => ({
                    ...prev,
                    [m.question_number]: e.target.value,
                  }))}
                >
                  <option value="">— Unassigned —</option>
                  {blocks.map((b) => (
                    <option key={b.block_id} value={b.block_id}>
                      {b.block_id} (p.{b.page}): {b.text.slice(0, 60)}
                      {b.text.length > 60 ? "…" : ""}
                    </option>
                  ))}
                </select>
              </div>
            </div>
          ))}
        </div>

        <Button
          size="sm"
          variant="gradient"
          className="w-full sm:w-auto"
          disabled={saving}
          onClick={() => void applyMapping()}
        >
          {saving && <Loader2 className="h-3.5 w-3.5 mr-1 animate-spin" />}
          Apply mapping &amp; re-grade
        </Button>
      </CardContent>
    </Card>
  );
}

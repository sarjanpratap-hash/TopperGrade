"use client";

import { useEffect, useMemo, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import dynamic from "next/dynamic";
import { ArrowLeft, FileText } from "lucide-react";
import Link from "next/link";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { EvaluationPanel } from "@/components/evaluation/EvaluationPanel";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { fetchAuthenticatedFile, manualEvaluationApi, teacherApi } from "@/lib/api";
import type { ManualEvaluation, SheetEvaluationDetail } from "@/lib/types";

const PdfViewer = dynamic(() => import("@/components/pdf/PdfViewer"), {
  ssr: false,
  loading: () => (
    <div className="flex min-h-[420px] items-center justify-center rounded-xl border bg-muted/20">
      <div className="h-8 w-8 rounded-full border-2 border-primary border-t-transparent animate-spin" />
    </div>
  ),
});

export default function EvaluationPage() {
  const params  = useParams<{ id: string }>();
  const router  = useRouter();
  const sheetId = params.id;

  const [fileUrl,     setFileUrl]     = useState<string | null>(null);
  const [fileData,    setFileData]    = useState<ArrayBuffer | null>(null);
  const [fileError,   setFileError]   = useState<string | null>(null);
  const [fileLoading, setFileLoading] = useState(false);

  // ── Load sheet metadata ───────────────────────────────────────────────────
  const {
    data:      detail,
    isLoading: detailLoading,
    error:     detailError,
  } = useQuery({
    queryKey: ["sheet-evaluation", sheetId],
    queryFn: async () => {
      const { data } = await teacherApi.getSheet(sheetId);
      return data as SheetEvaluationDetail;
    },
    enabled: Boolean(sheetId),
    retry: 1,
  });

  // ── Subscribe to saved evaluation (same key as EvaluationPanel) ──────────
  // Reads from the React Query cache populated by EvaluationPanel on save.
  // No extra network request — the cache is warm once the panel loads.
  const { data: savedEval } = useQuery<ManualEvaluation | null>({
    queryKey: ["manual-evaluation", sheetId],
    queryFn: async () => {
      try {
        const { data } = await manualEvaluationApi.getBySheet(sheetId);
        return data;
      } catch (err: unknown) {
        if ((err as { response?: { status?: number } }).response?.status === 404) return null;
        throw err;
      }
    },
    enabled: Boolean(sheetId),
    retry: false,
    staleTime: 60_000,
  });

  // Page title: prefer saved student name over the raw uploaded filename
  const pageTitle = useMemo(() => {
    const name = savedEval?.student_name?.trim();
    const exam = savedEval?.exam_name?.trim();
    if (name) return exam ? `${name} — ${exam}` : name;
    if (detail?.display_name) return detail.display_name;
    return detail?.original_filename ?? "Answer Sheet Evaluation";
  }, [savedEval, detail]);

  // ── Load PDF bytes ────────────────────────────────────────────────────────
  useEffect(() => {
    if (!sheetId || !detail) return;

    let revoked   = false;
    let objectUrl: string | null = null;

    async function loadFile() {
      setFileLoading(true);
      setFileError(null);
      setFileUrl(null);
      setFileData(null);

      try {
        const { blob, arrayBuffer } = await fetchAuthenticatedFile(sheetId);
        objectUrl = URL.createObjectURL(blob);

        if (!revoked) {
          setFileData(arrayBuffer);
          setFileUrl(objectUrl);
        }
      } catch (err) {
        if (!revoked) {
          const msg = err instanceof Error ? err.message : "Failed to load answer sheet file.";
          setFileError(msg);
        }
      } finally {
        if (!revoked) setFileLoading(false);
      }
    }

    void loadFile();

    return () => {
      revoked = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [sheetId, detail]);

  // ── Error handling ────────────────────────────────────────────────────────
  const metaError = useMemo(() => {
    if (!detailError) return null;
    const err = detailError as { response?: { data?: { detail?: string } }; message?: string };
    return err.response?.data?.detail ?? err.message ?? "Failed to load sheet details.";
  }, [detailError]);

  const viewerError = fileError ?? (metaError && !detailLoading ? metaError : null);

  return (
    <DashboardLayout title="Evaluation" fullWidth>
      <div className="space-y-4">

        {/* ── Header ──────────────────────────────────────────────────────── */}
        <div className="flex flex-wrap items-center gap-3">
          <Button variant="ghost" size="sm" className="gap-1.5" onClick={() => router.back()}>
            <ArrowLeft className="h-4 w-4" />
            Back
          </Button>
          <div className="min-w-0 flex-1">
            <h2 className="truncate text-lg font-semibold">{pageTitle}</h2>
            {(savedEval?.roll_number || detail?.subject) && (
              <p className="text-sm text-muted-foreground">
                {savedEval?.roll_number && (
                  <span className="mr-2">Roll: {savedEval.roll_number}</span>
                )}
                {savedEval?.subject ?? detail?.subject}
              </p>
            )}
          </div>
          <Link href="/results">
            <Button variant="outline" size="sm">All Results</Button>
          </Link>
        </div>

        {/* ── Network / meta error banner ──────────────────────────────────── */}
        {metaError && !detailLoading && (
          <Card className="border-destructive/50">
            <CardContent className="flex items-center gap-3 py-4">
              <FileText className="h-5 w-5 text-destructive flex-shrink-0" />
              <p className="text-sm text-destructive">{metaError}</p>
            </CardContent>
          </Card>
        )}

        {/* ── Main layout: PDF (65%) | Panel (35%) ────────────────────────── */}
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,65fr)_minmax(0,35fr)] lg:items-start">

          {/* PDF Viewer */}
          <Card className="overflow-hidden">
            <CardHeader className="border-b py-3">
              <CardTitle className="text-base">PDF Viewer</CardTitle>
            </CardHeader>
            <CardContent className="p-4">
              <PdfViewer
                fileUrl={fileUrl}
                fileData={fileData}
                isPdf={detail?.is_pdf ?? true}
                loading={fileLoading}
                error={viewerError}
              />
            </CardContent>
          </Card>

          {/* Evaluation Panel */}
          <div className="lg:sticky lg:top-4 max-h-[calc(100vh-5rem)] overflow-y-auto">
            {detail ? (
              <EvaluationPanel sheetId={sheetId} detail={detail} />
            ) : (
              <Card>
                <CardContent className="flex min-h-[280px] items-center justify-center">
                  {detailLoading ? (
                    <div className="h-7 w-7 rounded-full border-2 border-primary border-t-transparent animate-spin" />
                  ) : (
                    <p className="text-sm text-muted-foreground">No details available.</p>
                  )}
                </CardContent>
              </Card>
            )}
          </div>

        </div>
      </div>
    </DashboardLayout>
  );
}

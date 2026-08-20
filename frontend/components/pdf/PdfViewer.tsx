"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { AlertCircle, FileImage, Loader2 } from "lucide-react";
import { cn } from "@/lib/utils";
import { getPdfJs } from "@/lib/pdfjs-client";
import type { PdfDocument, PdfRenderTask } from "@/lib/pdfjs-types";
import { PdfToolbar } from "./PdfToolbar";

const MIN_SCALE = 0.5;
const MAX_SCALE = 3;
const SCALE_STEP = 0.25;

interface PdfViewerProps {
  /** Object URL for image preview */
  fileUrl?: string | null;
  /** Raw bytes for PDF.js (preferred over blob URL) */
  fileData: ArrayBuffer | null;
  isPdf?: boolean;
  /** True while the authenticated file fetch is in progress */
  loading?: boolean;
  error?: string | null;
  className?: string;
  /**
   * When set, the viewer will jump to this page number (1-based).
   * Changing this prop navigates the viewer without the user pressing buttons.
   */
  activePage?: number;
  /** Called whenever the viewer's current page changes (user nav or activePage jump). */
  onPageChange?: (page: number, numPages: number) => void;
}

export default function PdfViewer({
  fileUrl = null,
  fileData,
  isPdf = true,
  loading = false,
  error = null,
  className,
  activePage,
  onPageChange,
}: PdfViewerProps) {
  const canvasRef    = useRef<HTMLCanvasElement>(null);
  const containerRef = useRef<HTMLDivElement>(null);
  const docRef       = useRef<PdfDocument | null>(null);
  const renderTaskRef = useRef<PdfRenderTask | null>(null);

  const [mounted,       setMounted]       = useState(false);
  const [numPages,      setNumPages]      = useState(0);
  const [pageNumber,    setPageNumber]    = useState(1);
  const [scale,         setScale]         = useState(1);
  const [fitScale,      setFitScale]      = useState<number | null>(null);
  const [pdfError,      setPdfError]      = useState<string | null>(null);
  const [docReady,      setDocReady]      = useState(false);
  const [pageRendering, setPageRendering] = useState(false);

  useEffect(() => { setMounted(true); }, []);

  // ── Load PDF document ───────────────────────────────────────────────────────
  useEffect(() => {
    if (!mounted || !isPdf || !fileData || loading) return;

    let cancelled = false;

    async function loadDocument() {
      setPdfError(null);
      setDocReady(false);
      setPageNumber(1);
      setNumPages(0);
      setFitScale(null);

      try {
        renderTaskRef.current?.cancel();
        if (docRef.current) {
          await docRef.current.destroy();
          docRef.current = null;
        }

        const pdfjs = await getPdfJs();
        const data  = new Uint8Array(fileData as ArrayBuffer);
        const task  = pdfjs.getDocument({ data });
        const doc   = await task.promise;

        if (cancelled) { await doc.destroy(); return; }

        docRef.current = doc;
        setNumPages(doc.numPages);
        setDocReady(true);
      } catch (err) {
        if (!cancelled) {
          setPdfError(err instanceof Error ? err.message : "Failed to load PDF.");
          setDocReady(false);
        }
      }
    }

    void loadDocument();

    return () => {
      cancelled = true;
      renderTaskRef.current?.cancel();
      renderTaskRef.current = null;
      if (docRef.current) { void docRef.current.destroy(); docRef.current = null; }
      setDocReady(false);
    };
  }, [mounted, isPdf, fileData, loading]);

  // ── External page jump (activePage prop) ────────────────────────────────────
  useEffect(() => {
    if (activePage !== undefined && activePage >= 1 && numPages > 0) {
      const target = Math.min(activePage, numPages);
      setPageNumber(target);
    }
  }, [activePage, numPages]);

  // ── Compute fit-width scale after first render ───────────────────────────────
  const computeFitWidth = useCallback(async (page: number) => {
    if (!docRef.current || !containerRef.current) return;
    try {
      const pdfPage   = await docRef.current.getPage(page);
      const naturalVp = pdfPage.getViewport({ scale: 1 });
      const available = containerRef.current.clientWidth - 32; // subtract padding
      const computed  = Math.max(MIN_SCALE, Math.min(MAX_SCALE, available / naturalVp.width));
      setFitScale(computed);
    } catch {/* ignore */}
  }, []);

  // ── Render current page ─────────────────────────────────────────────────────
  useEffect(() => {
    if (!mounted || !isPdf || !fileData || loading || !docReady || numPages === 0) return;

    let cancelled = false;

    async function renderPage() {
      const canvas = canvasRef.current;
      const doc    = docRef.current;
      if (!canvas || !doc) return;

      setPageRendering(true);

      try {
        renderTaskRef.current?.cancel();

        const page     = await doc.getPage(pageNumber);
        if (cancelled) return;

        // Compute fit-width on first render of this document
        if (fitScale === null) await computeFitWidth(pageNumber);

        const effectiveScale = fitScale ?? scale;
        const viewport = page.getViewport({ scale: effectiveScale });
        const context  = canvas.getContext("2d");
        if (!context) throw new Error("Canvas 2D context unavailable.");

        canvas.width  = viewport.width;
        canvas.height = viewport.height;

        const task = page.render({ canvasContext: context, viewport, canvas });
        renderTaskRef.current = task;
        await task.promise;

        if (!cancelled) {
          setPageRendering(false);
          onPageChange?.(pageNumber, numPages);
        }
      } catch (err) {
        if (cancelled) return;
        const msg = err instanceof Error ? err.message : "Render failed.";
        if (!msg.toLowerCase().includes("cancel")) setPdfError(msg);
        setPageRendering(false);
      }
    }

    const frame = requestAnimationFrame(() => { void renderPage(); });

    return () => {
      cancelled = true;
      cancelAnimationFrame(frame);
      renderTaskRef.current?.cancel();
      renderTaskRef.current = null;
      setPageRendering(false);
    };
  }, [mounted, isPdf, fileData, loading, docReady, numPages, pageNumber, scale, fitScale, computeFitWidth, onPageChange]);

  // ── Controls ─────────────────────────────────────────────────────────────────
  const handlePrev   = useCallback(() => setPageNumber((p) => Math.max(1, p - 1)), []);
  const handleNext   = useCallback(() => setPageNumber((p) => Math.min(numPages, p + 1)), [numPages]);
  const handleZoomIn = useCallback(() => {
    setFitScale(null);
    setScale((s) => Math.min(MAX_SCALE, +(s + SCALE_STEP).toFixed(2)));
  }, []);
  const handleZoomOut = useCallback(() => {
    setFitScale(null);
    setScale((s) => Math.max(MIN_SCALE, +(s - SCALE_STEP).toFixed(2)));
  }, []);
  const handleFitWidth = useCallback(() => {
    // Re-trigger fit-width calculation on next render
    setFitScale(null);
    void computeFitWidth(pageNumber);
  }, [computeFitWidth, pageNumber]);

  const waitingForFile = loading || (isPdf ? !fileData && !error : !fileUrl && !error);
  const waitingForPdf  = isPdf && (waitingForFile || (fileData !== null && !docReady && !pdfError));
  const showSpinner    = !mounted || waitingForPdf || pageRendering;
  const displayError   = error || pdfError;
  const effectiveScale = fitScale ?? scale;

  if (!mounted) {
    return (
      <div className={cn("flex min-h-[420px] items-center justify-center rounded-xl border bg-muted/20", className)}>
        <Loader2 className="h-8 w-8 animate-spin text-primary" />
      </div>
    );
  }

  return (
    <div className={cn("flex h-full min-h-[420px] flex-col gap-3", className)}>
      {isPdf && fileData && docReady && !displayError && (
        <PdfToolbar
          pageNumber={pageNumber}
          numPages={numPages}
          scale={effectiveScale}
          onPrev={handlePrev}
          onNext={handleNext}
          onZoomIn={handleZoomIn}
          onZoomOut={handleZoomOut}
          onFitWidth={handleFitWidth}
        />
      )}

      <div
        ref={containerRef}
        className="relative flex flex-1 items-start justify-center overflow-auto rounded-xl border bg-muted/20 p-4"
      >
        {showSpinner && !displayError && (
          <div className="absolute inset-0 z-10 flex flex-col items-center justify-center gap-3 bg-background/80 backdrop-blur-sm">
            <Loader2 className="h-8 w-8 animate-spin text-primary" />
            <p className="text-sm text-muted-foreground">Loading document…</p>
          </div>
        )}

        {displayError && (
          <div className="flex flex-col items-center justify-center gap-3 py-16 text-center">
            <AlertCircle className="h-10 w-10 text-destructive" />
            <p className="max-w-sm text-sm font-medium text-destructive">{displayError}</p>
            <p className="max-w-sm text-xs text-muted-foreground">
              The file may be missing, corrupted, or you may not have permission to view it.
            </p>
          </div>
        )}

        {!displayError && !loading && fileUrl && !isPdf && (
          <div className="flex w-full flex-col items-center gap-3">
            <img
              src={fileUrl}
              alt="Answer sheet preview"
              className="max-h-[70vh] w-auto max-w-full rounded-lg border object-contain shadow-sm"
              onError={() => setPdfError("Failed to load image preview.")}
            />
            <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
              <FileImage className="h-3.5 w-3.5" />
              Image preview (non-PDF upload)
            </p>
          </div>
        )}

        {!displayError && !loading && isPdf && (
          <canvas
            ref={canvasRef}
            className="max-w-full shadow-md"
            aria-label={`PDF page ${pageNumber} of ${numPages || "?"}`}
          />
        )}

        {!displayError && !loading && !fileUrl && !fileData && (
          <div className="flex flex-col items-center justify-center gap-2 py-16 text-muted-foreground">
            <FileImage className="h-10 w-10 opacity-40" />
            <p className="text-sm">No document available.</p>
          </div>
        )}
      </div>
    </div>
  );
}

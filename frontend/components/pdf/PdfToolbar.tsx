"use client";

import {
  ChevronLeft,
  ChevronRight,
  Maximize2,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

interface PdfToolbarProps {
  pageNumber: number;
  numPages: number;
  scale: number;
  onPrev: () => void;
  onNext: () => void;
  onZoomIn: () => void;
  onZoomOut: () => void;
  onFitWidth?: () => void;
  className?: string;
}

export function PdfToolbar({
  pageNumber,
  numPages,
  scale,
  onPrev,
  onNext,
  onZoomIn,
  onZoomOut,
  onFitWidth,
  className,
}: PdfToolbarProps) {
  const atFirst = pageNumber <= 1;
  const atLast  = numPages > 0 && pageNumber >= numPages;

  return (
    <div
      className={cn(
        "flex flex-wrap items-center justify-between gap-3 rounded-lg border bg-muted/40 px-3 py-2",
        className,
      )}
      role="toolbar"
      aria-label="PDF viewer controls"
    >
      {/* Zoom controls */}
      <div className="flex items-center gap-1">
        <Button
          type="button" variant="outline" size="sm"
          onClick={onZoomOut}
          disabled={scale <= 0.5}
          aria-label="Zoom out"
          className="h-8 gap-1.5"
        >
          <ZoomOut className="h-4 w-4" />
          <span className="hidden sm:inline">Out</span>
        </Button>

        <span className="min-w-[3.5rem] text-center text-xs font-medium text-muted-foreground tabular-nums">
          {Math.round(scale * 100)}%
        </span>

        <Button
          type="button" variant="outline" size="sm"
          onClick={onZoomIn}
          disabled={scale >= 3}
          aria-label="Zoom in"
          className="h-8 gap-1.5"
        >
          <ZoomIn className="h-4 w-4" />
          <span className="hidden sm:inline">In</span>
        </Button>

        {onFitWidth && (
          <Button
            type="button" variant="outline" size="sm"
            onClick={onFitWidth}
            aria-label="Fit width"
            className="h-8 gap-1.5"
            title="Fit to width"
          >
            <Maximize2 className="h-4 w-4" />
            <span className="hidden sm:inline">Fit</span>
          </Button>
        )}
      </div>

      {/* Page navigation */}
      <div className="flex items-center gap-1">
        <Button
          type="button" variant="outline" size="icon"
          onClick={onPrev}
          disabled={atFirst}
          aria-label="Previous page"
          className="h-8 w-8"
        >
          <ChevronLeft className="h-4 w-4" />
        </Button>

        <span className="min-w-[5.5rem] text-center text-sm font-medium tabular-nums">
          {numPages > 0 ? `${pageNumber} / ${numPages}` : "— / —"}
        </span>

        <Button
          type="button" variant="outline" size="icon"
          onClick={onNext}
          disabled={atLast}
          aria-label="Next page"
          className="h-8 w-8"
        >
          <ChevronRight className="h-4 w-4" />
        </Button>
      </div>
    </div>
  );
}

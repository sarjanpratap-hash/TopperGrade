/**
 * Minimal PDF.js types for runtime-loaded /public/pdf.min.mjs.
 * We intentionally avoid importing pdfjs-dist in app code (webpack bundling bug).
 */

export interface PdfViewport {
  width: number;
  height: number;
}

export interface PdfRenderTask {
  promise: Promise<void>;
  cancel: () => void;
}

export interface PdfPage {
  getViewport: (params: { scale: number }) => PdfViewport;
  render: (params: {
    canvasContext: CanvasRenderingContext2D;
    viewport: PdfViewport;
    canvas: HTMLCanvasElement;
  }) => PdfRenderTask;
}

export interface PdfDocument {
  numPages: number;
  getPage: (pageNumber: number) => Promise<PdfPage>;
  destroy: () => Promise<void>;
}

export interface PdfLoadingTask {
  promise: Promise<PdfDocument>;
  destroy: () => void;
}

export interface PdfJsLib {
  GlobalWorkerOptions: { workerSrc: string };
  version: string;
  getDocument: (
    src: string | { url: string } | { data: Uint8Array },
  ) => PdfLoadingTask;
}

declare global {
  interface Window {
    __pdfjsLib?: PdfJsLib;
  }
}

export {};

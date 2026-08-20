"use client";

import type { PdfJsLib } from "@/lib/pdfjs-types";

const PDF_MAIN = "/pdf.min.mjs";
const PDF_WORKER = "/pdf.worker.min.mjs";

let loadPromise: Promise<PdfJsLib> | null = null;

/**
 * Load Mozilla PDF.js from /public at runtime.
 *
 * Uses `webpackIgnore: true` so Next.js/webpack never wraps pdfjs-dist in
 * __webpack_require__ — that wrapper is what triggers:
 *   TypeError: Object.defineProperty called on non-object
 */
export async function getPdfJs(): Promise<PdfJsLib> {
  if (typeof window === "undefined") {
    throw new Error("PDF.js can only load in the browser.");
  }

  if (window.__pdfjsLib) {
    return window.__pdfjsLib;
  }

  if (!loadPromise) {
    loadPromise = (async () => {
      const mod = (await import(
        /* webpackIgnore: true */
        PDF_MAIN
      )) as PdfJsLib & { default?: PdfJsLib };

      const pdfjs: PdfJsLib = mod.default ?? mod;
      pdfjs.GlobalWorkerOptions.workerSrc = PDF_WORKER;
      window.__pdfjsLib = pdfjs;
      return pdfjs;
    })();
  }

  return loadPromise;
}

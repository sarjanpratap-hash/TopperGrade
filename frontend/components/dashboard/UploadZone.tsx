"use client";

/**
 * frontend/components/dashboard/UploadZone.tsx
 *
 * Drag-and-drop + click-to-browse file upload zone.
 *
 * Exports
 * -------
 *   <UploadZone />          — single-file upload (answer key or single sheet)
 *   <BulkUploadZone />      — multi-file upload (student answer sheets)
 *   <UploadedFilesList />   — list of queued / uploaded files with status chips
 *
 * Features
 * --------
 *   • Drag-and-drop with visual active state
 *   • Client-side MIME type + file size validation (mirrors server rules)
 *   • Per-file progress indication
 *   • Accessible: keyboard-navigable, ARIA labels, role="button"
 *   • Responsive: full-width on mobile, max-w-2xl on desktop
 *
 * No external library required — pure React + Tailwind.
 */

import React, {
  useCallback,
  useId,
  useRef,
  useState,
  DragEvent,
  ChangeEvent,
} from "react";

// ─── Types ────────────────────────────────────────────────────────────────────

export type UploadedFileStatus =
  | "queued"
  | "uploading"
  | "success"
  | "error";

export interface UploadedFile {
  id:       string;
  file:     File;
  status:   UploadedFileStatus;
  progress: number;   // 0–100
  error?:   string;
}

export interface UploadZoneProps {
  /** Label shown above the zone */
  label?: string;

  /** List of allowed MIME types (shown in the hint text) */
  accept: string[];   // e.g. ["application/pdf", "image/png", "image/jpeg"]

  /** Friendly type list shown to user */
  acceptLabel: string; // e.g. "PDF, DOCX, TXT"

  /** Max file size in bytes */
  maxSizeBytes?: number;

  /** Called with the chosen File when the user picks one */
  onFileSelected: (file: File) => void;

  /** Disable the zone (e.g. while an upload is in progress) */
  disabled?: boolean;
}

export interface BulkUploadZoneProps {
  label?:       string;
  accept:       string[];
  acceptLabel:  string;
  maxSizeBytes?: number;
  maxFiles?:    number;
  onFilesSelected: (files: File[]) => void;
  disabled?: boolean;
}

// ─── Constants ────────────────────────────────────────────────────────────────

const DEFAULT_MAX_SIZE = 50 * 1024 * 1024; // 50 MB

function formatSize(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(0)} MB`;
  return `${(bytes / 1024).toFixed(0)} KB`;
}

// ─── Validation ───────────────────────────────────────────────────────────────

function validateFile(
  file: File,
  accept: string[],
  maxSizeBytes: number
): string | null {
  if (file.size === 0) return "File is empty.";
  if (file.size > maxSizeBytes)
    return `File size (${formatSize(file.size)}) exceeds the ${formatSize(maxSizeBytes)} limit.`;
  if (accept.length && !accept.includes(file.type))
    return `Unsupported file type "${file.type}".`;
  return null;
}

// ─── UploadZone (single file) ─────────────────────────────────────────────────

export function UploadZone({
  label        = "Upload File",
  accept,
  acceptLabel,
  maxSizeBytes = DEFAULT_MAX_SIZE,
  onFileSelected,
  disabled     = false,
}: UploadZoneProps) {
  const inputId    = useId();
  const inputRef   = useRef<HTMLInputElement>(null);
  const [drag, setDrag]         = useState(false);
  const [selected, setSelected] = useState<File | null>(null);
  const [error, setError]       = useState<string | null>(null);

  const handleFile = useCallback(
    (file: File) => {
      const err = validateFile(file, accept, maxSizeBytes);
      if (err) { setError(err); return; }
      setError(null);
      setSelected(file);
      onFileSelected(file);
    },
    [accept, maxSizeBytes, onFileSelected]
  );

  const onDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setDrag(false);
    if (disabled) return;
    const file = e.dataTransfer.files[0];
    if (file) handleFile(file);
  };

  const onInputChange = (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (file) handleFile(file);
    e.target.value = "";
  };

  return (
    <div className="w-full">
      {label && (
        <label
          htmlFor={inputId}
          className="mb-1.5 block text-sm font-medium text-gray-700"
        >
          {label}
        </label>
      )}

      {/* Drop zone */}
      <div
        role="button"
        tabIndex={disabled ? -1 : 0}
        aria-label={`Upload zone — ${acceptLabel} accepted`}
        onClick={() => !disabled && inputRef.current?.click()}
        onKeyDown={(e) => {
          if (!disabled && (e.key === "Enter" || e.key === " ")) {
            inputRef.current?.click();
          }
        }}
        onDragOver={(e) => { e.preventDefault(); if (!disabled) setDrag(true); }}
        onDragLeave={() => setDrag(false)}
        onDrop={onDrop}
        className={[
          "flex cursor-pointer flex-col items-center justify-center gap-3",
          "rounded-2xl border-2 border-dashed px-6 py-10 text-center",
          "transition-colors duration-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500",
          drag
            ? "border-indigo-400 bg-indigo-50"
            : "border-gray-300 bg-gray-50 hover:border-indigo-300 hover:bg-indigo-50/40",
          disabled ? "cursor-not-allowed opacity-50" : "",
        ]
          .filter(Boolean)
          .join(" ")}
      >
        {/* Cloud upload icon */}
        <svg
          className={`h-12 w-12 ${drag ? "text-indigo-500" : "text-gray-400"}`}
          fill="none"
          viewBox="0 0 24 24"
          stroke="currentColor"
          strokeWidth={1.2}
          aria-hidden="true"
        >
          <path
            strokeLinecap="round"
            strokeLinejoin="round"
            d="M12 16v-8m0 0-3 3m3-3 3 3M6.5 19A4.5 4.5 0 0 1 5 10.5a6 6 0 0 1 11.9-1A4 4 0 0 1 17 18H6.5Z"
          />
        </svg>

        <div>
          <p className="text-sm font-medium text-gray-700">
            <span className="text-indigo-600 underline-offset-2 hover:underline">
              Click to browse
            </span>{" "}
            or drag and drop
          </p>
          <p className="mt-1 text-xs text-gray-500">
            {acceptLabel} · Max {formatSize(maxSizeBytes)}
          </p>
        </div>

        {/* Selected file chip */}
        {selected && (
          <span className="inline-flex items-center gap-1.5 rounded-full bg-indigo-100 px-3 py-1 text-xs font-medium text-indigo-700">
            <svg className="h-3.5 w-3.5" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true">
              <path fillRule="evenodd" d="M16.704 4.153a.75.75 0 0 1 .143 1.052l-8 10.5a.75.75 0 0 1-1.127.075l-4.5-4.5a.75.75 0 0 1 1.06-1.06l3.894 3.893 7.48-9.817a.75.75 0 0 1 1.05-.143Z" clipRule="evenodd" />
            </svg>
            {selected.name}
          </span>
        )}
      </div>

      {/* Error message */}
      {error && (
        <p className="mt-1.5 text-xs font-medium text-red-600" role="alert">
          {error}
        </p>
      )}

      <input
        id={inputId}
        ref={inputRef}
        type="file"
        accept={accept.join(",")}
        className="sr-only"
        onChange={onInputChange}
        disabled={disabled}
        aria-hidden="true"
      />
    </div>
  );
}

// ─── BulkUploadZone (multiple files) ─────────────────────────────────────────

export function BulkUploadZone({
  label        = "Bulk Upload Answer Sheets",
  accept,
  acceptLabel,
  maxSizeBytes = DEFAULT_MAX_SIZE,
  maxFiles     = 200,
  onFilesSelected,
  disabled     = false,
}: BulkUploadZoneProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [drag, setDrag]   = useState(false);
  const [errors, setErrors] = useState<string[]>([]);

  const handleFiles = useCallback(
    (rawFiles: File[]) => {
      const valid: File[]   = [];
      const errs:  string[] = [];

      rawFiles.slice(0, maxFiles).forEach((f) => {
        const err = validateFile(f, accept, maxSizeBytes);
        if (err) errs.push(`${f.name}: ${err}`);
        else valid.push(f);
      });

      if (rawFiles.length > maxFiles)
        errs.push(`Only the first ${maxFiles} files were accepted.`);

      setErrors(errs);
      if (valid.length) onFilesSelected(valid);
    },
    [accept, maxFiles, maxSizeBytes, onFilesSelected]
  );

  const onDrop = (e: DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setDrag(false);
    if (disabled) return;
    handleFiles(Array.from(e.dataTransfer.files));
  };

  const onInputChange = (e: ChangeEvent<HTMLInputElement>) => {
    if (e.target.files) handleFiles(Array.from(e.target.files));
    e.target.value = "";
  };

  return (
    <div className="w-full">
      {label && (
        <p className="mb-1.5 text-sm font-medium text-gray-700">{label}</p>
      )}

      <div
        role="button"
        tabIndex={disabled ? -1 : 0}
        aria-label={`Bulk upload zone — ${acceptLabel} accepted`}
        onClick={() => !disabled && inputRef.current?.click()}
        onKeyDown={(e) => {
          if (!disabled && (e.key === "Enter" || e.key === " "))
            inputRef.current?.click();
        }}
        onDragOver={(e) => { e.preventDefault(); if (!disabled) setDrag(true); }}
        onDragLeave={() => setDrag(false)}
        onDrop={onDrop}
        className={[
          "flex cursor-pointer flex-col items-center justify-center gap-3",
          "rounded-2xl border-2 border-dashed px-6 py-10 text-center",
          "transition-colors duration-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500",
          drag
            ? "border-indigo-400 bg-indigo-50"
            : "border-gray-300 bg-gray-50 hover:border-indigo-300 hover:bg-indigo-50/40",
          disabled ? "cursor-not-allowed opacity-50" : "",
        ]
          .filter(Boolean)
          .join(" ")}
      >
        <svg
          className={`h-12 w-12 ${drag ? "text-indigo-500" : "text-gray-400"}`}
          fill="none"
          viewBox="0 0 24 24"
          stroke="currentColor"
          strokeWidth={1.2}
          aria-hidden="true"
        >
          <path
            strokeLinecap="round"
            strokeLinejoin="round"
            d="M3 16.5v2.25A2.25 2.25 0 0 0 5.25 21h13.5A2.25 2.25 0 0 0 21 18.75V16.5m-13.5-9L12 3m0 0 4.5 4.5M12 3v13.5"
          />
        </svg>

        <div>
          <p className="text-sm font-medium text-gray-700">
            <span className="text-indigo-600 hover:underline underline-offset-2">
              Click to select files
            </span>{" "}
            or drag them here
          </p>
          <p className="mt-1 text-xs text-gray-500">
            {acceptLabel} · Max {formatSize(maxSizeBytes)} per file · Up to {maxFiles} files
          </p>
        </div>
      </div>

      {/* Validation errors */}
      {errors.length > 0 && (
        <ul className="mt-2 space-y-0.5" role="alert" aria-label="Upload errors">
          {errors.map((err, i) => (
            <li key={i} className="text-xs font-medium text-red-600">
              • {err}
            </li>
          ))}
        </ul>
      )}

      <input
        ref={inputRef}
        type="file"
        accept={accept.join(",")}
        multiple
        className="sr-only"
        onChange={onInputChange}
        disabled={disabled}
        aria-hidden="true"
      />
    </div>
  );
}

// ─── UploadedFilesList ────────────────────────────────────────────────────────

const STATUS_STYLES: Record<
  UploadedFileStatus,
  { chip: string; label: string }
> = {
  queued:    { chip: "bg-gray-100 text-gray-600",    label: "Queued"    },
  uploading: { chip: "bg-blue-100 text-blue-700",    label: "Uploading" },
  success:   { chip: "bg-green-100 text-green-700",  label: "Uploaded"  },
  error:     { chip: "bg-red-100 text-red-700",      label: "Failed"    },
};

interface UploadedFilesListProps {
  files: UploadedFile[];
  onRemove?: (id: string) => void;
}

export function UploadedFilesList({ files, onRemove }: UploadedFilesListProps) {
  if (!files.length) return null;

  return (
    <ul
      className="mt-4 divide-y divide-gray-100 rounded-xl border border-gray-200 bg-white shadow-sm"
      aria-label="Uploaded files"
    >
      {files.map((uf) => {
        const styles = STATUS_STYLES[uf.status];
        return (
          <li key={uf.id} className="flex items-center gap-3 px-4 py-3">
            {/* File icon */}
            <svg
              className="h-5 w-5 shrink-0 text-gray-400"
              fill="none"
              viewBox="0 0 24 24"
              stroke="currentColor"
              strokeWidth={1.5}
              aria-hidden="true"
            >
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                d="M19.5 14.25v-2.625a3.375 3.375 0 0 0-3.375-3.375h-1.5A1.125 1.125 0 0 1 13.5 7.125v-1.5a3.375 3.375 0 0 0-3.375-3.375H8.25m2.25 0H5.625c-.621 0-1.125.504-1.125 1.125v17.25c0 .621.504 1.125 1.125 1.125h12.75c.621 0 1.125-.504 1.125-1.125V11.25a9 9 0 0 0-9-9Z"
              />
            </svg>

            {/* Name + progress */}
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-medium text-gray-800">
                {uf.file.name}
              </p>
              <p className="text-xs text-gray-400">{formatSize(uf.file.size)}</p>

              {uf.status === "uploading" && (
                <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-gray-100">
                  <div
                    className="h-full rounded-full bg-indigo-500 transition-all duration-300"
                    style={{ width: `${uf.progress}%` }}
                  />
                </div>
              )}
              {uf.status === "error" && uf.error && (
                <p className="mt-0.5 text-xs text-red-500">{uf.error}</p>
              )}
            </div>

            {/* Status chip */}
            <span
              className={[
                "shrink-0 rounded-full px-2.5 py-0.5 text-xs font-medium",
                styles.chip,
              ].join(" ")}
            >
              {styles.label}
            </span>

            {/* Remove button */}
            {onRemove && (
              <button
                type="button"
                onClick={() => onRemove(uf.id)}
                aria-label={`Remove ${uf.file.name}`}
                className="shrink-0 rounded p-1 text-gray-400 hover:bg-gray-100 hover:text-gray-600 focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-400"
              >
                <svg className="h-4 w-4" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true">
                  <path d="M6.28 5.22a.75.75 0 0 0-1.06 1.06L8.94 10l-3.72 3.72a.75.75 0 1 0 1.06 1.06L10 11.06l3.72 3.72a.75.75 0 1 0 1.06-1.06L11.06 10l3.72-3.72a.75.75 0 0 0-1.06-1.06L10 8.94 6.28 5.22Z" />
                </svg>
              </button>
            )}
          </li>
        );
      })}
    </ul>
  );
}

"use client";

/**
 * frontend/components/dashboard/ResultsTable.tsx
 *
 * Full-featured results table for the Teacher Dashboard.
 *
 * Exports
 * -------
 *   <ResultsTable />          — sortable, searchable, paginated results table
 *   <StatusBadge />           — reusable pipeline-status colour chip
 *   <GradeBadge />            — reusable grade colour chip
 *   <ExportBar />             — Excel / CSV / PDF export controls
 *
 * Features
 * --------
 *   • Client-side search by student name or roll number
 *   • Sortable columns (click header)
 *   • Responsive: horizontal scroll on mobile, full table on desktop
 *   • Colour-coded grade and status badges
 *   • Skeleton loading rows
 *   • Export bar with format selection + download trigger
 *   • Accessible: keyboard-navigable sort headers, ARIA labels
 */

import { useMemo, useState } from "react";

// ─── Types ────────────────────────────────────────────────────────────────────

export type PipelineStatus =
  | "uploaded"
  | "ocr_running"
  | "grading_running"
  | "completed"
  | "failed";

export type GradeValue = "A+" | "A" | "B+" | "B" | "C" | "D" | "F";

export interface StudentResultRow {
  id:              string;
  student_name:    string;
  roll_number:     string;
  marks:           number;
  max_marks:       number;
  percentage:      number;
  grade:           string;
  status:          PipelineStatus;
  feedback_summary?: string;
  graded_at?:      string;
}

type SortKey = "student_name" | "roll_number" | "marks" | "percentage" | "grade";
type SortDir = "asc" | "desc";

// ─── StatusBadge ──────────────────────────────────────────────────────────────

const STATUS_META: Record<
  PipelineStatus,
  { label: string; chip: string; dot: string }
> = {
  uploaded:        { label: "Uploaded",        chip: "bg-gray-100  text-gray-600",   dot: "bg-gray-400"   },
  ocr_running:     { label: "OCR Running",     chip: "bg-blue-100  text-blue-700",   dot: "bg-blue-500"   },
  grading_running: { label: "Grading",         chip: "bg-purple-100 text-purple-700", dot: "bg-purple-500" },
  completed:       { label: "Completed",       chip: "bg-green-100 text-green-700",  dot: "bg-green-500"  },
  failed:          { label: "Failed",          chip: "bg-red-100   text-red-700",    dot: "bg-red-500"    },
};

export function StatusBadge({ status }: { status: PipelineStatus }) {
  const meta = STATUS_META[status] ?? STATUS_META.uploaded;
  return (
    <span
      className={[
        "inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium",
        meta.chip,
      ].join(" ")}
    >
      <span
        className={[
          "h-1.5 w-1.5 rounded-full",
          status === "ocr_running" || status === "grading_running"
            ? "animate-pulse"
            : "",
          meta.dot,
        ].join(" ")}
        aria-hidden="true"
      />
      {meta.label}
    </span>
  );
}

// ─── GradeBadge ───────────────────────────────────────────────────────────────

const GRADE_CHIP: Record<string, string> = {
  "A+": "bg-emerald-100 text-emerald-700 ring-emerald-200",
  "A":  "bg-green-100  text-green-700  ring-green-200",
  "B+": "bg-lime-100   text-lime-700   ring-lime-200",
  "B":  "bg-yellow-100 text-yellow-700 ring-yellow-200",
  "C":  "bg-orange-100 text-orange-700 ring-orange-200",
  "D":  "bg-red-100    text-red-700    ring-red-200",
  "F":  "bg-red-200    text-red-800    ring-red-300",
};

export function GradeBadge({ grade }: { grade: string }) {
  const chip = GRADE_CHIP[grade] ?? "bg-gray-100 text-gray-600 ring-gray-200";
  return (
    <span
      className={[
        "inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-bold ring-1 ring-inset",
        chip,
      ].join(" ")}
    >
      {grade}
    </span>
  );
}

// ─── ExportBar ────────────────────────────────────────────────────────────────

export type ExportFormatType = "excel" | "csv" | "pdf";

interface ExportBarProps {
  onExport:     (format: ExportFormatType) => void;
  isExporting?: boolean;
  disabled?:    boolean;
}

export function ExportBar({
  onExport,
  isExporting = false,
  disabled    = false,
}: ExportBarProps) {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <span className="text-sm font-medium text-gray-600">Export:</span>

      {(["excel", "csv", "pdf"] as ExportFormatType[]).map((fmt) => (
        <button
          key={fmt}
          type="button"
          disabled={disabled || isExporting}
          onClick={() => onExport(fmt)}
          className={[
            "inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-sm font-medium",
            "transition-colors duration-150 focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500",
            disabled || isExporting
              ? "cursor-not-allowed border-gray-200 bg-gray-50 text-gray-400"
              : "border-gray-300 bg-white text-gray-700 hover:bg-gray-50 hover:border-gray-400",
          ].join(" ")}
        >
          {/* Format icon */}
          {fmt === "excel" && (
            <svg className="h-4 w-4 text-green-600" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true">
              <path d="M3 3.5A1.5 1.5 0 0 1 4.5 2h6.879a1.5 1.5 0 0 1 1.06.44l4.122 4.12A1.5 1.5 0 0 1 17 7.622V16.5a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 3 16.5v-13Z" />
            </svg>
          )}
          {fmt === "csv" && (
            <svg className="h-4 w-4 text-blue-600" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true">
              <path fillRule="evenodd" d="M4.5 2A1.5 1.5 0 0 0 3 3.5v13A1.5 1.5 0 0 0 4.5 18h11a1.5 1.5 0 0 0 1.5-1.5V7.621a1.5 1.5 0 0 0-.44-1.06l-4.12-4.122A1.5 1.5 0 0 0 11.378 2H4.5Zm2.25 8.5a.75.75 0 0 0 0 1.5h6.5a.75.75 0 0 0 0-1.5h-6.5Zm0 3a.75.75 0 0 0 0 1.5h6.5a.75.75 0 0 0 0-1.5h-6.5Zm0-6a.75.75 0 0 0 0 1.5h3.5a.75.75 0 0 0 0-1.5h-3.5Z" clipRule="evenodd" />
            </svg>
          )}
          {fmt === "pdf" && (
            <svg className="h-4 w-4 text-red-600" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true">
              <path fillRule="evenodd" d="M4.5 2A1.5 1.5 0 0 0 3 3.5v13A1.5 1.5 0 0 0 4.5 18h11a1.5 1.5 0 0 0 1.5-1.5V7.621a1.5 1.5 0 0 0-.44-1.06l-4.12-4.122A1.5 1.5 0 0 0 11.378 2H4.5Z" clipRule="evenodd" />
            </svg>
          )}
          {fmt.toUpperCase()}
        </button>
      ))}

      {isExporting && (
        <span className="text-xs text-indigo-600 animate-pulse">Generating…</span>
      )}
    </div>
  );
}

// ─── SortHeader ───────────────────────────────────────────────────────────────

interface SortHeaderProps {
  label:     string;
  sortKey:   SortKey;
  current:   SortKey;
  direction: SortDir;
  onSort:    (key: SortKey) => void;
}

function SortHeader({ label, sortKey, current, direction, onSort }: SortHeaderProps) {
  const active = current === sortKey;
  return (
    <button
      type="button"
      onClick={() => onSort(sortKey)}
      className={[
        "group inline-flex items-center gap-1 text-left text-xs font-semibold uppercase tracking-wider",
        "focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-400 focus-visible:ring-offset-1",
        active ? "text-indigo-700" : "text-gray-500 hover:text-gray-700",
      ].join(" ")}
      aria-sort={active ? (direction === "asc" ? "ascending" : "descending") : "none"}
    >
      {label}
      <svg
        className={[
          "h-3.5 w-3.5 transition-transform duration-150",
          active ? "text-indigo-500" : "text-gray-300 group-hover:text-gray-400",
          active && direction === "asc" ? "rotate-180" : "",
        ].join(" ")}
        viewBox="0 0 16 16"
        fill="currentColor"
        aria-hidden="true"
      >
        <path d="M8 11 3 6h10L8 11Z" />
      </svg>
    </button>
  );
}

// ─── ResultsTable ─────────────────────────────────────────────────────────────

interface ResultsTableProps {
  results:    StudentResultRow[];
  loading?:   boolean;
  onExport?:  (format: ExportFormatType) => void;
  isExporting?: boolean;
  className?: string;
}

const SKELETON_ROWS = 5;

export function ResultsTable({
  results,
  loading      = false,
  onExport,
  isExporting  = false,
  className    = "",
}: ResultsTableProps) {
  const [search,    setSearch]    = useState("");
  const [sortKey,   setSortKey]   = useState<SortKey>("marks");
  const [sortDir,   setSortDir]   = useState<SortDir>("desc");

  const handleSort = (key: SortKey) => {
    if (key === sortKey) setSortDir((d) => (d === "asc" ? "desc" : "asc"));
    else { setSortKey(key); setSortDir("desc"); }
  };

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    let rows = q
      ? results.filter(
          (r) =>
            r.student_name.toLowerCase().includes(q) ||
            r.roll_number.toLowerCase().includes(q)
        )
      : results;

    rows = [...rows].sort((a, b) => {
      let va: string | number = a[sortKey];
      let vb: string | number = b[sortKey];
      if (typeof va === "number" && typeof vb === "number")
        return sortDir === "asc" ? va - vb : vb - va;
      return sortDir === "asc"
        ? String(va).localeCompare(String(vb))
        : String(vb).localeCompare(String(va));
    });

    return rows;
  }, [results, search, sortKey, sortDir]);

  return (
    <div className={`w-full ${className}`}>
      {/* ── Toolbar ─────────────────────────────────────────────────────────── */}
      <div className="mb-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        {/* Search */}
        <div className="relative max-w-xs w-full">
          <svg
            className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400"
            viewBox="0 0 20 20"
            fill="currentColor"
            aria-hidden="true"
          >
            <path fillRule="evenodd" d="M9 3.5a5.5 5.5 0 1 0 0 11 5.5 5.5 0 0 0 0-11ZM2 9a7 7 0 1 1 12.452 4.391l3.328 3.329a.75.75 0 1 1-1.06 1.06l-3.329-3.328A7 7 0 0 1 2 9Z" clipRule="evenodd" />
          </svg>
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search by name or roll no."
            className="w-full rounded-lg border border-gray-300 bg-white py-2 pl-9 pr-3 text-sm text-gray-900 placeholder-gray-400 focus:border-indigo-400 focus:outline-none focus:ring-1 focus:ring-indigo-400"
            aria-label="Search results"
          />
        </div>

        {/* Export bar */}
        {onExport && (
          <ExportBar
            onExport={onExport}
            isExporting={isExporting}
            disabled={loading || results.length === 0}
          />
        )}
      </div>

      {/* ── Table ───────────────────────────────────────────────────────────── */}
      <div className="overflow-x-auto rounded-2xl border border-gray-200 shadow-sm">
        <table className="min-w-full divide-y divide-gray-200 bg-white text-sm">
          <thead className="bg-gray-50">
            <tr>
              <th scope="col" className="px-4 py-3 text-left">
                <SortHeader label="Student Name" sortKey="student_name" current={sortKey} direction={sortDir} onSort={handleSort} />
              </th>
              <th scope="col" className="px-4 py-3 text-left">
                <SortHeader label="Roll No." sortKey="roll_number" current={sortKey} direction={sortDir} onSort={handleSort} />
              </th>
              <th scope="col" className="px-4 py-3 text-right">
                <SortHeader label="Marks" sortKey="marks" current={sortKey} direction={sortDir} onSort={handleSort} />
              </th>
              <th scope="col" className="px-4 py-3 text-right">
                <SortHeader label="%" sortKey="percentage" current={sortKey} direction={sortDir} onSort={handleSort} />
              </th>
              <th scope="col" className="px-4 py-3 text-center">
                <SortHeader label="Grade" sortKey="grade" current={sortKey} direction={sortDir} onSort={handleSort} />
              </th>
              <th scope="col" className="px-4 py-3 text-center">
                <span className="text-xs font-semibold uppercase tracking-wider text-gray-500">Status</span>
              </th>
            </tr>
          </thead>

          <tbody className="divide-y divide-gray-100">
            {loading
              ? Array.from({ length: SKELETON_ROWS }).map((_, i) => (
                  <tr key={i} aria-hidden="true">
                    {[1, 2, 3, 4, 5, 6].map((col) => (
                      <td key={col} className="px-4 py-3">
                        <div className="h-4 animate-pulse rounded bg-gray-200" />
                      </td>
                    ))}
                  </tr>
                ))
              : filtered.length === 0
              ? (
                  <tr>
                    <td colSpan={6} className="py-12 text-center text-sm text-gray-400">
                      {search ? "No results match your search." : "No results available yet."}
                    </td>
                  </tr>
                )
              : filtered.map((row) => (
                  <tr
                    key={row.id}
                    className="transition-colors duration-100 hover:bg-indigo-50/40"
                  >
                    <td className="px-4 py-3 font-medium text-gray-900">
                      {row.student_name}
                      {row.feedback_summary && (
                        <p className="mt-0.5 truncate text-xs text-gray-400 max-w-[200px]">
                          {row.feedback_summary}
                        </p>
                      )}
                    </td>
                    <td className="px-4 py-3 text-gray-600">{row.roll_number}</td>
                    <td className="px-4 py-3 text-right font-semibold text-gray-800">
                      {row.marks}
                      <span className="font-normal text-gray-400">/{row.max_marks}</span>
                    </td>
                    <td className="px-4 py-3 text-right font-semibold text-gray-800">
                      {row.percentage.toFixed(1)}%
                    </td>
                    <td className="px-4 py-3 text-center">
                      <GradeBadge grade={row.grade} />
                    </td>
                    <td className="px-4 py-3 text-center">
                      <StatusBadge status={row.status} />
                    </td>
                  </tr>
                ))}
          </tbody>
        </table>
      </div>

      {/* ── Footer count ────────────────────────────────────────────────────── */}
      {!loading && (
        <p className="mt-2 text-xs text-gray-400">
          Showing {filtered.length} of {results.length} result
          {results.length !== 1 ? "s" : ""}
          {search && ` matching "${search}"`}
        </p>
      )}
    </div>
  );
}

"use client";

/**
 * frontend/components/student/ResultCard.tsx
 *
 * Exam result card used in the Student Dashboard.
 *
 * Exports
 * -------
 *   <ResultCard />        — single exam result card (list + detail views)
 *   <StatPill />          — reusable coloured metric pill
 *   <GradeRing />         — circular grade indicator
 *   <EmptyResultsState /> — friendly empty-state illustration
 *
 * Features
 * --------
 *   • Circular grade ring with colour coding
 *   • Marks / percentage / grade at a glance
 *   • Status badge (completed, processing, failed)
 *   • "View Feedback" + "Download PDF" action buttons
 *   • Skeleton loading state
 *   • Full dark-mode support via Tailwind `dark:` variants
 *   • Accessible: semantic HTML, aria-labels, keyboard-navigable buttons
 */

// ─── Types ────────────────────────────────────────────────────────────────────

export type ResultStatus =
  | "uploaded"
  | "ocr_running"
  | "grading_running"
  | "completed"
  | "failed";

export interface ExamResult {
  id:          string;
  exam_id:     string;
  exam_name:   string;
  subject:     string;
  class_name:  string;
  marks:       number;
  max_marks:   number;
  percentage:  number;
  grade:       string;
  exam_date:   string;   // ISO date string
  graded_at?:  string;
  status:      ResultStatus;
}

// ─── Grade palette ────────────────────────────────────────────────────────────

const GRADE_PALETTE: Record<
  string,
  { ring: string; text: string; bg: string; darkBg: string }
> = {
  "A+": { ring: "stroke-emerald-500", text: "text-emerald-600 dark:text-emerald-400", bg: "bg-emerald-50", darkBg: "dark:bg-emerald-900/30" },
  "A":  { ring: "stroke-green-500",   text: "text-green-600 dark:text-green-400",     bg: "bg-green-50",   darkBg: "dark:bg-green-900/30"   },
  "B+": { ring: "stroke-lime-500",    text: "text-lime-600 dark:text-lime-400",        bg: "bg-lime-50",    darkBg: "dark:bg-lime-900/30"    },
  "B":  { ring: "stroke-yellow-500",  text: "text-yellow-600 dark:text-yellow-400",   bg: "bg-yellow-50",  darkBg: "dark:bg-yellow-900/30"  },
  "C":  { ring: "stroke-orange-500",  text: "text-orange-600 dark:text-orange-400",   bg: "bg-orange-50",  darkBg: "dark:bg-orange-900/30"  },
  "D":  { ring: "stroke-red-400",     text: "text-red-500 dark:text-red-400",          bg: "bg-red-50",     darkBg: "dark:bg-red-900/30"     },
  "F":  { ring: "stroke-red-600",     text: "text-red-700 dark:text-red-500",          bg: "bg-red-100",    darkBg: "dark:bg-red-900/40"     },
};
const DEFAULT_PALETTE = { ring: "stroke-gray-300", text: "text-gray-500 dark:text-gray-400", bg: "bg-gray-50", darkBg: "dark:bg-gray-800" };

// ─── Status meta ─────────────────────────────────────────────────────────────

const STATUS_META: Record<ResultStatus, { label: string; chip: string }> = {
  uploaded:        { label: "Pending",    chip: "bg-gray-100  text-gray-600  dark:bg-gray-700  dark:text-gray-300" },
  ocr_running:     { label: "OCR",        chip: "bg-blue-100  text-blue-700  dark:bg-blue-900  dark:text-blue-300" },
  grading_running: { label: "Grading…",   chip: "bg-purple-100 text-purple-700 dark:bg-purple-900 dark:text-purple-300" },
  completed:       { label: "Completed",  chip: "bg-green-100 text-green-700 dark:bg-green-900 dark:text-green-300" },
  failed:          { label: "Failed",     chip: "bg-red-100   text-red-700   dark:bg-red-900   dark:text-red-300"  },
};

// ─── GradeRing ────────────────────────────────────────────────────────────────

interface GradeRingProps {
  grade:      string;
  percentage: number;
  size?:      number;
}

export function GradeRing({ grade, percentage, size = 72 }: GradeRingProps) {
  const palette  = GRADE_PALETTE[grade] ?? DEFAULT_PALETTE;
  const r        = (size - 8) / 2;
  const circ     = 2 * Math.PI * r;
  const dash     = (percentage / 100) * circ;

  return (
    <div className="relative shrink-0" style={{ width: size, height: size }}>
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} aria-hidden="true">
        {/* Track */}
        <circle
          cx={size / 2} cy={size / 2} r={r}
          fill="none"
          strokeWidth={6}
          className="stroke-gray-200 dark:stroke-gray-700"
        />
        {/* Progress */}
        <circle
          cx={size / 2} cy={size / 2} r={r}
          fill="none"
          strokeWidth={6}
          strokeLinecap="round"
          strokeDasharray={`${dash} ${circ}`}
          strokeDashoffset={circ / 4}
          className={`transition-all duration-700 ${palette.ring}`}
        />
      </svg>
      <span
        className={[
          "absolute inset-0 flex items-center justify-center text-base font-extrabold leading-none",
          palette.text,
        ].join(" ")}
      >
        {grade}
      </span>
    </div>
  );
}

// ─── StatPill ─────────────────────────────────────────────────────────────────

interface StatPillProps {
  label: string;
  value: string | number;
  accent?: "indigo" | "green" | "orange" | "gray";
}

const PILL_ACCENT: Record<string, string> = {
  indigo: "bg-indigo-50 text-indigo-700 dark:bg-indigo-900/40 dark:text-indigo-300",
  green:  "bg-green-50  text-green-700  dark:bg-green-900/40  dark:text-green-300",
  orange: "bg-orange-50 text-orange-700 dark:bg-orange-900/40 dark:text-orange-300",
  gray:   "bg-gray-100  text-gray-600   dark:bg-gray-700      dark:text-gray-300",
};

export function StatPill({ label, value, accent = "indigo" }: StatPillProps) {
  return (
    <div className={["rounded-xl px-3 py-2 text-center", PILL_ACCENT[accent]].join(" ")}>
      <p className="text-xs font-medium opacity-70">{label}</p>
      <p className="text-sm font-bold">{value}</p>
    </div>
  );
}

// ─── ResultCard ───────────────────────────────────────────────────────────────

interface ResultCardProps {
  result:          ExamResult;
  onViewFeedback?: (result: ExamResult) => void;
  onDownload?:     (result: ExamResult) => void;
  loading?:        boolean;
  className?:      string;
}

export function ResultCard({
  result,
  onViewFeedback,
  onDownload,
  loading    = false,
  className  = "",
}: ResultCardProps) {
  const palette    = GRADE_PALETTE[result.grade] ?? DEFAULT_PALETTE;
  const statusMeta = STATUS_META[result.status];
  const isGraded   = result.status === "completed";

  if (loading) {
    return (
      <div
        className={[
          "rounded-2xl border border-gray-200 bg-white p-5 dark:border-gray-700 dark:bg-gray-800",
          className,
        ].join(" ")}
        aria-hidden="true"
      >
        <div className="flex gap-4">
          <div className="h-[72px] w-[72px] animate-pulse rounded-full bg-gray-200 dark:bg-gray-700" />
          <div className="flex-1 space-y-2">
            <div className="h-5 w-3/4 animate-pulse rounded bg-gray-200 dark:bg-gray-700" />
            <div className="h-4 w-1/2 animate-pulse rounded bg-gray-200 dark:bg-gray-700" />
            <div className="h-4 w-1/3 animate-pulse rounded bg-gray-200 dark:bg-gray-700" />
          </div>
        </div>
      </div>
    );
  }

  const examDate = new Date(result.exam_date).toLocaleDateString("en-IN", {
    day: "2-digit", month: "short", year: "numeric",
  });

  return (
    <article
      className={[
        "group rounded-2xl border bg-white p-5 shadow-sm",
        "transition-shadow duration-200 hover:shadow-md",
        "dark:bg-gray-800 dark:border-gray-700",
        isGraded ? `border-l-4 border-l-${palette.ring.replace("stroke-", "")}` : "border-gray-200",
        className,
      ].join(" ")}
      aria-label={`${result.exam_name} result`}
    >
      <div className="flex items-start gap-4">
        {/* Grade ring */}
        <GradeRing
          grade={result.grade}
          percentage={isGraded ? result.percentage : 0}
        />

        {/* Main content */}
        <div className="min-w-0 flex-1">
          {/* Header */}
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <h3 className="truncate font-semibold text-gray-900 dark:text-gray-100">
                {result.exam_name}
              </h3>
              <p className="mt-0.5 text-xs text-gray-500 dark:text-gray-400">
                {result.subject} · {result.class_name}
              </p>
            </div>

            {/* Status badge */}
            <span
              className={[
                "shrink-0 rounded-full px-2.5 py-0.5 text-xs font-medium",
                statusMeta.chip,
              ].join(" ")}
            >
              {statusMeta.label}
            </span>
          </div>

          {/* Stats row */}
          {isGraded ? (
            <div className="mt-3 flex flex-wrap gap-2">
              <StatPill label="Marks"      value={`${result.marks}/${result.max_marks}`} accent="indigo" />
              <StatPill label="Percentage" value={`${result.percentage.toFixed(1)}%`}   accent="green"  />
              <StatPill label="Exam Date"  value={examDate}                               accent="gray"   />
            </div>
          ) : (
            <p className="mt-3 text-sm text-gray-400 dark:text-gray-500 italic">
              Results will appear once grading is complete.
            </p>
          )}

          {/* Actions */}
          {isGraded && (
            <div className="mt-4 flex flex-wrap gap-2">
              {onViewFeedback && (
                <button
                  type="button"
                  onClick={() => onViewFeedback(result)}
                  className={[
                    "inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold",
                    "border border-indigo-200 bg-indigo-50 text-indigo-700",
                    "hover:bg-indigo-100 dark:border-indigo-700 dark:bg-indigo-900/40 dark:text-indigo-300 dark:hover:bg-indigo-900/60",
                    "focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 transition-colors",
                  ].join(" ")}
                  aria-label={`View AI feedback for ${result.exam_name}`}
                >
                  <svg className="h-3.5 w-3.5" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true">
                    <path d="M10 12.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5Z" />
                    <path fillRule="evenodd" d="M.664 10.59a1.651 1.651 0 0 1 0-1.186A10.004 10.004 0 0 1 10 3c4.257 0 7.893 2.66 9.336 6.41.147.381.146.804 0 1.186A10.004 10.004 0 0 1 10 17c-4.257 0-7.893-2.66-9.336-6.41Z" clipRule="evenodd" />
                  </svg>
                  View Feedback
                </button>
              )}

              {onDownload && (
                <button
                  type="button"
                  onClick={() => onDownload(result)}
                  className={[
                    "inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold",
                    "border border-gray-200 bg-white text-gray-700",
                    "hover:bg-gray-50 dark:border-gray-600 dark:bg-gray-700 dark:text-gray-300 dark:hover:bg-gray-600",
                    "focus:outline-none focus-visible:ring-2 focus-visible:ring-gray-400 transition-colors",
                  ].join(" ")}
                  aria-label={`Download PDF report for ${result.exam_name}`}
                >
                  <svg className="h-3.5 w-3.5" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true">
                    <path d="M10.75 2.75a.75.75 0 0 0-1.5 0v8.614L6.295 8.235a.75.75 0 1 0-1.09 1.03l4.25 4.5a.75.75 0 0 0 1.09 0l4.25-4.5a.75.75 0 0 0-1.09-1.03l-2.955 3.129V2.75Z" />
                    <path d="M3.5 12.75a.75.75 0 0 0-1.5 0v2.5A2.75 2.75 0 0 0 4.75 18h10.5A2.75 2.75 0 0 0 18 15.25v-2.5a.75.75 0 0 0-1.5 0v2.5c0 .69-.56 1.25-1.25 1.25H4.75c-.69 0-1.25-.56-1.25-1.25v-2.5Z" />
                  </svg>
                  Download PDF
                </button>
              )}
            </div>
          )}
        </div>
      </div>
    </article>
  );
}

// ─── EmptyResultsState ────────────────────────────────────────────────────────

export function EmptyResultsState({ message = "No exam results yet." }: { message?: string }) {
  return (
    <div className="flex flex-col items-center justify-center gap-4 rounded-2xl border-2 border-dashed border-gray-200 bg-gray-50 py-16 dark:border-gray-700 dark:bg-gray-800/50">
      <svg
        className="h-14 w-14 text-gray-300 dark:text-gray-600"
        fill="none"
        viewBox="0 0 24 24"
        stroke="currentColor"
        strokeWidth={1.2}
        aria-hidden="true"
      >
        <path
          strokeLinecap="round"
          strokeLinejoin="round"
          d="M9 12h3.75M9 15h3.75M9 18h3.75m3 .75H18a2.25 2.25 0 0 0 2.25-2.25V6.108c0-1.135-.845-2.098-1.976-2.192a48.424 48.424 0 0 0-1.123-.08m-5.801 0c-.065.21-.1.433-.1.664 0 .414.336.75.75.75h4.5a.75.75 0 0 0 .75-.75 2.25 2.25 0 0 0-.1-.664m-5.8 0A2.251 2.251 0 0 1 13.5 2.25H15c1.012 0 1.867.668 2.15 1.586m-5.8 0c-.376.023-.75.05-1.124.08C9.095 4.01 8.25 4.973 8.25 6.108V8.25m0 0H4.875c-.621 0-1.125.504-1.125 1.125v11.25c0 .621.504 1.125 1.125 1.125h9.75c.621 0 1.125-.504 1.125-1.125V9.375c0-.621-.504-1.125-1.125-1.125H8.25ZM6.75 12h.008v.008H6.75V12Zm0 3h.008v.008H6.75V15Zm0 3h.008v.008H6.75V18Z"
        />
      </svg>
      <div className="text-center">
        <p className="font-medium text-gray-500 dark:text-gray-400">{message}</p>
        <p className="mt-1 text-sm text-gray-400 dark:text-gray-500">
          Your exam results will appear here once grading is complete.
        </p>
      </div>
    </div>
  );
}

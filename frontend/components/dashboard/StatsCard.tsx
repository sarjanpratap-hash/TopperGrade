"use client";

/**
 * frontend/components/dashboard/StatsCard.tsx
 *
 * Reusable analytics stat card used at the top of the Teacher Dashboard.
 *
 * Renders:
 *  • Icon + label
 *  • Primary value (large, bold)
 *  • Optional delta / sub-label
 *  • Configurable colour accent (green / blue / orange / red / purple)
 *
 * Usage
 * -----
 * <StatsCard
 *   label="Average Marks"
 *   value="68.4"
 *   subLabel="out of 100"
 *   icon={<AcademicCapIcon className="w-6 h-6" />}
 *   accent="blue"
 * />
 */

import React from "react";

// ─── Types ────────────────────────────────────────────────────────────────────

export type StatsCardAccent =
  | "blue"
  | "green"
  | "orange"
  | "red"
  | "purple"
  | "indigo";

export interface StatsCardProps {
  /** Short label shown above the value (e.g. "Average Marks") */
  label: string;

  /** Primary metric displayed large (e.g. "68.4" or "82%") */
  value: string | number;

  /** Optional secondary line below the value (e.g. "out of 100") */
  subLabel?: string;

  /** Optional React node used as the card icon */
  icon?: React.ReactNode;

  /** Colour accent applied to the icon background and value text */
  accent?: StatsCardAccent;

  /** Show a skeleton loading state while data is being fetched */
  loading?: boolean;

  /** Optional CSS class overrides */
  className?: string;
}

// ─── Accent palette ───────────────────────────────────────────────────────────

const ACCENT_STYLES: Record<
  StatsCardAccent,
  { iconBg: string; iconText: string; valueText: string; border: string }
> = {
  blue: {
    iconBg:    "bg-blue-100",
    iconText:  "text-blue-600",
    valueText: "text-blue-700",
    border:    "border-blue-200",
  },
  green: {
    iconBg:    "bg-green-100",
    iconText:  "text-green-600",
    valueText: "text-green-700",
    border:    "border-green-200",
  },
  orange: {
    iconBg:    "bg-orange-100",
    iconText:  "text-orange-600",
    valueText: "text-orange-700",
    border:    "border-orange-200",
  },
  red: {
    iconBg:    "bg-red-100",
    iconText:  "text-red-600",
    valueText: "text-red-700",
    border:    "border-red-200",
  },
  purple: {
    iconBg:    "bg-purple-100",
    iconText:  "text-purple-600",
    valueText: "text-purple-700",
    border:    "border-purple-200",
  },
  indigo: {
    iconBg:    "bg-indigo-100",
    iconText:  "text-indigo-600",
    valueText: "text-indigo-700",
    border:    "border-indigo-200",
  },
};

// ─── Skeleton ─────────────────────────────────────────────────────────────────

function SkeletonPulse({ className }: { className?: string }) {
  return (
    <div
      className={`animate-pulse rounded bg-gray-200 ${className ?? ""}`}
      aria-hidden="true"
    />
  );
}

// ─── Component ────────────────────────────────────────────────────────────────

export function StatsCard({
  label,
  value,
  subLabel,
  icon,
  accent = "blue",
  loading = false,
  className = "",
}: StatsCardProps) {
  const palette = ACCENT_STYLES[accent];

  return (
    <div
      className={[
        "relative flex flex-col gap-3 rounded-2xl border bg-card p-5 shadow-sm card-hover",
        palette.border,
        className,
      ]
        .filter(Boolean)
        .join(" ")}
    >
      <div className="flex items-center justify-between">
        <p className="text-sm font-medium text-muted-foreground">{label}</p>

        {icon && (
          <span
            className={[
              "flex h-10 w-10 items-center justify-center rounded-xl",
              palette.iconBg,
              palette.iconText,
            ].join(" ")}
            aria-hidden="true"
          >
            {icon}
          </span>
        )}
      </div>

      {/* ── Value ───────────────────────────────────────────────────────────── */}
      {loading ? (
        <div className="flex flex-col gap-2">
          <SkeletonPulse className="h-8 w-24" />
          <SkeletonPulse className="h-4 w-16" />
        </div>
      ) : (
        <div>
          <p
            className={[
              "text-3xl font-bold tracking-tight",
              palette.valueText,
            ].join(" ")}
          >
            {value}
          </p>
          {subLabel && (
            <p className="mt-1 text-xs text-muted-foreground">{subLabel}</p>
          )}
        </div>
      )}
    </div>
  );
}

// ─── GradeDistributionBar ─────────────────────────────────────────────────────

/**
 * Inline grade distribution bar — rendered beneath the main stats cards.
 * Displays a segmented horizontal bar colour-coded by grade.
 */

export interface GradeSegment {
  grade: string;
  count: number;
  percentage: number;
}

interface GradeDistributionBarProps {
  segments: GradeSegment[];
  loading?: boolean;
}

const GRADE_COLOURS: Record<string, string> = {
  "A+": "bg-emerald-500",
  "A":  "bg-green-400",
  "B+": "bg-lime-400",
  "B":  "bg-yellow-400",
  "C":  "bg-orange-400",
  "D":  "bg-red-400",
  "F":  "bg-red-600",
};

export function GradeDistributionBar({
  segments,
  loading = false,
}: GradeDistributionBarProps) {
  if (loading) {
    return <SkeletonPulse className="h-6 w-full rounded-full" />;
  }

  if (!segments.length) {
    return (
      <div className="h-6 w-full rounded-full bg-gray-100 text-center text-xs leading-6 text-gray-400">
        No results yet
      </div>
    );
  }

  return (
    <div className="w-full">
      {/* Bar */}
      <div className="flex h-5 w-full overflow-hidden rounded-full shadow-inner">
        {segments.map((seg) =>
          seg.percentage > 0 ? (
            <div
              key={seg.grade}
              title={`${seg.grade}: ${seg.count} students (${seg.percentage.toFixed(1)}%)`}
              style={{ width: `${seg.percentage}%` }}
              className={[
                "transition-all duration-500",
                GRADE_COLOURS[seg.grade] ?? "bg-gray-400",
              ].join(" ")}
            />
          ) : null
        )}
      </div>

      {/* Legend */}
      <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1">
        {segments.map((seg) => (
          <span key={seg.grade} className="flex items-center gap-1 text-xs text-gray-600">
            <span
              className={[
                "inline-block h-2.5 w-2.5 rounded-full",
                GRADE_COLOURS[seg.grade] ?? "bg-gray-400",
              ].join(" ")}
            />
            {seg.grade} ({seg.count})
          </span>
        ))}
      </div>
    </div>
  );
}

// ─── ProcessingProgressBar ────────────────────────────────────────────────────

/**
 * Compact progress bar showing OCR + grading pipeline completion.
 */

interface ProcessingProgressBarProps {
  completed:  number;
  total:      number;
  failed?:    number;
  loading?:   boolean;
  className?: string;
}

export function ProcessingProgressBar({
  completed,
  total,
  failed = 0,
  loading = false,
  className = "",
}: ProcessingProgressBarProps) {
  const pct = total > 0 ? Math.round((completed / total) * 100) : 0;

  if (loading) return <SkeletonPulse className="h-3 w-full rounded-full" />;

  return (
    <div className={`w-full ${className}`}>
      <div className="mb-1 flex justify-between text-xs text-gray-500">
        <span>{pct}% complete</span>
        <span>
          {completed}/{total} graded
          {failed > 0 && (
            <span className="ml-2 font-medium text-red-500">{failed} failed</span>
          )}
        </span>
      </div>
      <div className="h-2.5 w-full overflow-hidden rounded-full bg-gray-100">
        <div
          className="h-full rounded-full bg-indigo-500 transition-all duration-700"
          style={{ width: `${pct}%` }}
        />
      </div>
    </div>
  );
}

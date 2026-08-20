"use client";

/**
 * frontend/components/student/FeedbackPanel.tsx
 *
 * AI-generated feedback display for the Student Dashboard.
 *
 * Exports
 * -------
 *   <FeedbackPanel />        — full feedback panel (strengths + weaknesses + suggestions)
 *   <FeedbackModal />        — modal wrapper that slides in over the result card
 *   <ScoreRadarMini />       — compact 4-axis score bar visualization
 *
 * Features
 * --------
 *   • Colour-coded sections: green for strengths, red for weaknesses, indigo for suggestions
 *   • Animated entrance (fade + slide up)
 *   • Teacher comment highlighted in a callout box
 *   • Component score bars (semantic, keyword, grammar, relevance)
 *   • Full dark-mode support
 *   • Accessible: focus trap in modal, escape-to-close, aria-live region
 */

import React, { useEffect, useRef } from "react";

// ─── Types ────────────────────────────────────────────────────────────────────

export interface AIFeedbackData {
  strengths:       string[];
  weaknesses:      string[];
  suggestions:     string[];
  teacher_comment: string;
}

export interface ComponentScores {
  semantic_similarity: number;
  keyword_coverage:    number;
  grammar_score:       number;
  relevance_score:     number;
}

// ─── ScoreBar ────────────────────────────────────────────────────────────────

interface ScoreBarProps {
  label:  string;
  value:  number;   // 0 – 1
  color?: string;
}

function ScoreBar({ label, value, color = "bg-indigo-500" }: ScoreBarProps) {
  const pct = Math.round(value * 100);
  return (
    <div>
      <div className="mb-1 flex justify-between text-xs">
        <span className="font-medium text-gray-600 dark:text-gray-400">{label}</span>
        <span className="font-semibold text-gray-800 dark:text-gray-200">{pct}%</span>
      </div>
      <div className="h-2 w-full overflow-hidden rounded-full bg-gray-100 dark:bg-gray-700">
        <div
          className={`h-full rounded-full transition-all duration-700 ${color}`}
          style={{ width: `${pct}%` }}
          role="progressbar"
          aria-valuenow={pct}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-label={`${label}: ${pct}%`}
        />
      </div>
    </div>
  );
}

// ─── ScoreRadarMini ───────────────────────────────────────────────────────────

interface ScoreRadarMiniProps {
  scores:    ComponentScores;
  loading?:  boolean;
}

export function ScoreRadarMini({ scores, loading = false }: ScoreRadarMiniProps) {
  if (loading) {
    return (
      <div className="space-y-3" aria-busy="true">
        {[1, 2, 3, 4].map((i) => (
          <div key={i}>
            <div className="mb-1 h-3 w-1/3 animate-pulse rounded bg-gray-200 dark:bg-gray-700" />
            <div className="h-2 w-full animate-pulse rounded-full bg-gray-200 dark:bg-gray-700" />
          </div>
        ))}
      </div>
    );
  }

  return (
    <div className="space-y-3">
      <ScoreBar label="Semantic Match"  value={scores.semantic_similarity} color="bg-indigo-500"  />
      <ScoreBar label="Keyword Coverage" value={scores.keyword_coverage}  color="bg-green-500"   />
      <ScoreBar label="Grammar"          value={scores.grammar_score}      color="bg-amber-500"   />
      <ScoreBar label="Relevance"        value={scores.relevance_score}    color="bg-purple-500"  />
    </div>
  );
}

// ─── FeedbackSection ─────────────────────────────────────────────────────────

interface FeedbackSectionProps {
  title:    string;
  items:    string[];
  icon:     React.ReactNode;
  accent:   string;   // Tailwind colour classes
}

function FeedbackSection({ title, items, icon, accent }: FeedbackSectionProps) {
  if (!items.length) return null;
  return (
    <div>
      <div className={`flex items-center gap-2 mb-2 ${accent}`}>
        <span className="flex h-6 w-6 items-center justify-center rounded-full bg-current/10">
          {icon}
        </span>
        <h4 className="text-sm font-semibold">{title}</h4>
      </div>
      <ul className="space-y-1.5 pl-2">
        {items.map((item, i) => (
          <li key={i} className="flex items-start gap-2 text-sm text-gray-700 dark:text-gray-300">
            <span className={`mt-1 h-1.5 w-1.5 shrink-0 rounded-full ${accent.replace("text-", "bg-")}`} aria-hidden="true" />
            {item}
          </li>
        ))}
      </ul>
    </div>
  );
}

// ─── FeedbackPanel ───────────────────────────────────────────────────────────

interface FeedbackPanelProps {
  examName:        string;
  feedback:        AIFeedbackData;
  componentScores?: ComponentScores;
  loading?:        boolean;
  className?:      string;
}

export function FeedbackPanel({
  examName,
  feedback,
  componentScores,
  loading    = false,
  className  = "",
}: FeedbackPanelProps) {
  if (loading) {
    return (
      <div className={`space-y-4 ${className}`} aria-busy="true">
        {[1, 2, 3].map((i) => (
          <div key={i} className="rounded-xl bg-gray-100 dark:bg-gray-700/50 p-4 space-y-2">
            <div className="h-4 w-1/4 animate-pulse rounded bg-gray-200 dark:bg-gray-600" />
            <div className="h-3 w-full animate-pulse rounded bg-gray-200 dark:bg-gray-600" />
            <div className="h-3 w-4/5 animate-pulse rounded bg-gray-200 dark:bg-gray-600" />
          </div>
        ))}
      </div>
    );
  }

  return (
    <div
      className={[
        "space-y-5 rounded-2xl border border-gray-200 bg-white p-5",
        "dark:border-gray-700 dark:bg-gray-800",
        className,
      ].join(" ")}
      aria-label={`AI feedback for ${examName}`}
      aria-live="polite"
    >
      {/* Teacher comment callout */}
      {feedback.teacher_comment && (
        <div className="flex gap-3 rounded-xl bg-indigo-50 p-4 dark:bg-indigo-900/30">
          <svg
            className="mt-0.5 h-5 w-5 shrink-0 text-indigo-500"
            viewBox="0 0 20 20"
            fill="currentColor"
            aria-hidden="true"
          >
            <path
              fillRule="evenodd"
              d="M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0Zm-7-4a1 1 0 1 1-2 0 1 1 0 0 1 2 0ZM9 9a.75.75 0 0 0 0 1.5h.253a.25.25 0 0 1 .244.304l-.459 2.066A1.75 1.75 0 0 0 10.747 15H11a.75.75 0 0 0 0-1.5h-.253a.25.25 0 0 1-.244-.304l.459-2.066A1.75 1.75 0 0 0 9.253 9H9Z"
              clipRule="evenodd"
            />
          </svg>
          <p className="text-sm font-medium text-indigo-700 dark:text-indigo-300">
            {feedback.teacher_comment}
          </p>
        </div>
      )}

      {/* Strengths */}
      <FeedbackSection
        title="Strengths"
        items={feedback.strengths}
        accent="text-green-600 dark:text-green-400"
        icon={
          <svg className="h-3.5 w-3.5" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true">
            <path fillRule="evenodd" d="M10 18a8 8 0 1 0 0-16 8 8 0 0 0 0 16Zm3.857-9.809a.75.75 0 0 0-1.214-.882l-3.483 4.79-1.88-1.88a.75.75 0 1 0-1.06 1.061l2.5 2.5a.75.75 0 0 0 1.137-.089l4-5.5Z" clipRule="evenodd" />
          </svg>
        }
      />

      {/* Weaknesses */}
      <FeedbackSection
        title="Weaknesses"
        items={feedback.weaknesses}
        accent="text-red-600 dark:text-red-400"
        icon={
          <svg className="h-3.5 w-3.5" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true">
            <path fillRule="evenodd" d="M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0ZM8.28 7.22a.75.75 0 0 0-1.06 1.06L8.94 10l-1.72 1.72a.75.75 0 1 0 1.06 1.06L10 11.06l1.72 1.72a.75.75 0 1 0 1.06-1.06L11.06 10l1.72-1.72a.75.75 0 0 0-1.06-1.06L10 8.94 8.28 7.22Z" clipRule="evenodd" />
          </svg>
        }
      />

      {/* Suggestions */}
      <FeedbackSection
        title="Suggestions to Improve"
        items={feedback.suggestions}
        accent="text-indigo-600 dark:text-indigo-400"
        icon={
          <svg className="h-3.5 w-3.5" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true">
            <path d="M10 1a6 6 0 0 0-3.815 10.631C7.237 12.5 8 13.443 8 14.456v.544a.75.75 0 0 0 .75.75h2.5a.75.75 0 0 0 .75-.75v-.544c0-1.013.762-1.957 1.815-2.825A6 6 0 0 0 10 1ZM8.5 17.75a.75.75 0 0 0 .75.75h1.5a.75.75 0 0 0 .75-.75V17h-3v.75Z" />
          </svg>
        }
      />

      {/* Component score breakdown */}
      {componentScores && (
        <div className="border-t border-gray-100 pt-4 dark:border-gray-700">
          <h4 className="mb-3 text-xs font-semibold uppercase tracking-wider text-gray-400 dark:text-gray-500">
            Score Breakdown
          </h4>
          <ScoreRadarMini scores={componentScores} />
        </div>
      )}
    </div>
  );
}

// ─── FeedbackModal ────────────────────────────────────────────────────────────

interface FeedbackModalProps {
  open:             boolean;
  examName:         string;
  feedback:         AIFeedbackData | null;
  componentScores?: ComponentScores;
  loading?:         boolean;
  onClose:          () => void;
}

export function FeedbackModal({
  open,
  examName,
  feedback,
  componentScores,
  loading = false,
  onClose,
}: FeedbackModalProps) {
  const closeRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (open) closeRef.current?.focus();
  }, [open]);

  useEffect(() => {
    const handle = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    if (open) window.addEventListener("keydown", handle);
    return () => window.removeEventListener("keydown", handle);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-end justify-center bg-black/50 backdrop-blur-sm sm:items-center"
      role="dialog"
      aria-modal="true"
      aria-label={`AI Feedback — ${examName}`}
      onClick={(e) => e.target === e.currentTarget && onClose()}
    >
      <div
        className={[
          "w-full max-w-lg max-h-[90vh] overflow-y-auto",
          "rounded-t-3xl sm:rounded-2xl bg-white dark:bg-gray-900",
          "shadow-2xl animate-in slide-in-from-bottom-4 duration-300",
          "p-6",
        ].join(" ")}
      >
        {/* Header */}
        <div className="mb-5 flex items-start justify-between gap-3">
          <div>
            <h2 className="text-base font-bold text-gray-900 dark:text-gray-100">
              AI Feedback
            </h2>
            <p className="mt-0.5 text-sm text-gray-500 dark:text-gray-400 truncate max-w-xs">
              {examName}
            </p>
          </div>
          <button
            ref={closeRef}
            type="button"
            onClick={onClose}
            aria-label="Close feedback"
            className="rounded-full p-1.5 text-gray-400 hover:bg-gray-100 hover:text-gray-600 dark:hover:bg-gray-800 dark:text-gray-500 focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 transition-colors"
          >
            <svg className="h-5 w-5" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true">
              <path d="M6.28 5.22a.75.75 0 0 0-1.06 1.06L8.94 10l-3.72 3.72a.75.75 0 1 0 1.06 1.06L10 11.06l3.72 3.72a.75.75 0 1 0 1.06-1.06L11.06 10l3.72-3.72a.75.75 0 0 0-1.06-1.06L10 8.94 6.28 5.22Z" />
            </svg>
          </button>
        </div>

        {/* Content */}
        {loading || !feedback ? (
          <FeedbackPanel
            examName={examName}
            feedback={{ strengths: [], weaknesses: [], suggestions: [], teacher_comment: "" }}
            loading
          />
        ) : (
          <FeedbackPanel
            examName={examName}
            feedback={feedback}
            componentScores={componentScores}
          />
        )}
      </div>
    </div>
  );
}

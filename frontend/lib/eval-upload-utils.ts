"use client";

import { getPdfJs } from "@/lib/pdfjs-client";

/** Return page count for a PDF File (browser-only). */
export async function getPdfPageCount(file: File): Promise<number> {
  if (!file.type.includes("pdf") && !file.name.toLowerCase().endsWith(".pdf")) {
    return 1;
  }
  const pdfjs = await getPdfJs();
  const buffer = await file.arrayBuffer();
  const doc = await pdfjs.getDocument({ data: new Uint8Array(buffer) }).promise;
  return doc.numPages;
}

/** Estimate AI processing time in seconds. */
export function estimateProcessingSeconds(
  fileCount: number,
  questionCount: number,
  totalPages: number,
): number {
  const base = fileCount * 40 + questionCount * 3 + totalPages * 5;
  return Math.max(30, Math.min(base, 3600));
}

export function formatDuration(seconds: number): string {
  if (seconds < 60) return `~${seconds}s`;
  const mins = Math.ceil(seconds / 60);
  if (mins < 60) return `~${mins} min`;
  return `~${Math.ceil(mins / 60)} hr`;
}

/** Parse pasted question paper text into numbered stems. */
export function parseQuestionsFromText(text: string): Array<{ number: number; text: string }> {
  const trimmed = text.trim();
  if (!trimmed) return [];

  const pattern =
    /(?:^|\n)\s*(?:Q(?:uestion)?\.?\s*(\d{1,2})|(\d{1,2})[.)]\s*|\((\d{1,2})\)\s*)/gi;

  const matches: Array<{ index: number; number: number; start: number; end: number }> = [];
  let m: RegExpExecArray | null;
  while ((m = pattern.exec(trimmed)) !== null) {
    const num = parseInt(m[1] || m[2] || m[3], 10);
    if (num >= 1 && num <= 100) {
      matches.push({ index: m.index, number: num, start: m.index, end: m.index + m[0].length });
    }
  }

  if (matches.length === 0) {
    return [{ number: 1, text: trimmed }];
  }

  const out: Array<{ number: number; text: string }> = [];
  for (let i = 0; i < matches.length; i++) {
    const cur = matches[i];
    const nextStart = i + 1 < matches.length ? matches[i + 1].start : trimmed.length;
    const body = trimmed.slice(cur.end, nextStart).trim();
    if (body) out.push({ number: cur.number, text: body });
  }
  return out;
}

/** One answer block extracted from pasted answer-key text. */
export interface ParsedAnswerBlock {
  number: number;
  text: string;
}

/**
 * Answer-key boundary markers (line-start only).
 *
 * Supported formats:
 *   Answer 1: / Answer 1.
 *   Ans 1 / Ans. 2
 *   Q1 / Q. 2
 *   Question 1
 *   1. answer text
 */
const ANSWER_KEY_BOUNDARY =
  /(?:^|\n)\s*(?:Answer\s*(\d{1,2})\s*[:.)]?\s*|Ans\.?\s*(\d{1,2})\s*[:.)]?\s*|Question\s*(\d{1,2})\s*[:.)]?\s*|Q\.?\s*(\d{1,2})\s*[:.)]?\s*|(\d{1,2})\.\s+)/gi;

function parseAnswerNumber(match: RegExpExecArray): number | null {
  const raw = match[1] || match[2] || match[3] || match[4] || match[5];
  if (!raw) return null;
  const num = parseInt(raw, 10);
  return num >= 1 && num <= 100 ? num : null;
}

/** Split pasted answer-key text into numbered blocks. Never collapses all text into Q1. */
export function parseAnswerKeyBlocks(text: string): ParsedAnswerBlock[] {
  const trimmed = text.trim();
  if (!trimmed) return [];

  const matches: Array<{ number: number; start: number; end: number }> = [];
  let m: RegExpExecArray | null;
  ANSWER_KEY_BOUNDARY.lastIndex = 0;
  while ((m = ANSWER_KEY_BOUNDARY.exec(trimmed)) !== null) {
    const num = parseAnswerNumber(m);
    if (num === null) continue;
    matches.push({ number: num, start: m.index, end: m.index + m[0].length });
  }

  if (matches.length === 0) return [];

  const blocks: ParsedAnswerBlock[] = [];
  for (let i = 0; i < matches.length; i++) {
    const cur = matches[i];
    const nextStart = i + 1 < matches.length ? matches[i + 1].start : trimmed.length;
    const body = trimmed.slice(cur.end, nextStart).trim();
    if (body) blocks.push({ number: cur.number, text: body });
  }
  return blocks;
}

/** Parse pasted answer key text into a question-number → answer map. */
export function parseAnswersFromText(text: string): Map<number, string> {
  const map = new Map<number, string>();
  for (const { number, text: ans } of parseAnswerKeyBlocks(text)) {
    if (ans.trim()) map.set(number, ans.trim());
  }
  return map;
}

export interface AnswerKeyMappingResult {
  answers: Map<number, string>;
  detectedCount: number;
  questionCount: number;
  mappedCount: number;
  missingCount: number;
  warning: string | null;
}

/**
 * Parse pasted answer key and compute mapping stats against exam questions.
 * Maps by question_number — never assigns the full paste to Q1 only.
 */
export function mapAnswerKeyToQuestions(
  pastedText: string,
  questionNumbers: number[],
): AnswerKeyMappingResult {
  const answers = parseAnswersFromText(pastedText);
  const detectedCount = answers.size;
  const questionCount = questionNumbers.length;

  let mappedCount = 0;
  for (const qn of questionNumbers) {
    const ans = answers.get(qn);
    if (ans?.trim()) mappedCount += 1;
  }
  const missingCount = Math.max(0, questionCount - mappedCount);

  let warning: string | null = null;
  if (detectedCount === 0) {
    warning = null;
  } else if (detectedCount < questionCount) {
    warning = `Only ${detectedCount} answer${detectedCount !== 1 ? "s" : ""} detected for ${questionCount} questions.`;
  } else if (detectedCount > questionCount) {
    warning = `${detectedCount} answers detected but exam has ${questionCount} questions.`;
  }

  return {
    answers,
    detectedCount,
    questionCount,
    mappedCount,
    missingCount,
    warning,
  };
}

export function distributeMarks(totalMarks: number, count: number): number[] {
  if (count <= 0) return [];
  const base = Math.round((totalMarks / count) * 10) / 10;
  const marks: number[] = [];
  let allocated = 0;
  for (let i = 1; i <= count; i++) {
    if (i === count) {
      marks.push(Math.round((totalMarks - allocated) * 10) / 10);
    } else {
      marks.push(base);
      allocated += base;
    }
  }
  return marks;
}

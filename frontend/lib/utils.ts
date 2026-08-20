import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export function formatCurrency(paise: number, currency = "INR"): string {
  const amount = paise / 100;
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency,
    minimumFractionDigits: 0,
  }).format(amount);
}

export function formatDate(dateStr?: string | Date | null): string {
  if (!dateStr) return "—";
  return new Intl.DateTimeFormat("en-IN", {
    day: "2-digit",
    month: "short",
    year: "numeric",
  }).format(new Date(dateStr));
}

export function formatRelativeTime(dateStr?: string | Date | null): string {
  if (!dateStr) return "—";
  const date = new Date(dateStr);
  const now  = new Date();
  const diff = now.getTime() - date.getTime();
  const mins = Math.floor(diff / 60_000);
  if (mins < 1)  return "Just now";
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24)  return `${hrs}h ago`;
  const days = Math.floor(hrs / 24);
  if (days < 7)  return `${days}d ago`;
  return formatDate(dateStr);
}

export function getGradeColor(grade: string): string {
  const map: Record<string, string> = {
    "A+": "text-emerald-600 dark:text-emerald-400",
    "A":  "text-green-600 dark:text-green-400",
    "B+": "text-lime-600 dark:text-lime-400",
    "B":  "text-yellow-600 dark:text-yellow-400",
    "C":  "text-orange-500 dark:text-orange-400",
    "D":  "text-red-500 dark:text-red-400",
    "F":  "text-red-700 dark:text-red-600",
  };
  return map[grade] ?? "text-gray-500";
}

export function getGradeBg(grade?: string | null): string {
  if (!grade) return "bg-gray-100 text-gray-800";
  const map: Record<string, string> = {
    "A+": "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/30 dark:text-emerald-400",
    "A":  "bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-400",
    "B+": "bg-lime-100 text-lime-800 dark:bg-lime-900/30 dark:text-lime-400",
    "B":  "bg-yellow-100 text-yellow-800 dark:bg-yellow-900/30 dark:text-yellow-400",
    "C":  "bg-orange-100 text-orange-800 dark:bg-orange-900/30 dark:text-orange-400",
    "D":  "bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-400",
    "F":  "bg-red-200 text-red-900 dark:bg-red-900/50 dark:text-red-300",
  };
  return map[grade] ?? "bg-gray-100 text-gray-800";
}

export function getStatusColor(status?: string | null): string {
  if (!status) return "bg-gray-100 text-gray-800 dark:bg-gray-800 dark:text-gray-300";
  const map: Record<string, string> = {
    completed:       "bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-400",
    uploaded:        "bg-blue-100 text-blue-800 dark:bg-blue-900/30 dark:text-blue-400",
    ocr_running:     "bg-yellow-100 text-yellow-800 dark:bg-yellow-900/30 dark:text-yellow-400",
    grading_running: "bg-purple-100 text-purple-800 dark:bg-purple-900/30 dark:text-purple-400",
    failed:          "bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-400",
    pending:         "bg-gray-100 text-gray-800 dark:bg-gray-800 dark:text-gray-300",
    active:          "bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-400",
    cancelled:       "bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-400",
    expired:         "bg-gray-100 text-gray-800 dark:bg-gray-800 dark:text-gray-300",
  };
  return map[status.toLowerCase()] ?? "bg-gray-100 text-gray-800";
}

export function truncate(str: string, n: number): string {
  return str.length > n ? str.slice(0, n - 1) + "…" : str;
}

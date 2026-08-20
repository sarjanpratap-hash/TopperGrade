/** Shared Recharts label/tooltip helpers with strict typing. */

export interface GradeChartDatum {
  grade: string;
  count: number;
  percentage: number;
  color?: string;
}

export function pieGradeLabel(entry: GradeChartDatum): string {
  return `${entry.grade} ${entry.percentage.toFixed(0)}%`;
}

export function formatInrPaise(value: number | string): string {
  const n = typeof value === "number" ? value : Number(value);
  return `₹${(n / 100).toLocaleString("en-IN")}`;
}

"use client";

import { cn } from "@/lib/utils";
import { CheckCircle2 } from "lucide-react";

export type UploadWorkflowStep = 1 | 2 | 3 | 4;

const STEPS: Array<{ n: UploadWorkflowStep; label: string }> = [
  { n: 1, label: "Question Paper" },
  { n: 2, label: "Answer Key" },
  { n: 3, label: "Student Sheets" },
  { n: 4, label: "Review" },
];

interface WorkflowStepperProps {
  current: UploadWorkflowStep;
  className?: string;
}

export function WorkflowStepper({ current, className }: WorkflowStepperProps) {
  return (
    <nav aria-label="Upload workflow" className={cn("w-full", className)}>
      <ol className="flex flex-wrap items-center gap-x-1 gap-y-2">
        {STEPS.map((step, idx) => {
          const done = current > step.n;
          const active = current === step.n;
          return (
            <li key={step.n} className="flex items-center gap-1.5">
              {idx > 0 && (
                <span
                  className={cn(
                    "hidden sm:block w-6 h-px mx-1",
                    done ? "bg-primary/50" : "bg-border",
                  )}
                  aria-hidden
                />
              )}
              <span
                className={cn(
                  "flex items-center gap-2 text-sm font-medium whitespace-nowrap",
                  active && "text-foreground",
                  done && "text-primary",
                  !active && !done && "text-muted-foreground",
                )}
              >
                {done ? (
                  <CheckCircle2 className="h-5 w-5 text-primary shrink-0" />
                ) : (
                  <span
                    className={cn(
                      "h-6 w-6 rounded-full flex items-center justify-center text-xs font-bold shrink-0",
                      active
                        ? "bg-primary text-primary-foreground"
                        : "border-2 border-muted-foreground/40 text-muted-foreground",
                    )}
                  >
                    {step.n}
                  </span>
                )}
                <span className={cn(active && "font-semibold")}>{step.label}</span>
              </span>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

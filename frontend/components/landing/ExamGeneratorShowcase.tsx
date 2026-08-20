"use client";

import { useState } from "react";
import { ChevronRight, Wand2 } from "lucide-react";
import { SectionHeading } from "./SectionHeading";
import { EXAM_WORKFLOW } from "./landing-data";
import { cn } from "@/lib/utils";

export function ExamGeneratorShowcase() {
  const [active, setActive] = useState(0);

  return (
    <section className="py-20 sm:py-28 bg-muted/30">
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        <SectionHeading
          badge="AI Exam Generator"
          title="Create original papers in minutes, not days"
          subtitle="Upload syllabus, optionally reference previous papers for pattern, and generate professional assessments with full control."
          className="mb-14"
        />

        <div className="grid lg:grid-cols-2 gap-10 items-center">
          <div className="space-y-2">
            {EXAM_WORKFLOW.map((step, i) => (
              <button
                key={step}
                type="button"
                onClick={() => setActive(i)}
                className={cn(
                  "flex w-full items-center gap-3 rounded-xl px-4 py-3.5 text-left text-sm transition-all",
                  active === i
                    ? "bg-primary text-primary-foreground shadow-md"
                    : "bg-card border hover:border-primary/30",
                )}
              >
                <span
                  className={cn(
                    "flex h-7 w-7 shrink-0 items-center justify-center rounded-lg text-xs font-bold",
                    active === i ? "bg-white/20" : "bg-muted",
                  )}
                >
                  {i + 1}
                </span>
                <span className="font-medium">{step}</span>
                <ChevronRight className={cn("h-4 w-4 ml-auto", active === i ? "opacity-80" : "opacity-40")} />
              </button>
            ))}
          </div>

          <div className="rounded-2xl border bg-card shadow-xl overflow-hidden">
            <div className="border-b px-5 py-3 flex items-center gap-2 bg-muted/40">
              <Wand2 className="h-4 w-4 text-primary" />
              <span className="text-sm font-medium">Paper Generator — Step {active + 1}</span>
            </div>
            <div className="p-6 min-h-[280px]">
              <div className="rounded-xl border p-4 mb-4 bg-muted/20">
                <p className="text-xs text-muted-foreground mb-1">Current step</p>
                <p className="font-semibold">{EXAM_WORKFLOW[active]}</p>
              </div>
              <div className="space-y-3 text-sm">
                <div className="flex justify-between py-2 border-b">
                  <span className="text-muted-foreground">Exam type</span>
                  <span className="font-medium">Unit Test</span>
                </div>
                <div className="flex justify-between py-2 border-b">
                  <span className="text-muted-foreground">Difficulty</span>
                  <span className="font-medium">Balanced</span>
                </div>
                <div className="flex justify-between py-2 border-b">
                  <span className="text-muted-foreground">Questions</span>
                  <span className="font-medium">19 · 100 marks</span>
                </div>
                <div className="flex justify-between py-2">
                  <span className="text-muted-foreground">Status</span>
                  <span className="text-emerald-600 font-medium">Ready to export</span>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}

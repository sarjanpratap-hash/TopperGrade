import { SectionHeading } from "./SectionHeading";
import { Badge } from "@/components/ui/badge";

export function GradingShowcase() {
  return (
    <section className="py-20 sm:py-28">
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        <SectionHeading
          badge="AI Grading"
          title="Beautiful grading interface teachers actually enjoy"
          subtitle="Review extracted text, AI marks, confidence scores, and make corrections — all in one premium workspace."
          className="mb-14"
        />

        <div className="rounded-2xl border bg-card shadow-2xl overflow-hidden">
          <div className="grid lg:grid-cols-5 divide-y lg:divide-y-0 lg:divide-x">
            <div className="lg:col-span-2 p-5 bg-muted/20">
              <p className="text-xs font-medium text-muted-foreground mb-3">Answer Sheet Preview</p>
              <div className="aspect-[3/4] rounded-xl border bg-white dark:bg-muted/40 p-4 text-xs leading-relaxed text-muted-foreground font-mono">
                <p>Q1. Define photosynthesis.</p>
                <p className="mt-3 italic">Student answer:</p>
                <p className="mt-1">Photosynthesis is the process by which green plants convert sunlight, water and CO₂ into glucose and oxygen...</p>
              </div>
            </div>

            <div className="lg:col-span-3 p-5 space-y-4">
              <div className="flex items-center justify-between">
                <h3 className="font-semibold">Question 1 — Short Answer</h3>
                <Badge variant="outline" className="text-emerald-600 border-emerald-200">92% confidence</Badge>
              </div>

              <div className="grid sm:grid-cols-2 gap-3">
                <div className="rounded-xl border p-3">
                  <p className="text-[10px] uppercase tracking-wide text-muted-foreground mb-1">Extracted Text</p>
                  <p className="text-xs leading-relaxed">Photosynthesis is the process by which green plants convert sunlight...</p>
                </div>
                <div className="rounded-xl border p-3">
                  <p className="text-[10px] uppercase tracking-wide text-muted-foreground mb-1">Model Answer</p>
                  <p className="text-xs leading-relaxed">Process converting light energy to chemical energy in chloroplasts...</p>
                </div>
              </div>

              <div className="rounded-xl border p-4 bg-muted/20">
                <div className="flex justify-between items-center mb-2">
                  <span className="text-sm font-medium">Rubric Match</span>
                  <span className="text-lg font-bold text-primary">4 / 5</span>
                </div>
                <div className="h-2 rounded-full bg-muted overflow-hidden">
                  <div className="h-full w-[80%] rounded-full gradient-brand" />
                </div>
                <p className="text-xs text-muted-foreground mt-2">Keywords matched: chlorophyll, glucose, oxygen, sunlight</p>
              </div>

              <div className="flex gap-2">
                <button type="button" className="flex-1 rounded-lg border py-2 text-xs font-medium hover:bg-muted transition-colors">
                  Adjust marks
                </button>
                <button type="button" className="flex-1 rounded-lg gradient-brand py-2 text-xs font-medium text-white">
                  Approve & next
                </button>
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}

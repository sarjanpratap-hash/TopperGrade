import { X, Check } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { SectionHeading } from "./SectionHeading";
import { COMPARISON } from "./landing-data";

export function WhyChoose() {
  return (
    <section id="about" className="py-20 sm:py-28 scroll-mt-20">
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        <SectionHeading
          badge="Why TopperGrade"
          title="Traditional grading vs. AI-powered teaching"
          subtitle="See how educators save time, improve consistency, and unlock insights they never had before."
          className="mb-14"
        />

        <div className="grid md:grid-cols-2 gap-6 max-w-4xl mx-auto">
          <Card className="border-dashed bg-muted/30">
            <CardContent className="p-6">
              <h3 className="font-semibold text-lg mb-5 text-muted-foreground">Traditional Method</h3>
              <ul className="space-y-3">
                {COMPARISON.traditional.map((item) => (
                  <li key={item} className="flex items-start gap-3 text-sm text-muted-foreground">
                    <X className="h-4 w-4 text-destructive/70 shrink-0 mt-0.5" />
                    {item}
                  </li>
                ))}
              </ul>
            </CardContent>
          </Card>

          <Card className="border-primary/30 bg-gradient-to-br from-primary/5 to-purple-500/5 shadow-lg">
            <CardContent className="p-6">
              <h3 className="font-semibold text-lg mb-5 gradient-text">TopperGrade AI</h3>
              <ul className="space-y-3">
                {COMPARISON.toppergrade.map((item) => (
                  <li key={item} className="flex items-start gap-3 text-sm">
                    <Check className="h-4 w-4 text-primary shrink-0 mt-0.5" />
                    {item}
                  </li>
                ))}
              </ul>
            </CardContent>
          </Card>
        </div>
      </div>
    </section>
  );
}

import { SectionHeading } from "./SectionHeading";
import { HOW_IT_WORKS } from "./landing-data";

export function HowItWorks() {
  return (
    <section id="how-it-works" className="py-20 sm:py-28 bg-muted/30 scroll-mt-20">
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        <SectionHeading
          badge="How It Works"
          title="From syllabus to graded results in four steps"
          subtitle="A streamlined workflow designed for teachers — no technical setup required."
          className="mb-16"
        />

        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-8">
          {HOW_IT_WORKS.map((step, i) => (
            <div key={step.step} className="relative group">
              {i < HOW_IT_WORKS.length - 1 && (
                <div className="hidden lg:block absolute top-10 left-[calc(50%+2.5rem)] w-[calc(100%-5rem)] h-px bg-gradient-to-r from-primary/40 to-transparent" />
              )}
              <div className="text-center">
                <div className="relative mx-auto mb-5">
                  <div className="h-20 w-20 mx-auto rounded-2xl gradient-brand flex items-center justify-center shadow-lg shadow-brand-600/20 transition-transform group-hover:scale-105">
                    <step.icon className="h-8 w-8 text-white" />
                  </div>
                  <span className="absolute -top-2 -right-2 lg:right-[calc(50%-3rem)] h-7 w-7 rounded-full bg-background border-2 border-primary text-xs font-bold flex items-center justify-center text-primary">
                    {step.step}
                  </span>
                </div>
                <h3 className="font-semibold text-lg mb-2">{step.title}</h3>
                <p className="text-sm text-muted-foreground leading-relaxed">{step.desc}</p>
              </div>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}

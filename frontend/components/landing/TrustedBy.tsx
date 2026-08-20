import { TRUSTED_BY } from "./landing-data";

export function TrustedBy() {
  return (
    <section className="py-12 border-y bg-muted/20">
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        <p className="text-center text-xs font-semibold uppercase tracking-widest text-muted-foreground mb-8">
          Trusted by educators at
        </p>
        <div className="flex flex-wrap justify-center gap-3 sm:gap-4">
          {TRUSTED_BY.map((name) => (
            <div
              key={name}
              className="px-5 py-2.5 rounded-full border bg-card/80 text-sm font-medium text-muted-foreground hover:text-foreground hover:border-primary/30 transition-colors"
            >
              {name}
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}

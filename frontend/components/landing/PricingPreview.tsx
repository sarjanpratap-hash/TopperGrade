import Link from "next/link";
import { Check } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { SectionHeading } from "./SectionHeading";
import { PRICING } from "./landing-data";
import { cn } from "@/lib/utils";

export function PricingPreview() {
  return (
    <section id="pricing" className="py-20 sm:py-28 bg-muted/30 scroll-mt-20">
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        <SectionHeading
          badge="Pricing"
          title="Plans that scale with your institution"
          subtitle="Start free, upgrade when you're ready. No hidden fees."
          className="mb-14"
        />

        <div className="grid md:grid-cols-3 gap-6 max-w-5xl mx-auto">
          {PRICING.map((plan) => (
            <Card
              key={plan.name}
              className={cn(
                "relative card-hover overflow-hidden",
                plan.highlighted && "border-primary shadow-xl shadow-primary/10 scale-[1.02]",
              )}
            >
              {plan.highlighted && (
                <Badge className="absolute top-4 right-4 gradient-brand border-0">Recommended</Badge>
              )}
              <CardContent className="p-6 flex flex-col h-full">
                <h3 className="font-semibold text-lg">{plan.name}</h3>
                <div className="mt-3 mb-2">
                  <span className="text-4xl font-bold">{plan.price}</span>
                  {plan.period && (
                    <span className="text-sm text-muted-foreground ml-1">{plan.period}</span>
                  )}
                </div>
                <p className="text-sm text-muted-foreground mb-6">{plan.desc}</p>
                <ul className="space-y-2.5 mb-8 flex-1">
                  {plan.features.map((f) => (
                    <li key={f} className="flex items-center gap-2 text-sm">
                      <Check className="h-4 w-4 text-primary shrink-0" />
                      {f}
                    </li>
                  ))}
                </ul>
                <Link href={plan.name === "Enterprise" ? "/pricing" : "/signup"}>
                  <Button
                    variant={plan.highlighted ? "gradient" : "outline"}
                    className="w-full"
                  >
                    {plan.cta}
                  </Button>
                </Link>
              </CardContent>
            </Card>
          ))}
        </div>

        <p className="text-center mt-8 text-sm text-muted-foreground">
          <Link href="/pricing" className="text-primary hover:underline font-medium">
            View full pricing details →
          </Link>
        </p>
      </div>
    </section>
  );
}

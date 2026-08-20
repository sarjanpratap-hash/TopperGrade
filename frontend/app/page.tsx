import dynamic from "next/dynamic";
import { Navbar } from "@/components/layout/Navbar";
import { LandingHero } from "@/components/landing/LandingHero";
import { TrustedBy } from "@/components/landing/TrustedBy";
import { FeatureHighlights } from "@/components/landing/FeatureHighlights";
import { HowItWorks } from "@/components/landing/HowItWorks";
import { WhyChoose } from "@/components/landing/WhyChoose";
import { GradingShowcase } from "@/components/landing/GradingShowcase";
import { Testimonials } from "@/components/landing/Testimonials";
import { PricingPreview } from "@/components/landing/PricingPreview";
import { FAQ } from "@/components/landing/FAQ";
import { FinalCTA } from "@/components/landing/FinalCTA";
import { LandingFooter } from "@/components/landing/LandingFooter";

const ExamGeneratorShowcase = dynamic(
  () => import("@/components/landing/ExamGeneratorShowcase").then((m) => m.ExamGeneratorShowcase),
  { loading: () => <div className="h-96 animate-pulse bg-muted/30 rounded-2xl mx-auto max-w-7xl" /> },
);

const AnalyticsPreview = dynamic(
  () => import("@/components/landing/AnalyticsPreview").then((m) => m.AnalyticsPreview),
  { loading: () => <div className="h-96 animate-pulse bg-muted/30 rounded-2xl mx-auto max-w-7xl" /> },
);

export default function LandingPage() {
  return (
    <div className="min-h-screen bg-background">
      <Navbar />
      <main>
        <LandingHero />
        <TrustedBy />
        <FeatureHighlights />
        <HowItWorks />
        <WhyChoose />
        <ExamGeneratorShowcase />
        <GradingShowcase />
        <AnalyticsPreview />
        <Testimonials />
        <PricingPreview />
        <FAQ />
        <FinalCTA />
      </main>
      <LandingFooter />
    </div>
  );
}

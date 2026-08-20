import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { Button } from "@/components/ui/button";

export function FinalCTA() {
  return (
    <section className="py-20 sm:py-28">
      <div className="mx-auto max-w-4xl px-4 sm:px-6 lg:px-8">
        <div className="relative overflow-hidden rounded-3xl gradient-brand p-10 sm:p-14 text-center shadow-2xl shadow-brand-600/30">
          <div className="absolute inset-0 bg-[radial-gradient(circle_at_top_right,rgba(255,255,255,0.15),transparent_50%)]" />
          <div className="relative">
            <h2 className="text-3xl sm:text-4xl font-bold text-white text-balance">
              Ready to Transform the Way You Teach?
            </h2>
            <p className="mt-4 text-lg text-blue-100 max-w-2xl mx-auto text-balance">
              Join educators using AI to save time, improve assessments, and create better learning experiences.
            </p>
            <div className="mt-8 flex flex-col sm:flex-row gap-4 justify-center">
              <Link href="/signup">
                <Button size="xl" className="bg-white text-brand-700 hover:bg-blue-50 w-full sm:w-auto shadow-lg">
                  Start Free <ArrowRight className="h-4 w-4" />
                </Button>
              </Link>
              <Link href="/pricing">
                <Button
                  size="xl"
                  variant="outline"
                  className="border-white/40 text-white hover:bg-white/10 w-full sm:w-auto"
                >
                  Book a Demo
                </Button>
              </Link>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}

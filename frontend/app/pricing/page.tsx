"use client";

import { useState } from "react";
import Link from "next/link";
import { CheckCircle, XCircle, Zap, ArrowRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Navbar } from "@/components/layout/Navbar";
import { cn } from "@/lib/utils";

type Interval = "monthly" | "annual";

const plans = [
  {
    id:           "free",
    name:         "Free",
    monthly:      0,
    annual:       0,
    description:  "Perfect for trying out TopperGrade.",
    badge:        null,
    highlight:    false,
    features: [
      { label: "10 answer sheets / month",       included: true  },
      { label: "Basic OCR (printed text)",       included: true  },
      { label: "AI grading (limited)",            included: true  },
      { label: "Email results",                  included: false },
      { label: "Excel export",                   included: false },
      { label: "Bulk upload",                    included: false },
      { label: "Analytics dashboard",            included: false },
      { label: "Priority support",               included: false },
    ],
  },
  {
    id:           "basic",
    name:         "Basic",
    monthly:      499,
    annual:       4_299,
    description:  "For individual teachers and small schools.",
    badge:        "Most Popular",
    highlight:    true,
    features: [
      { label: "500 answer sheets / month",      included: true  },
      { label: "OCR + AI evaluation",            included: true  },
      { label: "Email results to students",      included: true  },
      { label: "Excel & CSV export",             included: true  },
      { label: "Performance analytics",          included: true  },
      { label: "Bulk upload",                    included: false },
      { label: "Advanced analytics",             included: false },
      { label: "Priority support",               included: false },
    ],
  },
  {
    id:           "pro",
    name:         "Pro",
    monthly:      1_999,
    annual:       17_999,
    description:  "For institutions grading at scale.",
    badge:        null,
    highlight:    false,
    features: [
      { label: "Unlimited answer sheets",        included: true  },
      { label: "OCR + AI evaluation",            included: true  },
      { label: "Email results + PDF attach",     included: true  },
      { label: "Excel, CSV, PDF export",         included: true  },
      { label: "Full analytics + charts",        included: true  },
      { label: "Bulk upload (ZIP)",              included: true  },
      { label: "Admin panel & reports",          included: true  },
      { label: "Priority support + SLA",         included: true  },
    ],
  },
];

const faqs = [
  { q: "Can I upgrade or downgrade anytime?",             a: "Yes. Changes take effect from your next billing cycle." },
  { q: "Is there a long-term contract?",                  a: "No contracts. Cancel anytime from your subscription page." },
  { q: "What file formats are supported?",               a: "PDF, PNG, JPG, JPEG. Up to 50 MB per file, 200 files per batch." },
  { q: "Is my data secure?",                             a: "All data is encrypted at rest and in transit. We never share your data." },
  { q: "Do you support Hindi answer sheets?",            a: "Yes — PaddleOCR supports Hindi and mixed Hindi/English papers." },
];

export default function PricingPage() {
  const [interval, setInterval] = useState<Interval>("monthly");

  return (
    <div className="min-h-screen bg-background">
      <Navbar />

      {/* Hero */}
      <div className="py-16 text-center px-4">
        <Badge className="mb-4 bg-brand-50 text-brand-700 border-brand-200 dark:bg-brand-900/20 dark:text-brand-300">
          <Zap className="h-3 w-3 mr-1" /> Simple, transparent pricing
        </Badge>
        <h1 className="text-4xl sm:text-5xl font-extrabold tracking-tight mb-4">
          Choose your <span className="gradient-text">plan</span>
        </h1>
        <p className="text-muted-foreground max-w-xl mx-auto mb-8">
          No hidden fees. Cancel anytime. All plans include 10 free sheets to get started.
        </p>

        {/* Toggle */}
        <div className="inline-flex rounded-xl border bg-muted p-1 gap-1">
          {(["monthly", "annual"] as Interval[]).map((iv) => (
            <button
              key={iv}
              onClick={() => setInterval(iv)}
              className={cn(
                "px-4 py-1.5 text-sm font-medium rounded-lg transition-all",
                interval === iv
                  ? "bg-background shadow text-foreground"
                  : "text-muted-foreground hover:text-foreground"
              )}
            >
              {iv === "monthly" ? "Monthly" : "Annual"}{" "}
              {iv === "annual" && <span className="text-emerald-600 font-semibold text-xs ml-1">save 25%</span>}
            </button>
          ))}
        </div>
      </div>

      {/* Plans */}
      <div className="mx-auto max-w-6xl px-4 sm:px-6 pb-20">
        <div className="grid grid-cols-1 md:grid-cols-3 gap-6 lg:gap-8 items-stretch">
          {plans.map((plan) => {
            const price = interval === "monthly" ? plan.monthly : plan.annual;
            const period = interval === "monthly" ? "/month" : "/year";
            return (
              <Card
                key={plan.id}
                className={cn(
                  "relative flex flex-col",
                  plan.highlight
                    ? "border-primary ring-2 ring-primary/20 shadow-xl"
                    : "shadow-sm card-hover"
                )}
              >
                {plan.badge && (
                  <div className="absolute -top-3 left-1/2 -translate-x-1/2">
                    <Badge className="gradient-brand text-white border-0 px-3 py-1 shadow">
                      {plan.badge}
                    </Badge>
                  </div>
                )}

                <CardHeader className="pt-8">
                  <p className="text-sm font-semibold text-muted-foreground uppercase tracking-wider">{plan.name}</p>
                  <div className="flex items-end gap-1 mt-2">
                    {price === 0 ? (
                      <span className="text-4xl font-extrabold">Free</span>
                    ) : (
                      <>
                        <span className="text-3xl font-bold text-muted-foreground">₹</span>
                        <span className="text-4xl font-extrabold">{price.toLocaleString("en-IN")}</span>
                        <span className="text-muted-foreground pb-1">{period}</span>
                      </>
                    )}
                  </div>
                  <p className="text-sm text-muted-foreground mt-1">{plan.description}</p>
                </CardHeader>

                <CardContent className="flex-1 flex flex-col">
                  <ul className="space-y-3 flex-1">
                    {plan.features.map((f) => (
                      <li key={f.label} className="flex items-start gap-3">
                        {f.included ? (
                          <CheckCircle className="h-4 w-4 text-emerald-500 mt-0.5 flex-shrink-0" />
                        ) : (
                          <XCircle className="h-4 w-4 text-muted-foreground/40 mt-0.5 flex-shrink-0" />
                        )}
                        <span className={cn("text-sm", !f.included && "text-muted-foreground/60")}>{f.label}</span>
                      </li>
                    ))}
                  </ul>

                  <div className="mt-6">
                    <Link href={plan.id === "free" ? "/signup" : "/signup"}>
                      <Button
                        variant={plan.highlight ? "gradient" : "outline"}
                        size="lg"
                        className="w-full"
                      >
                        {plan.id === "free" ? "Get Started Free" : `Start ${plan.name}`}
                        <ArrowRight className="h-4 w-4 ml-1" />
                      </Button>
                    </Link>
                  </div>
                </CardContent>
              </Card>
            );
          })}
        </div>

        {/* Enterprise */}
        <div className="mt-8 rounded-2xl border bg-card p-6 sm:p-8 flex flex-col sm:flex-row items-center justify-between gap-4">
          <div>
            <p className="font-bold text-lg">Enterprise</p>
            <p className="text-muted-foreground text-sm mt-1">
              Unlimited everything · Custom SLA · Dedicated support · On-premise option
            </p>
          </div>
          <Link href="mailto:enterprise@toppergrade.in">
            <Button variant="gradient" size="lg">Contact Sales</Button>
          </Link>
        </div>

        {/* FAQs */}
        <div className="mt-20">
          <h2 className="text-2xl font-bold text-center mb-8">Frequently asked questions</h2>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {faqs.map((f) => (
              <div key={f.q} className="rounded-xl border bg-card p-5">
                <p className="font-semibold text-sm mb-1.5">{f.q}</p>
                <p className="text-sm text-muted-foreground">{f.a}</p>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

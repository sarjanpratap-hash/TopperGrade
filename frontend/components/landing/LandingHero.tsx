"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { ArrowRight, Play, CheckCircle2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { HERO_HEADLINES, HERO_FEATURES, STATS } from "./landing-data";

function DashboardPreview() {
  return (
    <div className="relative mx-auto w-full max-w-lg lg:max-w-none animate-float">
      <div className="absolute -inset-4 rounded-3xl bg-gradient-to-br from-brand-500/20 via-purple-500/10 to-transparent blur-2xl" />
      <div className="relative rounded-2xl border bg-card/90 backdrop-blur-xl shadow-2xl shadow-brand-600/10 overflow-hidden">
        <div className="flex items-center gap-2 border-b px-4 py-3 bg-muted/40">
          <div className="flex gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full bg-red-400/80" />
            <span className="h-2.5 w-2.5 rounded-full bg-amber-400/80" />
            <span className="h-2.5 w-2.5 rounded-full bg-emerald-400/80" />
          </div>
          <span className="text-[10px] text-muted-foreground ml-2">TopperGrade Dashboard</span>
        </div>
        <div className="p-4 space-y-3">
          <div className="grid grid-cols-3 gap-2">
            {["Graded", "Pending", "Avg Score"].map((label, i) => (
              <div key={label} className="rounded-xl bg-muted/50 p-3">
                <p className="text-[10px] text-muted-foreground">{label}</p>
                <p className="text-lg font-bold mt-1">{["186", "14", "78%"][i]}</p>
              </div>
            ))}
          </div>
          <div className="rounded-xl border p-3 space-y-2">
            <div className="flex justify-between text-xs">
              <span className="font-medium">Class 10 — Mathematics</span>
              <span className="text-emerald-600 font-medium">+12%</span>
            </div>
            <div className="h-2 rounded-full bg-muted overflow-hidden">
              <div className="h-full w-[78%] rounded-full gradient-brand" />
            </div>
            <div className="flex gap-1 h-16 items-end">
              {[40, 65, 55, 80, 72, 90, 68].map((h, i) => (
                <div
                  key={i}
                  className="flex-1 rounded-t bg-primary/20"
                  style={{ height: `${h}%` }}
                />
              ))}
            </div>
          </div>
          <div className="rounded-xl border p-3">
            <p className="text-xs font-medium mb-2">Recent AI Evaluations</p>
            {["Rahul K. — 42/50", "Sneha M. — 38/50", "Amit P. — 45/50"].map((row) => (
              <div key={row} className="flex items-center justify-between py-1.5 text-xs border-b last:border-0">
                <span>{row}</span>
                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500" />
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

export function LandingHero() {
  const [headlineIdx, setHeadlineIdx] = useState(0);
  const [visible, setVisible] = useState(true);

  useEffect(() => {
    const interval = setInterval(() => {
      setVisible(false);
      setTimeout(() => {
        setHeadlineIdx((i) => (i + 1) % HERO_HEADLINES.length);
        setVisible(true);
      }, 300);
    }, 4500);
    return () => clearInterval(interval);
  }, []);

  return (
    <section className="relative overflow-hidden pt-16 pb-20 sm:pt-24 sm:pb-28">
      <div className="absolute inset-0 -z-10">
        <div className="absolute inset-0 bg-gradient-to-b from-brand-50/80 via-background to-background dark:from-brand-950/30" />
        <div className="absolute top-0 left-1/2 -translate-x-1/2 w-[800px] h-[500px] bg-primary/10 rounded-full blur-3xl" />
        <div className="absolute bottom-0 right-0 w-[400px] h-[400px] bg-purple-500/10 rounded-full blur-3xl" />
      </div>

      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        <div className="grid lg:grid-cols-2 gap-12 lg:gap-16 items-center">
          <div className="text-center lg:text-left">
            <Badge className="mb-6 border-primary/20 bg-primary/5 text-primary">
              AI-Powered Education Platform
            </Badge>

            <h1
              className={`text-4xl sm:text-5xl lg:text-6xl font-extrabold tracking-tight leading-[1.1] transition-opacity duration-300 ${
                visible ? "opacity-100" : "opacity-0"
              }`}
            >
              <span className="gradient-text">{HERO_HEADLINES[headlineIdx]}</span>
            </h1>

            <p className="mt-6 text-lg text-muted-foreground leading-relaxed max-w-xl mx-auto lg:mx-0">
              Upload answer sheets, generate professional question papers, analyze student
              performance, and automate grading—all from one AI-powered platform.
            </p>

            <div className="mt-8 flex flex-col sm:flex-row gap-3 justify-center lg:justify-start">
              <Link href="/signup">
                <Button variant="gradient" size="xl" className="w-full sm:w-auto shadow-lg shadow-brand-600/25">
                  Start Free <ArrowRight className="h-4 w-4" />
                </Button>
              </Link>
              <Button variant="outline" size="xl" className="w-full sm:w-auto gap-2 glass">
                <Play className="h-4 w-4" /> Watch Demo
              </Button>
            </div>

            <p className="mt-4 text-sm text-muted-foreground">
              No credit card required · 10 sheets free forever
            </p>

            <div className="mt-8 flex flex-wrap gap-4 justify-center lg:justify-start">
              {HERO_FEATURES.map((f) => (
                <div key={f.text} className="flex items-center gap-2 text-sm text-muted-foreground">
                  <f.icon className="h-4 w-4 text-primary" />
                  {f.text}
                </div>
              ))}
            </div>

            <div className="mt-10 grid grid-cols-2 sm:grid-cols-4 gap-3">
              {STATS.map((s) => (
                <div key={s.label} className="rounded-xl border bg-card/60 backdrop-blur p-3 text-center lg:text-left">
                  <p className="text-xl sm:text-2xl font-bold gradient-text">{s.value}</p>
                  <p className="text-[11px] sm:text-xs text-muted-foreground mt-0.5">{s.label}</p>
                </div>
              ))}
            </div>
          </div>

          <DashboardPreview />
        </div>
      </div>
    </section>
  );
}

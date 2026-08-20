"use client";

import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import {
  CheckCircle, XCircle, Zap, CreditCard, Calendar, AlertTriangle, ArrowRight
} from "lucide-react";
import { subscriptionApi } from "@/lib/api";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { cn, formatDate } from "@/lib/utils";
import type { Subscription, Plan, PlanTier } from "@/lib/types";

function UsageBar({ used, limit, label }: { used: number; limit: number; label: string }) {
  const pct = limit === 0 ? 0 : Math.min(100, (used / limit) * 100);
  const color = pct > 90 ? "bg-destructive" : pct > 70 ? "bg-amber-500" : "bg-primary";
  return (
    <div>
      <div className="flex justify-between text-xs mb-1">
        <span className="text-muted-foreground">{label}</span>
        <span className="font-medium">{used.toLocaleString()} / {limit === -1 ? "∞" : limit.toLocaleString()}</span>
      </div>
      <div className="h-2 rounded-full bg-muted overflow-hidden">
        <div className={cn("h-full rounded-full transition-all", color)} style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
}

export default function SubscriptionPage() {
  const qc = useQueryClient();
  const [selectedPlan, setSelectedPlan] = useState<PlanTier | null>(null);

  const { data: current, isLoading } = useQuery<Subscription>({
    queryKey: ["subscription-current"],
    queryFn:  () => subscriptionApi.current().then((r) => r.data),
  });

  const { data: plansData } = useQuery<{ plans: Plan[] }>({
    queryKey: ["subscription-plans"],
    queryFn:  () => subscriptionApi.plans().then((r) => r.data),
  });

  const upgradeMutation = useMutation({
    mutationFn: (tier: PlanTier) =>
      subscriptionApi.upgrade({ target_tier: tier, billing_interval: "monthly" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["subscription-current"] });
      setSelectedPlan(null);
    },
  });

  const cancelMutation = useMutation({
    mutationFn: () => subscriptionApi.cancel({ reason: "User requested cancellation" }),
    onSuccess:  () => qc.invalidateQueries({ queryKey: ["subscription-current"] }),
  });

  const plans: Plan[] = plansData?.plans ?? [];
  const usage = current?.usage;

  return (
    <DashboardLayout title="Subscription">
      <div className="max-w-4xl mx-auto space-y-6">

        {/* Current plan */}
        <Card className="gradient-brand text-white overflow-hidden">
          <CardContent className="p-6">
            <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-4">
              <div>
                <p className="text-white/70 text-sm">Current Plan</p>
                <h2 className="text-3xl font-extrabold mt-1">{current?.plan?.name ?? "Free"}</h2>
                <p className="text-white/70 text-sm mt-1">
                  {current ? `${current.billing_interval === "monthly" ? "Monthly" : "Annual"} billing` : "No active plan"}
                </p>
              </div>
              <Badge className="bg-white/20 text-white border-white/30 self-start">
                {current?.status ?? "inactive"}
              </Badge>
            </div>

            {usage && (
              <div className="mt-6 grid grid-cols-1 sm:grid-cols-3 gap-4">
                <div className="rounded-xl bg-white/10 p-3">
                  <p className="text-xs text-white/70">Answer Sheets</p>
                  <p className="font-bold">{usage.answer_sheets_used} / {usage.answer_sheets_limit === -1 ? "∞" : usage.answer_sheets_limit}</p>
                </div>
                <div className="rounded-xl bg-white/10 p-3">
                  <p className="text-xs text-white/70">Billing Cycle Ends</p>
                  <p className="font-bold">{formatDate(usage.billing_cycle_end)}</p>
                </div>
                <div className="rounded-xl bg-white/10 p-3">
                  <p className="text-xs text-white/70">Days Remaining</p>
                  <p className="font-bold">{usage.days_remaining} days</p>
                </div>
              </div>
            )}
          </CardContent>
        </Card>

        {/* Usage meters */}
        {usage && (
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Usage This Billing Cycle</CardTitle>
            </CardHeader>
            <CardContent className="space-y-4">
              <UsageBar used={usage.answer_sheets_used ?? 0}    limit={usage.answer_sheets_limit ?? 0}    label="Answer Sheets" />
              <UsageBar used={usage.ocr_calls_used ?? 0}        limit={usage.ocr_calls_limit ?? 0}        label="OCR Calls" />
              <UsageBar used={usage.ai_grading_calls_used ?? 0} limit={usage.ai_grading_calls_limit ?? 0} label="AI Grading Calls" />
            </CardContent>
          </Card>
        )}

        {/* Available plans */}
        {plans.length > 0 && (
          <div>
            <h3 className="font-semibold mb-4">Upgrade Your Plan</h3>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
              {plans.map((plan) => {
                const isCurrent = current?.plan?.tier === plan.tier;
                return (
                  <Card
                    key={plan.id}
                    className={cn(
                      "relative transition-all",
                      isCurrent ? "border-primary ring-2 ring-primary/20" : "card-hover cursor-pointer"
                    )}
                    onClick={() => !isCurrent && setSelectedPlan(plan.tier)}
                  >
                    {isCurrent && (
                      <div className="absolute -top-2.5 left-1/2 -translate-x-1/2">
                        <Badge className="gradient-brand text-white border-0 text-xs px-2">Current Plan</Badge>
                      </div>
                    )}
                    <CardContent className="p-5 pt-6">
                      <h4 className="font-bold text-lg">{plan.name}</h4>
                      <div className="flex items-end gap-0.5 mt-2 mb-3">
                        <span className="text-sm text-muted-foreground">₹</span>
                        <span className="text-2xl font-extrabold">{((plan.price_monthly ?? plan.price_monthly_inr ?? 0) / 100).toLocaleString("en-IN")}</span>
                        <span className="text-muted-foreground text-sm pb-0.5">/mo</span>
                      </div>

                      <ul className="space-y-1.5 text-sm">
                        {[
                          `${plan.features?.answer_sheets_per_month === -1 ? "Unlimited" : plan.features?.answer_sheets_per_month ?? 0} sheets/month`,
                          plan.features?.bulk_upload_enabled ? "Bulk upload" : null,
                          plan.features?.export_enabled ? "Excel & PDF export" : null,
                          plan.features?.email_results_enabled ? "Email results" : null,
                          plan.features?.analytics_enabled ? "Analytics dashboard" : null,
                          plan.features?.priority_support ? "Priority support" : null,
                        ].filter(Boolean).map((feat) => (
                          <li key={feat} className="flex items-center gap-1.5">
                            <CheckCircle className="h-3.5 w-3.5 text-emerald-500 flex-shrink-0" />
                            {feat}
                          </li>
                        ))}
                      </ul>

                      {!isCurrent && (
                        <Button
                          variant={selectedPlan === plan.tier ? "gradient" : "outline"}
                          size="sm"
                          className="w-full mt-4"
                          loading={upgradeMutation.isPending && selectedPlan === plan.tier}
                          onClick={(e) => { e.stopPropagation(); upgradeMutation.mutate(plan.tier); }}
                        >
                          Upgrade <ArrowRight className="h-3.5 w-3.5 ml-1" />
                        </Button>
                      )}
                    </CardContent>
                  </Card>
                );
              })}
            </div>
          </div>
        )}

        {/* Cancel */}
        {current && current.status === "active" && current.plan?.tier !== "free" && (
          <Card className="border-destructive/30">
            <CardContent className="p-5 flex items-center justify-between gap-4">
              <div>
                <p className="font-semibold text-sm text-destructive flex items-center gap-1.5">
                  <AlertTriangle className="h-4 w-4" /> Cancel Subscription
                </p>
                <p className="text-xs text-muted-foreground mt-0.5">
                  You&apos;ll keep access until {formatDate(current.billing_cycle_end)}.
                </p>
              </div>
              <Button
                variant="destructive"
                size="sm"
                loading={cancelMutation.isPending}
                onClick={() => cancelMutation.mutate()}
              >
                Cancel
              </Button>
            </CardContent>
          </Card>
        )}
      </div>
    </DashboardLayout>
  );
}

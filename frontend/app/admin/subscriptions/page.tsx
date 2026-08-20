"use client";

/**
 * frontend/app/admin/subscriptions/page.tsx
 *
 * Admin Subscription Management page.
 *
 * Features:
 *   • Plan cards (Free / Basic / Pro / Enterprise) with feature lists
 *   • Active subscriptions table with plan, status, billing, usage
 *   • Filter by plan tier and status
 *   • Pagination
 *
 * APIs:
 *   GET /api/v1/subscription/plans
 *   GET /api/v1/admin/users (for subscription rows — stub)
 *
 * NOTE: Replace mock data with real API calls.
 */

import { useMemo, useState } from "react";
import Link from "next/link";

// ─── Types ────────────────────────────────────────────────────────────────────

type PlanTier = "free" | "basic" | "pro" | "enterprise";
type SubStatus = "active" | "trialing" | "past_due" | "cancelled" | "expired";

interface Plan {
  tier:          PlanTier;
  name:          string;
  price:         string;
  sheets:        string;
  features:      string[];
  accent:        string;
  badge?:        string;
}

interface SubRow {
  id:            string;
  user_name:     string;
  user_email:    string;
  plan_tier:     PlanTier;
  plan_name:     string;
  status:        SubStatus;
  billing_interval: string;
  sheets_used:   number;
  sheets_limit:  number;
  cycle_end:     string;
  amount_display:string;
}

// ─── Mock data ────────────────────────────────────────────────────────────────

const PLANS: Plan[] = [
  {
    tier: "free", name: "Free", price: "₹0/month", sheets: "10 sheets/month",
    features: ["10 answer sheets", "Basic grading", "1 exam at a time", "No export"],
    accent: "border-gray-200 bg-white dark:border-gray-700 dark:bg-gray-800",
  },
  {
    tier: "basic", name: "Basic", price: "₹499/month", sheets: "100 sheets/month",
    features: ["100 answer sheets", "Bulk upload", "Excel/CSV export", "Analytics dashboard"],
    accent: "border-indigo-200 bg-indigo-50 dark:border-indigo-700 dark:bg-indigo-900/20",
    badge: "Popular",
  },
  {
    tier: "pro", name: "Pro", price: "₹1,999/month", sheets: "1,000 sheets/month",
    features: ["1000 answer sheets", "Email results", "API access", "10 exams"],
    accent: "border-purple-200 bg-purple-50 dark:border-purple-700 dark:bg-purple-900/20",
  },
  {
    tier: "enterprise", name: "Enterprise", price: "Custom pricing", sheets: "Unlimited",
    features: ["Unlimited everything", "Priority support", "Custom integrations", "SLA guarantee"],
    accent: "border-amber-200 bg-amber-50 dark:border-amber-700 dark:bg-amber-900/20",
  },
];

const STATUS_META: Record<SubStatus, string> = {
  active:    "bg-green-100 text-green-700 dark:bg-green-900/40 dark:text-green-300",
  trialing:  "bg-blue-100  text-blue-700  dark:bg-blue-900/40  dark:text-blue-300",
  past_due:  "bg-amber-100 text-amber-700 dark:bg-amber-900/40 dark:text-amber-300",
  cancelled: "bg-gray-100  text-gray-600  dark:bg-gray-700     dark:text-gray-300",
  expired:   "bg-red-100   text-red-700   dark:bg-red-900/40   dark:text-red-300",
};

const TIER_BADGE: Record<PlanTier, string> = {
  free:       "bg-gray-100   text-gray-600   dark:bg-gray-700     dark:text-gray-300",
  basic:      "bg-indigo-100 text-indigo-700 dark:bg-indigo-900/40 dark:text-indigo-300",
  pro:        "bg-purple-100 text-purple-700 dark:bg-purple-900/40 dark:text-purple-300",
  enterprise: "bg-amber-100  text-amber-700  dark:bg-amber-900/40  dark:text-amber-300",
};

const MOCK_SUBS: SubRow[] = Array.from({ length: 36 }, (_, i) => {
  const tiers: PlanTier[] = ["free", "basic", "pro", "enterprise"];
  const tier   = tiers[i % 4];
  const limits = { free: 10, basic: 100, pro: 1000, enterprise: -1 };
  const prices = { free: "₹0", basic: "₹499", pro: "₹1,999", enterprise: "Custom" };
  return {
    id:              `sub-${i + 1}`,
    user_name:       `User ${i + 1}`,
    user_email:      `user${i + 1}@school.edu`,
    plan_tier:       tier,
    plan_name:       tier.charAt(0).toUpperCase() + tier.slice(1),
    status:          (["active","active","active","trialing","cancelled","past_due"] as SubStatus[])[i % 6],
    billing_interval:"monthly",
    sheets_used:     Math.floor(Math.random() * (limits[tier] === -1 ? 500 : limits[tier])),
    sheets_limit:    limits[tier],
    cycle_end:       new Date(Date.now() + (30 - i % 30) * 864e5).toISOString(),
    amount_display:  prices[tier],
  };
});

const PAGE_SIZE = 10;

// ─── Usage bar ────────────────────────────────────────────────────────────────

function UsageBar({ used, limit }: { used: number; limit: number }) {
  if (limit === -1) return <span className="text-xs text-gray-400">Unlimited</span>;
  const pct = Math.min(100, (used / limit) * 100);
  const color = pct >= 90 ? "bg-red-500" : pct >= 70 ? "bg-amber-500" : "bg-green-500";
  return (
    <div className="flex items-center gap-2">
      <div className="h-1.5 w-20 overflow-hidden rounded-full bg-gray-200 dark:bg-gray-700">
        <div className={`h-full rounded-full ${color}`} style={{ width: `${pct}%` }} />
      </div>
      <span className="text-xs text-gray-500 dark:text-gray-400">{used}/{limit}</span>
    </div>
  );
}

// ═══════════════════════════════════════════════════════════════════════════════
// PAGE
// ═══════════════════════════════════════════════════════════════════════════════

export default function AdminSubscriptionsPage() {
  const [tierFilter,   setTierFilter]   = useState<"all" | PlanTier>("all");
  const [statusFilter, setStatusFilter] = useState<"all" | SubStatus>("all");
  const [page, setPage] = useState(1);

  const filtered = useMemo(() => MOCK_SUBS.filter((s) => {
    const matchTier   = tierFilter   === "all" || s.plan_tier === tierFilter;
    const matchStatus = statusFilter === "all" || s.status    === statusFilter;
    return matchTier && matchStatus;
  }), [tierFilter, statusFilter]);

  const pages    = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
  const pageRows = filtered.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);

  return (
    <div className="min-h-screen bg-gray-50 dark:bg-gray-950">
      {/* Header */}
      <header className="border-b border-gray-200 bg-white px-6 py-4 dark:border-gray-800 dark:bg-gray-900">
        <div className="mx-auto flex max-w-7xl items-center gap-4">
          <Link href="/admin" className="text-sm text-gray-500 hover:text-indigo-600 dark:text-gray-400">← Dashboard</Link>
          <h1 className="text-lg font-bold text-gray-900 dark:text-gray-100">Subscriptions</h1>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-6 py-8 space-y-10">

        {/* Plan cards */}
        <section>
          <h2 className="mb-4 text-lg font-semibold text-gray-800 dark:text-gray-200">Subscription Plans</h2>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {PLANS.map((plan) => (
              <div key={plan.tier} className={`relative rounded-2xl border p-5 ${plan.accent}`}>
                {plan.badge && (
                  <span className="absolute -top-2.5 left-4 rounded-full bg-indigo-600 px-2.5 py-0.5 text-xs font-bold text-white">{plan.badge}</span>
                )}
                <p className="text-xs font-semibold uppercase tracking-wider text-gray-500 dark:text-gray-400">{plan.name}</p>
                <p className="mt-1 text-xl font-extrabold text-gray-900 dark:text-gray-100">{plan.price}</p>
                <p className="mt-0.5 text-sm font-medium text-gray-600 dark:text-gray-400">{plan.sheets}</p>
                <ul className="mt-4 space-y-1.5">
                  {plan.features.map((f) => (
                    <li key={f} className="flex items-center gap-2 text-xs text-gray-700 dark:text-gray-300">
                      <svg className="h-3.5 w-3.5 shrink-0 text-green-500" viewBox="0 0 20 20" fill="currentColor"><path fillRule="evenodd" d="M10 18a8 8 0 1 0 0-16 8 8 0 0 0 0 16Zm3.857-9.809a.75.75 0 0 0-1.214-.882l-3.483 4.79-1.88-1.88a.75.75 0 1 0-1.06 1.061l2.5 2.5a.75.75 0 0 0 1.137-.089l4-5.5Z" clipRule="evenodd" /></svg>
                      {f}
                    </li>
                  ))}
                </ul>
                <p className="mt-4 text-xs font-semibold text-indigo-600 dark:text-indigo-400">
                  {MOCK_SUBS.filter((s) => s.plan_tier === plan.tier && s.status === "active").length} active users
                </p>
              </div>
            ))}
          </div>
        </section>

        {/* Subscriptions table */}
        <section>
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-lg font-semibold text-gray-800 dark:text-gray-200">Active Subscriptions</h2>
            <div className="flex gap-2">
              <select value={tierFilter} onChange={(e) => { setTierFilter(e.target.value as any); setPage(1); }}
                className="rounded-xl border border-gray-200 bg-white px-3 py-2 text-sm dark:border-gray-700 dark:bg-gray-800 dark:text-gray-100 focus:outline-none">
                <option value="all">All Plans</option>
                <option value="free">Free</option>
                <option value="basic">Basic</option>
                <option value="pro">Pro</option>
                <option value="enterprise">Enterprise</option>
              </select>
              <select value={statusFilter} onChange={(e) => { setStatusFilter(e.target.value as any); setPage(1); }}
                className="rounded-xl border border-gray-200 bg-white px-3 py-2 text-sm dark:border-gray-700 dark:bg-gray-800 dark:text-gray-100 focus:outline-none">
                <option value="all">All Statuses</option>
                <option value="active">Active</option>
                <option value="trialing">Trialing</option>
                <option value="past_due">Past Due</option>
                <option value="cancelled">Cancelled</option>
              </select>
            </div>
          </div>

          <div className="overflow-hidden rounded-2xl border border-gray-200 bg-white shadow-sm dark:border-gray-700 dark:bg-gray-800">
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-700/50">
                    {["User", "Plan", "Status", "Billing", "Sheet Usage", "Renews / Ends", "Amount"].map((h) => (
                      <th key={h} className="px-4 py-3 text-left text-xs font-semibold uppercase tracking-wider text-gray-500 dark:text-gray-400">{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                  {pageRows.length === 0 ? (
                    <tr><td colSpan={7} className="px-4 py-12 text-center text-gray-400">No subscriptions match.</td></tr>
                  ) : pageRows.map((s) => (
                    <tr key={s.id} className="hover:bg-gray-50 dark:hover:bg-gray-700/30 transition-colors">
                      <td className="px-4 py-3">
                        <p className="font-medium text-gray-900 dark:text-gray-100">{s.user_name}</p>
                        <p className="text-xs text-gray-400">{s.user_email}</p>
                      </td>
                      <td className="px-4 py-3">
                        <span className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${TIER_BADGE[s.plan_tier]}`}>{s.plan_name}</span>
                      </td>
                      <td className="px-4 py-3">
                        <span className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${STATUS_META[s.status]}`}>{s.status}</span>
                      </td>
                      <td className="px-4 py-3 text-gray-500 dark:text-gray-400 capitalize">{s.billing_interval}</td>
                      <td className="px-4 py-3"><UsageBar used={s.sheets_used} limit={s.sheets_limit} /></td>
                      <td className="px-4 py-3 text-xs text-gray-500 dark:text-gray-400">
                        {new Date(s.cycle_end).toLocaleDateString("en-IN", { day:"2-digit", month:"short", year:"numeric" })}
                      </td>
                      <td className="px-4 py-3 font-semibold text-gray-900 dark:text-gray-100">{s.amount_display}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          {/* Pagination */}
          {pages > 1 && (
            <div className="mt-4 flex items-center justify-between">
              <p className="text-sm text-gray-500 dark:text-gray-400">
                {(page - 1) * PAGE_SIZE + 1}–{Math.min(page * PAGE_SIZE, filtered.length)} of {filtered.length}
              </p>
              <div className="flex gap-1">
                <button disabled={page === 1} onClick={() => setPage((p) => p - 1)}
                  className="rounded-xl border border-gray-200 px-3 py-1.5 text-xs font-medium disabled:opacity-40 hover:bg-gray-50 dark:border-gray-700 dark:hover:bg-gray-800">← Prev</button>
                {Array.from({ length: Math.min(pages, 7) }, (_, i) => i + 1).map((p) => (
                  <button key={p} onClick={() => setPage(p)}
                    className={`rounded-xl border px-3 py-1.5 text-xs font-medium transition-colors ${page === p ? "border-indigo-500 bg-indigo-600 text-white" : "border-gray-200 hover:bg-gray-50 dark:border-gray-700 dark:hover:bg-gray-800"}`}>{p}</button>
                ))}
                <button disabled={page === pages} onClick={() => setPage((p) => p + 1)}
                  className="rounded-xl border border-gray-200 px-3 py-1.5 text-xs font-medium disabled:opacity-40 hover:bg-gray-50 dark:border-gray-700 dark:hover:bg-gray-800">Next →</button>
              </div>
            </div>
          )}
        </section>
      </main>
    </div>
  );
}

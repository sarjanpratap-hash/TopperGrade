"use client";

/**
 * frontend/app/admin/analytics/page.tsx
 *
 * Admin Revenue & Analytics page.
 *
 * Sections:
 *   • Revenue summary stat cards (MoM)
 *   • Monthly revenue bar chart (pure CSS — no chart library needed)
 *   • Transaction breakdown table with status badges
 *   • Payment history list
 *
 * API: GET /api/v1/admin/analytics  →  RevenueStats
 *      GET /api/v1/admin/payments   →  paginated list
 *
 * NOTE: Replace MOCK_* with real API calls.
 */

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";

// ─── Types ────────────────────────────────────────────────────────────────────

interface RevenueStats {
  total_revenue_all_time:  number;
  revenue_this_month:      number;
  revenue_last_month:      number;
  revenue_growth_pct:      number;
  total_transactions:      number;
  successful_transactions: number;
  failed_transactions:     number;
  average_transaction:     number;
  currency:                string;
}

interface PaymentRow {
  id:              string;
  user_name:       string;
  user_email:      string;
  invoice_number:  string | null;
  amount_display:  string;
  amount:          number;
  payment_type:    string;
  gateway:         string;
  status:          "pending" | "completed" | "failed" | "refunded";
  paid_at:         string | null;
  initiated_at:    string;
}

// ─── Mock data ────────────────────────────────────────────────────────────────

const MOCK_STATS: RevenueStats = {
  total_revenue_all_time:  4_98_50000,  // ₹4,98,500
  revenue_this_month:      87_45000,    // ₹87,450
  revenue_last_month:      72_30000,    // ₹72,300
  revenue_growth_pct:      20.96,
  total_transactions:      1248,
  successful_transactions: 1102,
  failed_transactions:     83,
  average_transaction:     79800,       // ₹798
  currency:                "INR",
};

const MOCK_MONTHLY = [
  { month: "Jan", amount: 52_0000 },
  { month: "Feb", amount: 61_0000 },
  { month: "Mar", amount: 58_0000 },
  { month: "Apr", amount: 74_0000 },
  { month: "May", amount: 72_3000 },
  { month: "Jun", amount: 87_4500 },
];

const MOCK_PAYMENTS: PaymentRow[] = Array.from({ length: 30 }, (_, i) => ({
  id:             `pay-${i + 1}`,
  user_name:      `User ${i + 1}`,
  user_email:     `user${i + 1}@school.edu`,
  invoice_number: i % 4 !== 0 ? `TG-2026-${String(i + 1).padStart(6, "0")}` : null,
  amount_display: ["₹499.00", "₹1,999.00", "₹0.00", "₹499.00"][i % 4],
  amount:         [49900, 199900, 0, 49900][i % 4],
  payment_type:   "subscription",
  gateway:        "razorpay",
  status:         (["completed", "completed", "failed", "pending", "refunded"] as const)[i % 5],
  paid_at:        i % 5 !== 2 ? new Date(Date.now() - i * 864e5).toISOString() : null,
  initiated_at:   new Date(Date.now() - i * 864e5 - 3600e3).toISOString(),
}));

const STATUS_META: Record<string, string> = {
  pending:   "bg-amber-100 text-amber-700 dark:bg-amber-900/40 dark:text-amber-300",
  completed: "bg-green-100 text-green-700 dark:bg-green-900/40 dark:text-green-300",
  failed:    "bg-red-100   text-red-700   dark:bg-red-900/40   dark:text-red-300",
  refunded:  "bg-gray-100  text-gray-600  dark:bg-gray-700     dark:text-gray-300",
};

const PAGE_SIZE = 10;

// ─── Helpers ──────────────────────────────────────────────────────────────────

function paise(amount: number): string {
  return `₹${(amount / 100).toLocaleString("en-IN", { minimumFractionDigits: 0 })}`;
}

// ─── Revenue stat card ────────────────────────────────────────────────────────

function RevCard({ label, value, sub, accent }: { label: string; value: string; sub?: string; accent: string }) {
  return (
    <div className={`rounded-2xl border p-5 ${accent}`}>
      <p className="text-xs font-semibold uppercase tracking-wider opacity-70">{label}</p>
      <p className="mt-1 text-2xl font-extrabold">{value}</p>
      {sub && <p className="mt-0.5 text-xs opacity-60">{sub}</p>}
    </div>
  );
}

// ─── Bar chart (pure CSS) ─────────────────────────────────────────────────────

function BarChart({ data }: { data: { month: string; amount: number }[] }) {
  const max = Math.max(...data.map((d) => d.amount));
  return (
    <div className="flex h-36 items-end gap-3">
      {data.map(({ month, amount }) => {
        const pct = max > 0 ? (amount / max) * 100 : 0;
        return (
          <div key={month} className="flex flex-1 flex-col items-center gap-1">
            <p className="text-xs font-semibold text-indigo-600 dark:text-indigo-300">{paise(amount)}</p>
            <div className="w-full rounded-t-lg bg-indigo-500 dark:bg-indigo-600 transition-all duration-500"
              style={{ height: `${pct * 0.65 + 8}%` }} />
            <p className="text-xs text-gray-500 dark:text-gray-400">{month}</p>
          </div>
        );
      })}
    </div>
  );
}

// ═══════════════════════════════════════════════════════════════════════════════
// PAGE
// ═══════════════════════════════════════════════════════════════════════════════

export default function AdminAnalyticsPage() {
  const [stats,   setStats]   = useState<RevenueStats | null>(null);
  const [payments, setPayments] = useState<PaymentRow[]>(MOCK_PAYMENTS);
  const [statusFilter, setStatusFilter] = useState("all");
  const [page, setPage] = useState(1);

  useEffect(() => {
    // ── TODO: fetch /api/v1/admin/analytics ──
    const t = setTimeout(() => setStats(MOCK_STATS), 500);
    return () => clearTimeout(t);
  }, []);

  const filtered = useMemo(() =>
    payments.filter((p) => statusFilter === "all" || p.status === statusFilter),
    [payments, statusFilter]
  );
  const pages    = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
  const pageRows = filtered.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);

  const growthPositive = (stats?.revenue_growth_pct ?? 0) >= 0;

  return (
    <div className="min-h-screen bg-gray-50 dark:bg-gray-950">
      {/* Header */}
      <header className="border-b border-gray-200 bg-white px-6 py-4 dark:border-gray-800 dark:bg-gray-900">
        <div className="mx-auto flex max-w-7xl items-center gap-4">
          <Link href="/admin" className="text-sm text-gray-500 hover:text-indigo-600 dark:text-gray-400">← Dashboard</Link>
          <h1 className="text-lg font-bold text-gray-900 dark:text-gray-100">Revenue Analytics</h1>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-6 py-8 space-y-8">

        {/* Stat cards */}
        <div className="grid grid-cols-2 gap-4 sm:grid-cols-4">
          <RevCard label="All-Time Revenue" value={stats ? paise(stats.total_revenue_all_time) : "—"}
            accent="bg-emerald-50 text-emerald-800 border-emerald-100 dark:bg-emerald-900/30 dark:text-emerald-200 dark:border-emerald-800" />
          <RevCard label="This Month" value={stats ? paise(stats.revenue_this_month) : "—"}
            sub={stats ? `${growthPositive ? "+" : ""}${stats.revenue_growth_pct.toFixed(1)}% vs last month` : ""}
            accent={`border-indigo-100 dark:border-indigo-800 ${growthPositive ? "bg-indigo-50 text-indigo-800 dark:bg-indigo-900/30 dark:text-indigo-200" : "bg-red-50 text-red-800 dark:bg-red-900/30 dark:text-red-200"}`} />
          <RevCard label="Transactions" value={stats ? stats.total_transactions.toLocaleString() : "—"}
            sub={stats ? `${stats.successful_transactions} successful` : ""}
            accent="bg-sky-50 text-sky-800 border-sky-100 dark:bg-sky-900/30 dark:text-sky-200 dark:border-sky-800" />
          <RevCard label="Avg Transaction" value={stats ? paise(stats.average_transaction) : "—"}
            accent="bg-purple-50 text-purple-800 border-purple-100 dark:bg-purple-900/30 dark:text-purple-200 dark:border-purple-800" />
        </div>

        {/* Bar chart */}
        <div className="rounded-2xl border border-gray-200 bg-white p-6 shadow-sm dark:border-gray-700 dark:bg-gray-800">
          <h2 className="mb-6 text-base font-semibold text-gray-800 dark:text-gray-200">Monthly Revenue (2026)</h2>
          <BarChart data={MOCK_MONTHLY} />
        </div>

        {/* Transaction breakdown */}
        {stats && (
          <div className="grid gap-4 sm:grid-cols-3">
            {[
              { label: "Successful", count: stats.successful_transactions, color: "text-green-600 dark:text-green-400",
                pct: Math.round(stats.successful_transactions / stats.total_transactions * 100) },
              { label: "Failed",     count: stats.failed_transactions,     color: "text-red-600   dark:text-red-400",
                pct: Math.round(stats.failed_transactions     / stats.total_transactions * 100) },
              { label: "Pending",    count: stats.total_transactions - stats.successful_transactions - stats.failed_transactions,
                color: "text-amber-600 dark:text-amber-400",
                pct: Math.round((stats.total_transactions - stats.successful_transactions - stats.failed_transactions) / stats.total_transactions * 100) },
            ].map(({ label, count, color, pct }) => (
              <div key={label} className="rounded-2xl border border-gray-200 bg-white p-4 dark:border-gray-700 dark:bg-gray-800">
                <p className="text-xs font-semibold uppercase tracking-wider text-gray-400">{label}</p>
                <p className={`mt-1 text-2xl font-extrabold ${color}`}>{count.toLocaleString()}</p>
                <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-gray-100 dark:bg-gray-700">
                  <div className={`h-full rounded-full ${color.replace("text-", "bg-").replace(" dark:text-", " dark:bg-")}`} style={{ width: `${pct}%` }} />
                </div>
                <p className="mt-1 text-xs text-gray-400">{pct}% of all transactions</p>
              </div>
            ))}
          </div>
        )}

        {/* Payment history table */}
        <section>
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-lg font-semibold text-gray-800 dark:text-gray-200">Payment History</h2>
            <select value={statusFilter} onChange={(e) => { setStatusFilter(e.target.value); setPage(1); }}
              className="rounded-xl border border-gray-200 bg-white px-3 py-2 text-sm dark:border-gray-700 dark:bg-gray-800 dark:text-gray-100 focus:outline-none">
              <option value="all">All Statuses</option>
              <option value="completed">Completed</option>
              <option value="pending">Pending</option>
              <option value="failed">Failed</option>
              <option value="refunded">Refunded</option>
            </select>
          </div>

          <div className="overflow-hidden rounded-2xl border border-gray-200 bg-white shadow-sm dark:border-gray-700 dark:bg-gray-800">
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-700/50">
                    {["Invoice", "User", "Amount", "Type", "Gateway", "Status", "Date"].map((h) => (
                      <th key={h} className="px-4 py-3 text-left text-xs font-semibold uppercase tracking-wider text-gray-500 dark:text-gray-400">{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                  {pageRows.length === 0 ? (
                    <tr><td colSpan={7} className="px-4 py-12 text-center text-gray-400">No payments found.</td></tr>
                  ) : pageRows.map((p) => (
                    <tr key={p.id} className="hover:bg-gray-50 dark:hover:bg-gray-700/30 transition-colors">
                      <td className="px-4 py-3 font-mono text-xs text-gray-500 dark:text-gray-400">
                        {p.invoice_number ?? <span className="italic opacity-50">—</span>}
                      </td>
                      <td className="px-4 py-3">
                        <p className="font-medium text-gray-900 dark:text-gray-100">{p.user_name}</p>
                        <p className="text-xs text-gray-400">{p.user_email}</p>
                      </td>
                      <td className="px-4 py-3 font-semibold text-gray-900 dark:text-gray-100">{p.amount_display}</td>
                      <td className="px-4 py-3 capitalize text-gray-500 dark:text-gray-400">{p.payment_type}</td>
                      <td className="px-4 py-3 capitalize text-gray-500 dark:text-gray-400">{p.gateway}</td>
                      <td className="px-4 py-3">
                        <span className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${STATUS_META[p.status]}`}>{p.status}</span>
                      </td>
                      <td className="px-4 py-3 text-xs text-gray-500 dark:text-gray-400">
                        {(p.paid_at ?? p.initiated_at)
                          ? new Date(p.paid_at ?? p.initiated_at).toLocaleDateString("en-IN", { day:"2-digit", month:"short", year:"numeric" })
                          : "—"}
                      </td>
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

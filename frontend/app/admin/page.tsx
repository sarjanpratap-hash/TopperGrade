"use client";

import { useQuery } from "@tanstack/react-query";
import {
  Users, FileText, Brain, CheckCircle, Clock, TrendingUp,
  DollarSign, Activity, AlertTriangle, Download, BarChart3
} from "lucide-react";
import { adminApi, downloadBlob } from "@/lib/api";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { formatRelativeTime } from "@/lib/utils";
import {
  BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer,
  LineChart, Line, PieChart, Pie, Cell, AreaChart, Area
} from "recharts";
import type { AdminDashboardResponse } from "@/lib/types";

const GRADE_COLORS: Record<string, string> = {
  "A+": "#22c55e", "A": "#4ade80", "B+": "#86efac",
  "B": "#facc15", "C": "#fb923c", "D": "#f87171", "F": "#ef4444",
};

function KpiCard({ icon: Icon, label, value, sub, color }: {
  icon: React.ElementType; label: string; value: string | number;
  sub?: string; color: string;
}) {
  return (
    <Card className="card-hover">
      <CardContent className="p-5">
        <div className="flex items-start justify-between">
          <div>
            <p className="text-xs text-muted-foreground uppercase tracking-wide">{label}</p>
            <p className="text-2xl font-bold mt-1">{value}</p>
            {sub && <p className="text-xs text-muted-foreground mt-0.5">{sub}</p>}
          </div>
          <div className={`h-10 w-10 rounded-xl flex items-center justify-center bg-gradient-to-br ${color}`}>
            <Icon className="h-5 w-5 text-white" />
          </div>
        </div>
      </CardContent>
    </Card>
  );
}

export default function AdminDashboardPage() {
  const { data: dashboard, isLoading } = useQuery<AdminDashboardResponse>({
    queryKey: ["admin-dashboard"],
    queryFn: () => adminApi.dashboard().then((r) => r.data),
  });

  const s = dashboard?.stats;

  const handleExport = async () => {
    const { data } = await adminApi.exportAll();
    downloadBlob(data, "toppergrade-all-results.xlsx");
  };

  return (
    <DashboardLayout title="Admin Dashboard">
      {isLoading ? (
        <div className="flex items-center justify-center h-64">
          <div className="h-8 w-8 rounded-full border-2 border-primary border-t-transparent animate-spin" />
        </div>
      ) : (
        <div className="space-y-6">
          {/* Header */}
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div>
              <h2 className="text-xl font-bold">Platform Overview</h2>
              <p className="text-muted-foreground text-sm mt-0.5">
                Real-time statistics for all TopperGrade activity.
                {s?.cached && <span className="ml-2 text-amber-500">(cached)</span>}
              </p>
            </div>
            <Button variant="gradient" size="sm" onClick={handleExport} className="gap-1.5">
              <Download className="h-4 w-4" /> Export All Results
            </Button>
          </div>

          {/* KPIs row 1 */}
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
            <KpiCard icon={Users}       label="Total Users"         value={(s?.total_users ?? 0).toLocaleString()}            color="from-blue-500 to-cyan-600" />
            <KpiCard icon={FileText}    label="Answer Sheets"       value={(s?.total_uploaded_sheets ?? 0).toLocaleString()}  color="from-violet-500 to-purple-600" />
            <KpiCard icon={CheckCircle} label="Evaluated"           value={(s?.total_evaluated_sheets ?? 0).toLocaleString()} color="from-emerald-500 to-teal-600" />
            <KpiCard icon={Clock}       label="Pending"             value={(s?.pending_evaluations ?? 0).toLocaleString()}    color="from-orange-500 to-amber-600" />
          </div>

          {/* KPIs row 2 */}
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
            <KpiCard icon={Users}      label="Teachers"             value={(s?.total_teachers ?? 0).toLocaleString()}         color="from-indigo-500 to-blue-600" />
            <KpiCard icon={Brain}      label="OCR Calls / mo."      value={(s?.ocr_calls_this_month ?? 0).toLocaleString()}   color="from-pink-500 to-rose-600" />
            <KpiCard icon={TrendingUp} label="Avg. Score"           value={`${(s?.average_marks_percentage ?? 0).toFixed(1)}%`} color="from-lime-500 to-green-600" />
            <KpiCard icon={DollarSign} label="Monthly Revenue"      value={`₹${((s?.monthly_revenue_inr ?? 0) / 100).toLocaleString("en-IN")}`} color="from-yellow-500 to-amber-600" sub={`₹${((s?.total_revenue_inr ?? 0) / 100).toLocaleString("en-IN")} total`} />
          </div>

          {/* Charts */}
          {dashboard && (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              {/* Grade distribution pie */}
              <Card>
                <CardHeader><CardTitle className="text-base">Grade Distribution</CardTitle></CardHeader>
                <CardContent>
                  <ResponsiveContainer width="100%" height={240}>
                    <PieChart>
                      <Pie
                        data={dashboard.grade_distribution}
                        dataKey="count" nameKey="grade"
                        cx="50%" cy="50%" outerRadius={90}
                        label={({ grade, percentage }) => `${grade} ${percentage?.toFixed(0) ?? 0}%`}
                      >
                        {dashboard.grade_distribution?.map((entry, i) => (
                          <Cell key={i} fill={GRADE_COLORS[entry.grade] ?? "#6366f1"} />
                        ))}
                      </Pie>
                      <Tooltip formatter={(v, n) => [v, n]} />
                    </PieChart>
                  </ResponsiveContainer>
                </CardContent>
              </Card>

              {/* Upload trend */}
              <Card>
                <CardHeader><CardTitle className="text-base">Daily Upload & Evaluation Trend</CardTitle></CardHeader>
                <CardContent>
                  <ResponsiveContainer width="100%" height={240}>
                    <AreaChart data={dashboard.daily_uploads} margin={{ left: -20, bottom: 0, top: 0, right: 0 }}>
                      <defs>
                        <linearGradient id="uploadGrad" x1="0" y1="0" x2="0" y2="1">
                          <stop offset="5%" stopColor="#6366f1" stopOpacity={0.3} />
                          <stop offset="95%" stopColor="#6366f1" stopOpacity={0} />
                        </linearGradient>
                        <linearGradient id="evalGrad" x1="0" y1="0" x2="0" y2="1">
                          <stop offset="5%" stopColor="#22c55e" stopOpacity={0.3} />
                          <stop offset="95%" stopColor="#22c55e" stopOpacity={0} />
                        </linearGradient>
                      </defs>
                      <CartesianGrid strokeDasharray="3 3" className="stroke-border" />
                      <XAxis dataKey="date" tick={{ fontSize: 11 }} />
                      <YAxis tick={{ fontSize: 11 }} />
                      <Tooltip />
                      <Area type="monotone" dataKey="uploads"   stroke="#6366f1" fill="url(#uploadGrad)" strokeWidth={2} name="Uploads" />
                      <Area type="monotone" dataKey="evaluated" stroke="#22c55e" fill="url(#evalGrad)"  strokeWidth={2} name="Evaluated" />
                    </AreaChart>
                  </ResponsiveContainer>
                </CardContent>
              </Card>

              {/* Revenue trend */}
              <Card>
                <CardHeader><CardTitle className="text-base">Monthly Revenue (₹)</CardTitle></CardHeader>
                <CardContent>
                  <ResponsiveContainer width="100%" height={220}>
                    <BarChart data={dashboard.revenue_trend} margin={{ left: -20, top: 0, right: 0, bottom: 0 }}>
                      <CartesianGrid strokeDasharray="3 3" className="stroke-border" />
                      <XAxis dataKey="month" tick={{ fontSize: 11 }} />
                      <YAxis tick={{ fontSize: 11 }} />
                      <Tooltip formatter={(v: number) => [`₹${(v / 100).toLocaleString("en-IN")}`, "Revenue"]} />
                      <Bar dataKey="revenue_inr" fill="#f59e0b" radius={[4, 4, 0, 0]} name="Revenue" />
                    </BarChart>
                  </ResponsiveContainer>
                </CardContent>
              </Card>

              {/* Recent activity */}
              <Card>
                <CardHeader><CardTitle className="text-base">Recent Activity</CardTitle></CardHeader>
                <CardContent>
                  <div className="space-y-3 max-h-56 overflow-y-auto">
                    {dashboard.recent_activities?.slice(0, 10).map((a, i) => (
                      <div key={i} className="flex gap-3 items-start">
                        <div className="h-7 w-7 rounded-full bg-muted flex items-center justify-center flex-shrink-0 mt-0.5">
                          <Activity className="h-3.5 w-3.5 text-muted-foreground" />
                        </div>
                        <div className="flex-1 min-w-0">
                          <p className="text-sm font-medium truncate">{a.title}</p>
                          <p className="text-xs text-muted-foreground truncate">{a.description}</p>
                        </div>
                        <span className="text-xs text-muted-foreground flex-shrink-0">{formatRelativeTime(a.timestamp)}</span>
                      </div>
                    ))}
                    {!dashboard.recent_activities?.length && (
                      <p className="text-sm text-muted-foreground text-center py-4">No recent activity.</p>
                    )}
                  </div>
                </CardContent>
              </Card>
            </div>
          )}

          {/* Quick links */}
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
            {[
              { label: "Manage Users",         href: "/admin/users",         icon: Users },
              { label: "View Subscriptions",   href: "/admin/subscriptions", icon: DollarSign },
              { label: "Analytics Reports",    href: "/admin/analytics",     icon: BarChart3 },
            ].map((link) => (
              <a key={link.href} href={link.href}>
                <Card className="card-hover cursor-pointer">
                  <CardContent className="p-4 flex items-center gap-3">
                    <div className="h-9 w-9 rounded-lg gradient-brand flex items-center justify-center">
                      <link.icon className="h-4 w-4 text-white" />
                    </div>
                    <span className="font-medium text-sm">{link.label}</span>
                  </CardContent>
                </Card>
              </a>
            ))}
          </div>
        </div>
      )}
    </DashboardLayout>
  );
}

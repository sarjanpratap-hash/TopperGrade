"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import {
  GraduationCap, FileText, TrendingUp, Award, Download,
  ChevronRight, BarChart3, Calendar, BookOpen
} from "lucide-react";
import { studentApi, downloadBlob } from "@/lib/api";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { getGradeBg, formatDate } from "@/lib/utils";
import {
  BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer,
  LineChart, Line
} from "recharts";
import type { StudentDashboard, StudentPerformanceResponse } from "@/lib/types";

function StatCard({ icon: Icon, label, value, sub, color }: {
  icon: React.ElementType; label: string; value: string | number;
  sub?: string; color: string;
}) {
  return (
    <Card className="card-hover">
      <CardContent className="p-5">
        <div className="flex items-start justify-between">
          <div>
            <p className="text-sm text-muted-foreground">{label}</p>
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

export default function StudentDashboardPage() {
  const { data: dashboard, isLoading } = useQuery<StudentDashboard>({
    queryKey: ["student-dashboard"],
    queryFn: () => studentApi.dashboard().then((r) => r.data),
  });

  const { data: perf } = useQuery<StudentPerformanceResponse>({
    queryKey: ["student-performance"],
    queryFn: () => studentApi.performance().then((r) => r.data),
  });

  const handleDownloadExcel = async (id: string) => {
    const { data } = await studentApi.downloadExcel(id);
    downloadBlob(data, `result-${id}.xlsx`);
  };

  const handleDownloadPdf = async (id: string) => {
    const { data } = await studentApi.downloadPdf(id);
    downloadBlob(data, `result-${id}.pdf`);
  };

  const stats = dashboard?.stats;
  const profile = dashboard?.profile;

  return (
    <DashboardLayout title="Student Dashboard">
      {isLoading ? (
        <div className="flex items-center justify-center h-64">
          <div className="h-8 w-8 rounded-full border-2 border-primary border-t-transparent animate-spin" />
        </div>
      ) : (
        <div className="space-y-6">
          {/* Welcome banner */}
          <div className="rounded-2xl gradient-brand p-6 text-white flex items-center justify-between">
            <div>
              <p className="text-white/80 text-sm">Welcome back,</p>
              <h2 className="text-2xl font-bold">{profile?.name ?? "Student"}</h2>
              <p className="text-white/70 text-sm mt-1">
                {profile?.roll_number && `Roll: ${profile.roll_number} · `}
                {profile?.class_name}
              </p>
            </div>
            <div className="h-16 w-16 rounded-full bg-white/20 flex items-center justify-center">
              <GraduationCap className="h-8 w-8 text-white" />
            </div>
          </div>

          {/* Stats */}
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
            <StatCard icon={BookOpen}    label="Total Exams"      value={stats?.total_exams ?? 0}          color="from-blue-500 to-cyan-600" />
            <StatCard icon={TrendingUp}  label="Avg. Marks"       value={`${stats?.average_percentage?.toFixed(1) ?? 0}%`} color="from-emerald-500 to-teal-600" />
            <StatCard icon={Award}       label="Best Grade"       value={stats?.best_grade ?? "—"}           color="from-violet-500 to-purple-600" />
            <StatCard icon={FileText}    label="Pending Results"  value={stats?.pending_results ?? 0}       color="from-orange-500 to-amber-600" />
          </div>

          {/* Charts */}
          {perf && (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              {/* Subject performance */}
              <Card>
                <CardHeader>
                  <CardTitle className="text-base">Subject-wise Performance</CardTitle>
                </CardHeader>
                <CardContent>
                  <ResponsiveContainer width="100%" height={220}>
                    <BarChart data={perf.subject_marks} margin={{ top: 0, right: 0, left: -20, bottom: 0 }}>
                      <CartesianGrid strokeDasharray="3 3" className="stroke-border" />
                      <XAxis dataKey="subject" tick={{ fontSize: 11 }} />
                      <YAxis tick={{ fontSize: 11 }} domain={[0, 100]} />
                      <Tooltip formatter={(v) => [`${v}%`, "Avg %"]} />
                      <Bar dataKey="average_pct" fill="#6366f1" radius={[4, 4, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </CardContent>
              </Card>

              {/* Performance trend */}
              <Card>
                <CardHeader>
                  <CardTitle className="text-base">Performance Trend</CardTitle>
                </CardHeader>
                <CardContent>
                  <ResponsiveContainer width="100%" height={220}>
                    <LineChart data={perf.performance_trend} margin={{ top: 0, right: 0, left: -20, bottom: 0 }}>
                      <CartesianGrid strokeDasharray="3 3" className="stroke-border" />
                      <XAxis dataKey="label" tick={{ fontSize: 11 }} />
                      <YAxis tick={{ fontSize: 11 }} domain={[0, 100]} />
                      <Tooltip formatter={(v) => [`${v}%`, "%"]} />
                      <Line type="monotone" dataKey="percentage" stroke="#6366f1" strokeWidth={2} dot={{ r: 4 }} />
                    </LineChart>
                  </ResponsiveContainer>
                </CardContent>
              </Card>
            </div>
          )}

          {/* Recent results */}
          <Card>
            <CardHeader className="flex flex-row items-center justify-between">
              <CardTitle className="text-base">Recent Results</CardTitle>
              <Link href="/results">
                <Button variant="ghost" size="sm">View all <ChevronRight className="h-4 w-4 ml-1" /></Button>
              </Link>
            </CardHeader>
            <CardContent>
              {dashboard?.recent_results?.length ? (
                <div className="space-y-3">
                  {dashboard.recent_results.slice(0, 5).map((r) => (
                    <div key={r.id} className="flex items-center gap-4 rounded-xl border p-3 hover:bg-muted/50 transition-colors">
                      <div className="h-10 w-10 rounded-xl gradient-brand flex items-center justify-center flex-shrink-0">
                        <FileText className="h-5 w-5 text-white" />
                      </div>
                      <div className="flex-1 min-w-0">
                        <p className="font-medium text-sm truncate">{r.exam_name}</p>
                        <p className="text-xs text-muted-foreground">{r.subject} · {formatDate(r.exam_date)}</p>
                      </div>
                      <div className="text-center flex-shrink-0">
                        <p className="font-bold text-sm">{r.marks}/{r.max_marks}</p>
                        <p className="text-xs text-muted-foreground">{r.percentage?.toFixed(0)}%</p>
                      </div>
                      <Badge className={getGradeBg(r.grade)}>{r.grade}</Badge>
                      <div className="flex gap-1 flex-shrink-0">
                        <Button variant="ghost" size="icon" className="h-7 w-7" onClick={() => handleDownloadExcel(r.id)}>
                          <Download className="h-3.5 w-3.5" />
                        </Button>
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="text-center py-10 text-muted-foreground">
                  <GraduationCap className="h-12 w-12 mx-auto mb-3 opacity-30" />
                  <p>No results yet. Check back after your teacher grades your answer sheet.</p>
                </div>
              )}
            </CardContent>
          </Card>
        </div>
      )}
    </DashboardLayout>
  );
}

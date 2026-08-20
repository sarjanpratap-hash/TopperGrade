"use client";

import { useQuery } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import Link from "next/link";
import {
  Users, Upload, FileCheck, Clock, TrendingUp, BookOpen,
  ChevronRight, Download, Play, BarChart3, AlertTriangle, Target
} from "lucide-react";
import { teacherApi, downloadBlob } from "@/lib/api";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { getGradeBg, getStatusColor, formatDate } from "@/lib/utils";
import { useAuth } from "@/contexts/AuthContext";
import {
  BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer,
  PieChart, Pie, Cell, Legend
} from "recharts";
import type { TeacherStats, TeacherResultRow } from "@/lib/types";

const COLORS = ["#22c55e", "#3b82f6", "#f59e0b", "#ef4444", "#a855f7", "#ec4899", "#14b8a6"];

function StatCard({ icon: Icon, label, value, sub, trend, color }: {
  icon: React.ElementType; label: string; value: string | number;
  sub?: string; trend?: string; color: string;
}) {
  return (
    <Card className="card-hover">
      <CardContent className="p-5">
        <div className="flex items-start justify-between">
          <div className="flex-1">
            <p className="text-sm text-muted-foreground">{label}</p>
            <p className="text-2xl font-bold mt-1">{value}</p>
            {sub && <p className="text-xs text-muted-foreground mt-0.5">{sub}</p>}
          </div>
          <div className={`h-10 w-10 rounded-xl flex items-center justify-center bg-gradient-to-br ${color} flex-shrink-0`}>
            <Icon className="h-5 w-5 text-white" />
          </div>
        </div>
        {trend && <p className="text-xs text-emerald-600 mt-2">{trend}</p>}
      </CardContent>
    </Card>
  );
}

export default function TeacherDashboardPage() {
  const { user } = useAuth();
  const router = useRouter();
  const { data: dashData, isLoading } = useQuery({
    queryKey: ["teacher-dashboard"],
    queryFn: () => teacherApi.dashboard().then((r) => r.data),
  });

  const { data: resultsData } = useQuery({
    queryKey: ["teacher-results"],
    queryFn: () => teacherApi.results({ page: 1, page_size: 8 }).then((r) => r.data),
  });

  const stats: TeacherStats | undefined = dashData?.stats ?? dashData;
  const topicAnalytics = stats?.topic_analytics;
  // grade_distribution lives inside the TeacherStats object returned by /teacher/dashboard
  const gradeDistribution = stats?.grade_distribution ?? dashData?.grade_distribution ?? [];
  const results: TeacherResultRow[] = resultsData?.results ?? resultsData?.items ?? [];

  const handleExportExcel = async () => {
    const { data } = await teacherApi.exportExcel();
    downloadBlob(data, "class-results.xlsx");
  };

  return (
    <DashboardLayout title="Teacher Dashboard">
      {isLoading ? (
        <div className="flex items-center justify-center h-64">
          <div className="h-8 w-8 rounded-full border-2 border-primary border-t-transparent animate-spin" />
        </div>
      ) : (
        <div className="space-y-6">
          {/* Welcome */}
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
            <div>
              <h2 className="text-xl font-bold">Good morning, {user?.name?.split(" ")[0]} 👋</h2>
              <p className="text-muted-foreground text-sm mt-0.5">Here&apos;s what&apos;s happening with your classes today.</p>
            </div>
            <div className="flex gap-2 flex-wrap">
              <Link href="/upload">
                <Button variant="gradient" size="sm" className="gap-1.5">
                  <Upload className="h-4 w-4" /> Upload Sheets
                </Button>
              </Link>
              <Button variant="outline" size="sm" className="gap-1.5" onClick={handleExportExcel}>
                <Download className="h-4 w-4" /> Export Excel
              </Button>
            </div>
          </div>

          {/* Stats */}
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
            <StatCard icon={Users}      label="Total Students"    value={stats?.total_students ?? 0}        color="from-blue-500 to-cyan-600" />
            <StatCard icon={BookOpen}   label="Total Exams"       value={stats?.total_exams ?? 0}           color="from-violet-500 to-purple-600" />
            <StatCard icon={FileCheck}  label="Evaluated"         value={stats?.completed_evaluations ?? 0} color="from-emerald-500 to-teal-600" />
            <StatCard icon={Clock}      label="Pending"           value={stats?.pending_evaluations ?? 0}   color="from-orange-500 to-amber-600" />
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
            <StatCard icon={Upload}     label="Total Uploads"     value={stats?.total_uploads ?? 0}         color="from-pink-500 to-rose-600" />
            <StatCard icon={TrendingUp} label="Avg. Class Marks"  value={`${stats?.average_class_marks?.toFixed(1) ?? 0}%`} color="from-amber-500 to-yellow-600" />
            <StatCard icon={BarChart3}  label="Pass Rate"         value={`${stats?.pass_rate_pct?.toFixed(1) ?? 0}%`}       color="from-teal-500 to-green-600" />
          </div>

          {/* Topic analytics KPIs */}
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
            <StatCard
              icon={AlertTriangle}
              label="Most Incorrect Topic"
              value={topicAnalytics?.most_incorrect_topic ?? "—"}
              sub={topicAnalytics?.most_incorrect_count ? `${topicAnalytics.most_incorrect_count} weak answers` : undefined}
              color="from-red-500 to-rose-600"
            />
            <StatCard
              icon={Target}
              label="Most Improved Topic"
              value={topicAnalytics?.most_improved_topic ?? "—"}
              sub={topicAnalytics?.most_improved_delta ? `+${topicAnalytics.most_improved_delta.toFixed(1)}%` : undefined}
              color="from-indigo-500 to-violet-600"
            />
            <StatCard
              icon={TrendingUp}
              label="Average Accuracy"
              value={`${topicAnalytics?.average_topic_accuracy_pct?.toFixed(1) ?? 0}%`}
              color="from-cyan-500 to-blue-600"
            />
          </div>

          {/* Weak / strong / trend lists */}
          {(topicAnalytics?.weak_topics?.length || topicAnalytics?.strong_topics?.length || topicAnalytics?.improvement_trend?.length) ? (
            <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
              <Card>
                <CardHeader><CardTitle className="text-base">Weak Topics</CardTitle></CardHeader>
                <CardContent className="space-y-2">
                  {topicAnalytics?.weak_topics?.length ? topicAnalytics.weak_topics.map((t) => (
                    <div key={t.topic} className="flex items-center justify-between text-sm">
                      <div>
                        <p className="font-medium">{t.topic}</p>
                        <p className="text-xs text-muted-foreground">{t.subject}</p>
                      </div>
                      <Badge variant="destructive">{t.weak_count} weak</Badge>
                    </div>
                  )) : <p className="text-sm text-muted-foreground">No weak topics yet.</p>}
                </CardContent>
              </Card>

              <Card>
                <CardHeader><CardTitle className="text-base">Strong Topics</CardTitle></CardHeader>
                <CardContent className="space-y-2">
                  {topicAnalytics?.strong_topics?.length ? topicAnalytics.strong_topics.map((t) => (
                    <div key={t.topic} className="flex items-center justify-between text-sm">
                      <div>
                        <p className="font-medium">{t.topic}</p>
                        <p className="text-xs text-muted-foreground">{t.subject}</p>
                      </div>
                      <Badge className="bg-emerald-600">{t.accuracy_pct}%</Badge>
                    </div>
                  )) : <p className="text-sm text-muted-foreground">No strong topics yet.</p>}
                </CardContent>
              </Card>

              <Card>
                <CardHeader><CardTitle className="text-base">Improvement Trend</CardTitle></CardHeader>
                <CardContent className="space-y-2">
                  {topicAnalytics?.improvement_trend?.length ? topicAnalytics.improvement_trend.map((t) => (
                    <div key={t.topic} className="flex items-center justify-between text-sm">
                      <p className="font-medium">{t.topic}</p>
                      <span className={t.delta_pct >= 0 ? "text-emerald-600 font-medium" : "text-red-600 font-medium"}>
                        {t.delta_pct >= 0 ? "+" : ""}{t.delta_pct}%
                      </span>
                    </div>
                  )) : <p className="text-sm text-muted-foreground">Not enough data for trends.</p>}
                </CardContent>
              </Card>
            </div>
          ) : null}

          {/* Per-student weak topic breakdown */}
          {topicAnalytics?.students?.length ? (
            <Card>
              <CardHeader><CardTitle className="text-base">Student Weak Topics</CardTitle></CardHeader>
              <CardContent>
                <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
                  {topicAnalytics.students.filter((s) => s.topics?.length).map((student) => (
                    <div key={student.student_key} className="rounded-lg border p-3">
                      <p className="font-semibold text-sm">{student.student_name}</p>
                      <ul className="mt-2 space-y-1">
                        {student.topics.map((t) => (
                          <li key={t.topic} className="flex justify-between text-xs text-muted-foreground">
                            <span>{t.topic}</span>
                            <span>{t.weak_count} weak answer{t.weak_count !== 1 ? "s" : ""}</span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  ))}
                </div>
              </CardContent>
            </Card>
          ) : null}

          {/* Charts */}
          {gradeDistribution.length > 0 && (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              <Card>
                <CardHeader><CardTitle className="text-base">Grade Distribution</CardTitle></CardHeader>
                <CardContent>
                  <ResponsiveContainer width="100%" height={220}>
                    <PieChart>
                      <Pie data={gradeDistribution} dataKey="count" nameKey="grade" cx="50%" cy="50%" outerRadius={80} label={({ grade, percentage }) => `${grade} ${percentage?.toFixed(0)}%`}>
                        {gradeDistribution.map((_: unknown, i: number) => (
                          <Cell key={`cell-${i}`} fill={COLORS[i % COLORS.length]} />
                        ))}
                      </Pie>
                      <Tooltip formatter={(v, name) => [v, name]} />
                    </PieChart>
                  </ResponsiveContainer>
                </CardContent>
              </Card>

              <Card>
                <CardHeader><CardTitle className="text-base">Grade Counts</CardTitle></CardHeader>
                <CardContent>
                  <ResponsiveContainer width="100%" height={220}>
                    <BarChart data={gradeDistribution} margin={{ top: 0, right: 0, left: -20, bottom: 0 }}>
                      <CartesianGrid strokeDasharray="3 3" className="stroke-border" />
                      <XAxis dataKey="grade" tick={{ fontSize: 12 }} />
                      <YAxis tick={{ fontSize: 12 }} />
                      <Tooltip />
                      <Bar dataKey="count" fill="#6366f1" radius={[4, 4, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </CardContent>
              </Card>
            </div>
          )}

          {/* Recent results table */}
          <Card>
            <CardHeader className="flex flex-row items-center justify-between">
              <CardTitle className="text-base">Recent Evaluations</CardTitle>
              <Link href="/results">
                <Button variant="ghost" size="sm">View all <ChevronRight className="h-4 w-4 ml-1" /></Button>
              </Link>
            </CardHeader>
            <CardContent>
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b text-left text-muted-foreground">
                      <th className="pb-2 font-medium">Student / File</th>
                      <th className="pb-2 font-medium">Subject</th>
                      <th className="pb-2 font-medium text-center">Marks</th>
                      <th className="pb-2 font-medium text-center">Grade</th>
                      <th className="pb-2 font-medium text-center">Status</th>
                      <th className="pb-2 font-medium text-right">Date</th>
                    </tr>
                  </thead>
                  <tbody>
                    {results.length ? results.map((r) => {
                      const evalId     = r.sheet_id ?? r.id;
                      const hasEval    = Boolean(r.student_name);
                      const primaryLabel  = r.display_name ?? r.original_filename;
                      const secondaryLabel = hasEval
                        ? `Roll: ${r.roll_number ?? "—"}`
                        : undefined;
                      return (
                      <tr
                        key={evalId}
                        className="border-b last:border-0 hover:bg-muted/30 transition-colors cursor-pointer"
                        onClick={() => router.push(`/dashboard/evaluation/${evalId}`)}
                        role="link"
                        tabIndex={0}
                        onKeyDown={(e) => {
                          if (e.key === "Enter" || e.key === " ") {
                            e.preventDefault();
                            router.push(`/dashboard/evaluation/${evalId}`);
                          }
                        }}
                      >
                        <td className="py-2.5 pr-2 max-w-[200px]">
                          <p className="truncate font-medium text-sm">{primaryLabel}</p>
                          {secondaryLabel && (
                            <p className="text-xs text-muted-foreground truncate">{secondaryLabel}</p>
                          )}
                          {!hasEval && (
                            <p className="text-xs text-muted-foreground/60 truncate">No evaluation yet</p>
                          )}
                        </td>
                        <td className="py-2.5 text-muted-foreground text-sm">{r.subject}</td>
                        <td className="py-2.5 text-center font-semibold text-sm">{r.marks}/{r.max_marks}</td>
                        <td className="py-2.5 text-center">
                          <Badge className={getGradeBg(r.grade)}>{r.grade}</Badge>
                        </td>
                        <td className="py-2.5 text-center">
                          <Badge className={getStatusColor(r.grading_status)}>{r.grading_status}</Badge>
                        </td>
                        <td className="py-2.5 text-right text-muted-foreground text-xs">{formatDate(r.uploaded_at)}</td>
                      </tr>
                      );
                    }) : (
                      <tr><td colSpan={6} className="py-8 text-center text-muted-foreground">No evaluations yet. Upload answer sheets to get started.</td></tr>
                    )}
                  </tbody>
                </table>
              </div>
            </CardContent>
          </Card>

          {/* Quick actions */}
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
            {[
              { label: "Upload Answer Sheets", href: "/upload",  icon: Upload,    color: "from-violet-500 to-purple-600" },
              { label: "View All Results",     href: "/results", icon: FileCheck, color: "from-blue-500 to-cyan-600" },
              { label: "Start AI Evaluation",  href: "/upload",  icon: Play,      color: "from-emerald-500 to-teal-600" },
            ].map((a) => (
              <Link key={a.href + a.label} href={a.href}>
                <Card className="card-hover cursor-pointer">
                  <CardContent className="p-5 flex items-center gap-3">
                    <div className={`h-10 w-10 rounded-xl flex items-center justify-center bg-gradient-to-br ${a.color}`}>
                      <a.icon className="h-5 w-5 text-white" />
                    </div>
                    <span className="font-medium text-sm">{a.label}</span>
                    <ChevronRight className="h-4 w-4 text-muted-foreground ml-auto" />
                  </CardContent>
                </Card>
              </Link>
            ))}
          </div>
        </div>
      )}
    </DashboardLayout>
  );
}

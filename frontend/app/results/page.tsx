"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Download, Search, FileText, Eye } from "lucide-react";
import Link from "next/link";
import { teacherApi, downloadBlob } from "@/lib/api";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { getGradeBg, getStatusColor, formatDate } from "@/lib/utils";
import { useAuth } from "@/contexts/AuthContext";
import { studentApi } from "@/lib/api";
import type { TeacherResultRow, ExamResultSummary } from "@/lib/types";

const GRADES = ["All", "A+", "A", "B+", "B", "C", "D", "F"];
const STATUS  = ["All", "completed", "draft", "uploaded", "failed"];

export default function ResultsPage() {
  const { isTeacher, isAdmin, isStudent } = useAuth();
  const [search,    setSearch]    = useState("");
  const [gradeFilter, setGrade]  = useState("All");
  const [statusFilter, setStatus]= useState("All");
  const [page, setPage]          = useState(1);

  const { data: teacherData, isLoading: tLoading } = useQuery({
    queryKey: ["teacher-results-page", page, gradeFilter, statusFilter],
    queryFn:  () => teacherApi.results({ page, page_size: 20 }).then((r) => r.data),
    enabled:  isTeacher || isAdmin,
  });

  const { data: studentData, isLoading: sLoading } = useQuery({
    queryKey: ["student-results-page", page],
    queryFn:  () => studentApi.results({ page, page_size: 20 }).then((r) => r.data),
    enabled:  isStudent,
  });

  const isLoading = tLoading || sLoading;

  const rawTeacherRows: TeacherResultRow[]   = teacherData?.results ?? teacherData?.items ?? [];
  const rawStudentRows: ExamResultSummary[]   = studentData?.results ?? studentData?.items ?? [];

  const filtered = isStudent
    ? rawStudentRows.filter((r) =>
        (gradeFilter === "All" || r.grade === gradeFilter) &&
        (search === "" ||
          r.exam_name.toLowerCase().includes(search.toLowerCase()) ||
          r.subject.toLowerCase().includes(search.toLowerCase()))
      )
    : rawTeacherRows.filter((r) => {
        const q = search.toLowerCase();
        const matchesSearch =
          search === "" ||
          (r.display_name  ?? r.original_filename).toLowerCase().includes(q) ||
          (r.student_name  ?? "").toLowerCase().includes(q) ||
          (r.roll_number   ?? "").toLowerCase().includes(q) ||
          (r.subject       ?? "").toLowerCase().includes(q) ||
          (r.exam_name     ?? "").toLowerCase().includes(q);
        return (
          (gradeFilter  === "All" || r.grade          === gradeFilter) &&
          (statusFilter === "All" || r.grading_status === statusFilter) &&
          matchesSearch
        );
      });

  const handleExportExcel = async () => {
    const { data } = await teacherApi.exportExcel();
    downloadBlob(data, "class-results.xlsx");
  };

  const handleStudentExcel = async (id: string) => {
    const { data } = await studentApi.downloadExcel(id);
    downloadBlob(data, `result-${id}.xlsx`);
  };

  const totalPages = isTeacher
    ? Math.ceil((teacherData?.total ?? 0) / 20)
    : Math.ceil((studentData?.total ?? 0) / 20);

  return (
    <DashboardLayout title="Results">
      <div className="space-y-5">
        {/* Toolbar */}
        <div className="flex flex-col sm:flex-row gap-3 items-start sm:items-center justify-between">
          <div className="flex gap-2 flex-wrap">
            <div className="relative">
              <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-muted-foreground" />
              <Input
                placeholder="Search results…"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                className="pl-8 h-8 w-52 text-sm"
              />
            </div>
            <select
              value={gradeFilter}
              onChange={(e) => setGrade(e.target.value)}
              className="h-8 rounded-md border bg-background px-2 text-sm text-foreground"
            >
              {GRADES.map((g) => <option key={g}>{g}</option>)}
            </select>
            {(isTeacher || isAdmin) && (
              <select
                value={statusFilter}
                onChange={(e) => setStatus(e.target.value)}
                className="h-8 rounded-md border bg-background px-2 text-sm text-foreground"
              >
                {STATUS.map((s) => <option key={s}>{s}</option>)}
              </select>
            )}
          </div>

          {(isTeacher || isAdmin) && (
            <Button variant="outline" size="sm" onClick={handleExportExcel} className="gap-1.5">
              <Download className="h-4 w-4" /> Export Excel
            </Button>
          )}
        </div>

        {/* Table */}
        <Card>
          <CardContent className="p-0">
            {isLoading ? (
              <div className="flex items-center justify-center h-40">
                <div className="h-7 w-7 rounded-full border-2 border-primary border-t-transparent animate-spin" />
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b bg-muted/30">
                      {isStudent ? (
                        <>
                          <th className="px-4 py-3 text-left font-medium text-muted-foreground">Exam</th>
                          <th className="px-4 py-3 text-left font-medium text-muted-foreground">Subject</th>
                          <th className="px-4 py-3 text-center font-medium text-muted-foreground">Marks</th>
                          <th className="px-4 py-3 text-center font-medium text-muted-foreground">%</th>
                          <th className="px-4 py-3 text-center font-medium text-muted-foreground">Grade</th>
                          <th className="px-4 py-3 text-right font-medium text-muted-foreground">Date</th>
                          <th className="px-4 py-3 text-right font-medium text-muted-foreground">Download</th>
                        </>
                      ) : (
                        <>
                          <th className="px-4 py-3 text-left font-medium text-muted-foreground">Student / File</th>
                          <th className="px-4 py-3 text-left font-medium text-muted-foreground">Roll No</th>
                          <th className="px-4 py-3 text-left font-medium text-muted-foreground">Subject</th>
                          <th className="px-4 py-3 text-center font-medium text-muted-foreground">Marks</th>
                          <th className="px-4 py-3 text-center font-medium text-muted-foreground">%</th>
                          <th className="px-4 py-3 text-center font-medium text-muted-foreground">Grade</th>
                          <th className="px-4 py-3 text-center font-medium text-muted-foreground">Status</th>
                          <th className="px-4 py-3 text-right font-medium text-muted-foreground">Date</th>
                          <th className="px-4 py-3 text-right font-medium text-muted-foreground">View</th>
                        </>
                      )}
                    </tr>
                  </thead>
                  <tbody>
                    {isStudent
                      ? (filtered as ExamResultSummary[]).map((r) => (
                          <tr key={r.id} className="border-b last:border-0 hover:bg-muted/20 transition-colors">
                            <td className="px-4 py-3 font-medium max-w-[180px] truncate">{r.exam_name}</td>
                            <td className="px-4 py-3 text-muted-foreground">{r.subject}</td>
                            <td className="px-4 py-3 text-center font-semibold">{r.marks}/{r.max_marks}</td>
                            <td className="px-4 py-3 text-center">{r.percentage?.toFixed(1)}%</td>
                            <td className="px-4 py-3 text-center"><Badge className={getGradeBg(r.grade)}>{r.grade}</Badge></td>
                            <td className="px-4 py-3 text-right text-muted-foreground text-xs">{formatDate(r.exam_date)}</td>
                            <td className="px-4 py-3 text-right">
                              <Button variant="ghost" size="icon" className="h-7 w-7" onClick={() => handleStudentExcel(r.id)}>
                                <Download className="h-3.5 w-3.5" />
                              </Button>
                            </td>
                          </tr>
                        ))
                      : (filtered as TeacherResultRow[]).map((r) => {
                          const evalId      = r.sheet_id ?? r.id;
                          const hasEval     = Boolean(r.student_name);
                          const primaryName = r.display_name ?? r.original_filename;
                          return (
                          <tr key={evalId} className="border-b last:border-0 hover:bg-muted/20 transition-colors">
                            <td className="px-4 py-3 max-w-[200px]">
                              <p className="font-medium truncate">{primaryName}</p>
                              {hasEval && r.exam_name && (
                                <p className="text-xs text-muted-foreground truncate">{r.exam_name}</p>
                              )}
                              {!hasEval && (
                                <p className="text-xs text-muted-foreground/60">Not evaluated</p>
                              )}
                            </td>
                            <td className="px-4 py-3 text-sm text-muted-foreground">
                              {r.roll_number ?? "—"}
                            </td>
                            <td className="px-4 py-3 text-muted-foreground">{r.subject}</td>
                            <td className="px-4 py-3 text-center font-semibold">
                              {r.grading_status === "completed"
                                ? `${r.marks}/${r.max_marks}`
                                : "—"}
                            </td>
                            <td className="px-4 py-3 text-center">
                              {r.grading_status === "completed"
                                ? `${r.percentage?.toFixed(1)}%`
                                : "—"}
                            </td>
                            <td className="px-4 py-3 text-center">
                              {r.grading_status === "completed" ? (
                                <Badge className={getGradeBg(r.grade)}>{r.grade}</Badge>
                              ) : (
                                <span className="text-muted-foreground">—</span>
                              )}
                            </td>
                            <td className="px-4 py-3 text-center"><Badge className={getStatusColor(r.grading_status)}>{r.grading_status}</Badge></td>
                            <td className="px-4 py-3 text-right text-muted-foreground text-xs">{formatDate(r.uploaded_at)}</td>
                            <td className="px-4 py-3 text-right">
                              <Link href={`/dashboard/evaluation/${evalId}`}>
                                <Button variant="ghost" size="icon" className="h-7 w-7" aria-label="View answer sheet">
                                  <Eye className="h-3.5 w-3.5" />
                                </Button>
                              </Link>
                            </td>
                          </tr>
                          );
                        })
                    }
                    {filtered.length === 0 && (
                      <tr>
                        <td colSpan={9} className="px-4 py-12 text-center text-muted-foreground">
                          <FileText className="h-10 w-10 mx-auto mb-3 opacity-30" />
                          <p>No results found.</p>
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            )}
          </CardContent>
        </Card>

        {/* Pagination */}
        {totalPages > 1 && (
          <div className="flex items-center justify-center gap-2">
            <Button variant="outline" size="sm" disabled={page === 1} onClick={() => setPage((p) => p - 1)}>
              Previous
            </Button>
            <span className="text-sm text-muted-foreground">Page {page} of {totalPages}</span>
            <Button variant="outline" size="sm" disabled={page === totalPages} onClick={() => setPage((p) => p + 1)}>
              Next
            </Button>
          </div>
        )}
      </div>
    </DashboardLayout>
  );
}

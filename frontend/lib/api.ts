import axios, { AxiosError, InternalAxiosRequestConfig } from "axios";

import type {
  ExamCreate,
  ExamDetail,
  ExamListResponse,
  ExamUpdate,
  OcrResponse,
  EvalJobDetail,
  EvalJobListResponse,
  EvalJobUpdate,
  EvalRunResponse,
  LoginResponse,
  ManualEvaluation,
  ManualEvaluationSave,
  ManualEvaluationSaveResponse,
  ManualEvaluationListResponse,
  SheetEvaluationDetail,
  TokenResponse,
  User,
} from "@/lib/types";

import type {
  PaperCreatePayload,
  PaperDetail,
  PaperListItem,
  GeneratedQuestionItem,
  QuestionTypeSpec,
  QualityCheckResult,
} from "./paper-generator-types";

import {

  clearSession,

  getAccessToken,

  getRefreshToken,

  getStoredUser,

  saveAccessToken,

  saveRefreshToken,

  saveSession,

  saveUser,

} from "@/lib/auth-storage";



export const BASE_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";



export const api = axios.create({

  baseURL: `${BASE_URL}/api/v1`,

  headers: { "Content-Type": "application/json" },

  timeout: 30_000,

});



const PUBLIC_AUTH_PATHS = [

  "/auth/login",

  "/auth/signup",

  "/auth/refresh",

  "/auth/forgot-password",

  "/auth/reset-password",

];



function isPublicAuthPath(url?: string): boolean {

  if (!url) return false;

  return PUBLIC_AUTH_PATHS.some((path) => url.includes(path));

}



function isOnLoginPage(): boolean {

  return typeof window !== "undefined" && window.location.pathname.startsWith("/login");

}



// ─── Request interceptor: attach Bearer token (skip public auth routes) ───────

api.interceptors.request.use((config: InternalAxiosRequestConfig) => {
  if (config.data instanceof FormData && config.headers) {
    delete config.headers["Content-Type"];
  }

  if (isPublicAuthPath(config.url)) {
    if (config.headers) {
      delete config.headers.Authorization;
    }
    return config;
  }

  const token = getAccessToken();
  if (token && config.headers) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});



// ─── Response interceptor: handle 401 + refresh ───────────────────────────────

let _refreshing = false;

let _queue: Array<{ resolve: (token: string) => void; reject: (err: unknown) => void }> = [];



function flushQueue(error: unknown, token: string | null = null) {

  const pending = _queue;

  _queue = [];

  pending.forEach(({ resolve, reject }) => {

    if (token) resolve(token);

    else reject(error);

  });

}



api.interceptors.response.use(

  (res) => res,

  async (error: AxiosError) => {

    const original = error.config as InternalAxiosRequestConfig & { _retry?: boolean };



    if (

      error.response?.status !== 401 ||

      original._retry ||

      isPublicAuthPath(original.url)

    ) {

      return Promise.reject(error);

    }



    original._retry = true;



    if (_refreshing) {

      return new Promise((resolve, reject) => {

        _queue.push({

          resolve: (token: string) => {

            if (original.headers) original.headers.Authorization = `Bearer ${token}`;

            resolve(api(original));

          },

          reject,

        });

      });

    }



    _refreshing = true;

    try {

      const refreshToken = getRefreshToken();

      if (!refreshToken) throw new Error("No refresh token");



      const { data } = await axios.post<TokenResponse>(`${BASE_URL}/api/v1/auth/refresh`, {

        refresh_token: refreshToken,

      }, { timeout: 15_000 });



      const newAccess = data.access_token;
      saveAccessToken(newAccess);
      if (data.refresh_token) {
        saveRefreshToken(data.refresh_token);
      }



      flushQueue(null, newAccess);



      if (original.headers) original.headers.Authorization = `Bearer ${newAccess}`;

      return api(original);

    } catch (refreshError) {

      flushQueue(refreshError);

      clearSession();

      if (typeof window !== "undefined" && !isOnLoginPage()) {

        window.location.href = "/login";

      }

      return Promise.reject(refreshError);

    } finally {

      _refreshing = false;

    }

  }

);



// ─── Auth endpoints ───────────────────────────────────────────────────────────



export const authApi = {

  login: async (email: string, password: string) => {

    const { data } = await api.post<LoginResponse>("/auth/login", { email, password });

    return data;

  },



  signup: (name: string, email: string, password: string, role: string) =>

    api.post("/auth/signup", { name, email, password, role }),



  me: async (): Promise<User> => {

    const { data } = await api.get<User>("/auth/me");

    saveUser(data);

    return data;

  },



  refresh: (refresh_token: string) =>

    api.post("/auth/refresh", { refresh_token }),



  forgotPassword: (email: string) =>

    api.post("/auth/forgot-password", { email }),



  resetPassword: (token: string, new_password: string) =>

    api.post("/auth/reset-password", { token, new_password }),



  googleLogin: (token: string) =>

    api.post("/auth/google-login", { token }),

};



/** Persist tokens + user from login response (no /me round-trip required). */

export function persistLoginResponse(data: LoginResponse): User {

  return saveSession(data);

}



/** Hydrate user from localStorage on cold start. */

export function hydrateStoredUser(): User | null {

  return getStoredUser();

}



// ─── Student endpoints ────────────────────────────────────────────────────────



export const studentApi = {

  dashboard: () => api.get("/student/dashboard"),

  profile: () => api.get("/student/profile"),

  updateProfile: (data: Record<string, unknown>) => api.patch("/student/profile", data),

  results: (params?: Record<string, unknown>) => api.get("/student/results", { params }),

  result: (id: string) => api.get(`/student/results/${id}`),

  feedback: (id: string) => api.get(`/student/results/${id}/feedback`),

  performance: () => api.get("/student/performance"),

  sheets: (params?: Record<string, unknown>) => api.get("/student/sheets", { params }),

  downloadExcel: (id: string) =>

    api.get(`/student/download-excel/${id}`, { responseType: "blob" }),

  downloadPdf: (id: string) =>

    api.get(`/student/download-pdf/${id}`, { responseType: "blob" }),

};



// ─── Teacher endpoints ────────────────────────────────────────────────────────



export const teacherApi = {

  profile: () => api.get("/teacher/profile"),

  updateProfile: (data: Record<string, unknown>) => api.patch("/teacher/profile", data),

  dashboard: () => api.get("/teacher/dashboard"),

  exams: (params?: Record<string, unknown>) => api.get("/teacher/exams", { params }),

  results: (params?: Record<string, unknown>) => api.get("/teacher/results", { params }),

  getSheet: (sheetId: string) =>
    api.get<SheetEvaluationDetail>(`/teacher/sheets/${sheetId}`),

  uploadSheets: (files: File[]) => {
    const fd = new FormData();
    files.forEach((f) => fd.append("files", f));
    return api.post("/teacher/upload-answer-sheets", fd);
  },

  uploadAnswerKey: (examId: string, file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return api.post(`/teacher/upload-answer-key?exam_id=${examId}`, fd);
  },

  startEvaluation: (data: Record<string, unknown>) =>

    api.post("/teacher/start-evaluation", data),

  exportExcel: (params?: Record<string, unknown>) =>

    api.get("/teacher/export-excel", { params, responseType: "blob" }),

  exportPdf: (params?: Record<string, unknown>) =>

    api.get("/teacher/export-pdf", { params, responseType: "blob" }),

};



// ─── Manual Evaluation endpoints ──────────────────────────────────────────────

export const manualEvaluationApi = {
  /** Load existing evaluation for a sheet (404 → null handled by caller). */
  getBySheet: (sheetId: string) =>
    api.get<ManualEvaluation>(`/manual-evaluation/sheet/${sheetId}`),

  /** Create or replace evaluation. */
  save: (data: ManualEvaluationSave) =>
    api.post<ManualEvaluationSaveResponse>("/manual-evaluation", data),

  /** Partial update. */
  update: (evalId: string, data: Partial<ManualEvaluationSave>) =>
    api.patch<ManualEvaluationSaveResponse>(`/manual-evaluation/${evalId}`, data),

  /** List saved manual evaluations for AI Evaluation picker. */
  list: (params?: {
    search?: string;
    subject?: string;
    status?: string;
    page?: number;
    page_size?: number;
  }) => api.get<ManualEvaluationListResponse>("/manual-evaluation/list", { params }),
};

// ─── Exam Management endpoints ────────────────────────────────────────────────

export const examApi = {
  /** List all exams for the current teacher (paginated). */
  list: (params?: { page?: number; page_size?: number; subject?: string; status?: string }) =>
    api.get<ExamListResponse>("/exams", { params }),

  /** Get single exam with all questions. */
  get: (id: string) =>
    api.get<ExamDetail>(`/exams/${id}`),

  /** Create a new exam (JSON). */
  create: (data: ExamCreate) =>
    api.post<ExamDetail>("/exams", data),

  /** Update exam metadata and/or replace questions. */
  update: (id: string, data: ExamUpdate) =>
    api.put<ExamDetail>(`/exams/${id}`, data),

  /** Delete an exam. */
  delete: (id: string) =>
    api.delete<{ message: string }>(`/exams/${id}`),

  /** Upload (or replace) the answer key PDF. Returns the updated ExamDetail. */
  uploadAnswerKey: (id: string, file: File) => {
    const form = new FormData();
    form.append("file", file);
    return api.post<ExamDetail>(`/exams/${id}/answer-key`, form, {
      headers: { "Content-Type": "multipart/form-data" },
    });
  },

  /**
   * Fetch the answer key PDF as an ArrayBuffer for the PDF viewer.
   * Returns an authenticated Blob (same pattern as fetchAuthenticatedFile).
   */
  fetchAnswerKey: async (id: string): Promise<{ arrayBuffer: ArrayBuffer; contentType: string }> => {
    const response = await api.get<Blob>(`/exams/${id}/answer-key`, { responseType: "blob" });
    const blob        = response.data;
    const contentType = String(response.headers["content-type"] ?? "application/pdf");
    const arrayBuffer = await blob.arrayBuffer();
    return { arrayBuffer, contentType };
  },

  /** OCR the question paper and extract question stems. */
  triggerOcrQuestions: (id: string) =>
    api.post<OcrResponse>(`/exams/${id}/ocr-questions`),

  /** OCR the answer key and map expected answers to questions. */
  triggerOcr: (id: string) =>
    api.post<OcrResponse>(`/exams/${id}/ocr`),

  /** Generate AI model answers when answer key was skipped. */
  generateModelAnswers: (id: string) =>
    api.post<OcrResponse>(`/exams/${id}/generate-model-answers`),

  uploadQuestionPaper: (id: string, file: File) => {
    const form = new FormData();
    form.append("file", file);
    return api.post<ExamDetail>(`/exams/${id}/question-paper`, form, {
      headers: { "Content-Type": "multipart/form-data" },
    });
  },

  fetchQuestionPaper: async (id: string): Promise<{ arrayBuffer: ArrayBuffer; contentType: string }> => {
    const response = await api.get<Blob>(`/exams/${id}/question-paper`, { responseType: "blob" });
    const blob = response.data;
    const contentType = String(response.headers["content-type"] ?? "application/pdf");
    const arrayBuffer = await blob.arrayBuffer();
    return { arrayBuffer, contentType };
  },
};

// ─── Admin endpoints ──────────────────────────────────────────────────────────



export const adminApi = {

  dashboard: () => api.get("/admin/dashboard"),

  stats: () => api.get("/admin/stats"),

  users: (params?: Record<string, unknown>) => api.get("/admin/users", { params }),

  gradeDistribution: () => api.get("/admin/grade-distribution"),

  recentUploads: (params?: Record<string, unknown>) =>

    api.get("/admin/recent-uploads", { params }),

  recentActivities: (params?: Record<string, unknown>) =>

    api.get("/admin/recent-activities", { params }),

  exportAll: () => api.get("/admin/export-all-results", { responseType: "blob" }),

  updateUserStatus: (id: string, action: string) =>

    api.patch(`/admin/users/${id}/status?action=${action}`),

};



// ─── Subscription endpoints ───────────────────────────────────────────────────



export const subscriptionApi = {

  plans: () => api.get("/subscription/plans"),

  current: () => api.get("/subscription/current"),

  create: (data: Record<string, unknown>) => api.post("/subscription/create", data),

  upgrade: (data: Record<string, unknown>) => api.post("/subscription/upgrade", data),

  cancel: (data: Record<string, unknown>) => api.post("/subscription/cancel", data),

};



// ─── Payment endpoints ────────────────────────────────────────────────────────



export const paymentApi = {

  createOrder: (data: Record<string, unknown>) => api.post("/payment/create-order", data),

  verify: (data: Record<string, unknown>) => api.post("/payment/verify", data),

  history: (params?: Record<string, unknown>) => api.get("/payment/history", { params }),

  invoice: (id: string) => api.get(`/payment/invoice/${id}`),

};



// ─── Download helper ──────────────────────────────────────────────────────────



/** Fetch an uploaded answer sheet file with auth (for PDF/image viewer). */
export interface AuthenticatedFileResult {
  blob: Blob;
  arrayBuffer: ArrayBuffer;
  contentType: string;
}

async function parseBlobError(blob: Blob): Promise<string> {
  try {
    const text = await blob.text();
    const payload = JSON.parse(text) as { detail?: string; message?: string };
    return payload.detail ?? payload.message ?? "Failed to fetch file.";
  } catch {
    return "Failed to fetch file.";
  }
}

export async function fetchAuthenticatedFile(fileId: string): Promise<AuthenticatedFileResult> {
  const response = await api.get<Blob>(`/files/${fileId}`, { responseType: "blob" });
  const blob = response.data;
  const contentType = String(response.headers["content-type"] ?? "");

  if (contentType.includes("application/json")) {
    throw new Error(await parseBlobError(blob));
  }

  if (blob.size === 0) {
    throw new Error("File response was empty.");
  }

  const arrayBuffer = await blob.arrayBuffer();
  return { blob, arrayBuffer, contentType };
}

// ─── AI Evaluation Pipeline ───────────────────────────────────────────────────

export const evaluationPipelineApi = {
  /** Upload one or more student PDF answer sheets linked to an exam. */
  create: (examId: string, files: File[]) => {
    const fd = new FormData();
    fd.append("exam_id", examId);
    files.forEach((f) => fd.append("files", f));
    return api.post<EvalJobDetail[]>("/evaluations", fd, {
      headers: { "Content-Type": "multipart/form-data" },
      timeout: 120_000,
    });
  },

  /** List evaluation jobs with optional filters. */
  list: (params?: { exam_id?: string; status?: string; page?: number; page_size?: number }) =>
    api.get<EvalJobListResponse>("/evaluations", { params }),

  /** Get single job detail (includes question_results). */
  get: (id: string) => api.get<EvalJobDetail>(`/evaluations/${id}`),

  /** Update student info and/or question results (teacher review). */
  update: (id: string, data: EvalJobUpdate) =>
    api.put<EvalJobDetail>(`/evaluations/${id}`, data),

  /** Run AI evaluation on an uploaded job (long-running — extended timeout). */
  run: (id: string) =>
    api.post<EvalRunResponse>(`/evaluations/${id}/run`, {}, { timeout: 600_000 }),

  /** Create or reuse AI job from an existing manual evaluation (shared PDF). */
  fromManual: (manualEvalId: string) =>
    api.post<EvalJobDetail>(`/evaluations/from-manual/${manualEvalId}`),

  /** Fetch the uploaded student answer-sheet PDF as ArrayBuffer. */
  fetchPdf: async (id: string): Promise<{ arrayBuffer: ArrayBuffer }> => {
    const response = await api.get<Blob>(`/evaluations/${id}/pdf`, { responseType: "blob" });
    const blob = response.data;
    if (blob.size === 0) throw new Error("PDF response was empty.");
    const ab = await blob.arrayBuffer();
    return { arrayBuffer: ab };
  },

  /** Download Excel for a single job. */
  exportSingle: (id: string) =>
    api.get<Blob>(`/evaluations/${id}/export`, { responseType: "blob" }),

  /** Download Excel for all jobs (optionally filtered by exam). */
  exportAll: (examId?: string) =>
    api.get<Blob>("/evaluations/export", {
      responseType: "blob",
      params: examId ? { exam_id: examId } : undefined,
    }),

  /** Delete a job. */
  delete: (id: string) => api.delete(`/evaluations/${id}`),

  /** Get OCR answer-block to question mapping for teacher review. */
  getMapping: (id: string) =>
    api.get<{
      job_id: string;
      blocks: Array<{
        block_id: string;
        text: string;
        page: number;
        detected_label?: string | null;
        detected_q_number?: number | null;
      }>;
      mappings: Array<{
        question_number: number;
        answer_block_id?: string | null;
        answer_text: string;
        confidence_pct: number;
        needs_review: boolean;
        mapping_method: string;
      }>;
      global_confidence_pct: number;
      unanswered: number[];
    }>(`/evaluations/${id}/mapping`),

  /** Apply manual mapping assignments and re-grade. */
  updateMapping: (
    id: string,
    data: {
      assignments: Array<{
        question_number: number;
        block_id?: string;
        answer_text?: string;
      }>;
      regrade?: boolean;
    },
  ) => api.put<EvalRunResponse>(`/evaluations/${id}/mapping`, data),
};

// ─── AI Exam Paper Generator ────────────────────────────────────────────────────

export const paperGeneratorApi = {
  list: () =>
    api.get<{ total: number; papers: PaperListItem[] }>("/papers"),

  create: (data: PaperCreatePayload) =>
    api.post<PaperDetail>("/papers", data),

  get: (id: string) =>
    api.get<PaperDetail>(`/papers/${id}`),

  update: (id: string, data: Record<string, unknown>) =>
    api.put<PaperDetail>(`/papers/${id}`, data),

  delete: (id: string) =>
    api.delete(`/papers/${id}`),

  uploadSyllabus: (
    id: string,
    options: { file?: File | null; manualText?: string },
  ) => {
    const fd = new FormData();
    if (options.file) {
      fd.append("file", options.file);
    }
    const text = options.manualText?.trim();
    if (text) {
      fd.append("manual_text", text);
    }
    return api.post(`/papers/${id}/syllabus`, fd, { timeout: 300_000 });
  },

  submitManualSyllabus: (id: string, manualText: string) =>
    api.put(`/papers/${id}/syllabus/manual`, { manual_text: manualText }),

  uploadPreviousPaper: (id: string, file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return api.post(`/papers/${id}/previous-papers`, fd, { timeout: 300_000 });
  },

  deletePreviousPaper: (id: string, prevId: string) =>
    api.delete(`/papers/${id}/previous-papers/${prevId}`),

  updateBlueprint: (id: string, data: {
    difficulty_preset: string;
    difficulty_custom?: Record<string, number>;
    bloom_distribution?: Record<string, number>;
    question_types: QuestionTypeSpec[];
  }) => api.put<PaperDetail>(`/papers/${id}/blueprint`, data),

  generate: (id: string, body?: { regenerate_all?: boolean; question_id?: string }) =>
    api.post<{ paper_id: string; questions_created: number; message: string }>(
      `/papers/${id}/generate`,
      body ?? {},
      { timeout: 600_000 },
    ),

  saveQuestions: (id: string, questions: GeneratedQuestionItem[]) =>
    api.put<PaperDetail>(`/papers/${id}/questions`, { questions }),

  qualityCheck: (id: string) =>
    api.post<QualityCheckResult>(`/papers/${id}/quality-check`),

  saveAsExam: (id: string) =>
    api.post<{ exam_id: string; message: string }>(`/papers/${id}/save-as-exam`),

  exportPdf: (id: string) =>
    api.get<Blob>(`/papers/${id}/export/pdf`, { responseType: "blob" }),

  versions: (id: string) =>
    api.get<Array<{ id: string; version_number: number; label?: string; created_at: string }>>(
      `/papers/${id}/versions`,
    ),
};

export function downloadBlob(blob: Blob, filename: string) {

  const url = URL.createObjectURL(blob);

  const a = document.createElement("a");

  a.href = url;

  a.download = filename;

  a.click();

  URL.revokeObjectURL(url);

}



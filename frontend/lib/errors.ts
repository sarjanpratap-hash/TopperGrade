import type { AxiosError } from "axios";

interface ApiErrorBody {
  detail?: string | Array<{ msg?: string; message?: string }>;
  message?: string;
}

/** Extract a human-readable message from a FastAPI / axios error. */
export function getApiErrorMessage(error: unknown, fallback = "Something went wrong. Please try again."): string {
  const axiosErr = error as AxiosError<ApiErrorBody>;
  const data = axiosErr.response?.data;

  if (!data) {
    return axiosErr.message || fallback;
  }

  if (typeof data.detail === "string") {
    return data.detail;
  }

  if (Array.isArray(data.detail) && data.detail.length > 0) {
    const first = data.detail[0];
    return first.msg ?? first.message ?? fallback;
  }

  if (data.message) {
    return data.message;
  }

  return fallback;
}

"use client";

import { FileText, Loader2, X } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

export interface StudentFileRow {
  id: string;
  file: File;
  pages: number | null;
  status: "pending" | "ready" | "uploading" | "evaluating" | "done" | "error";
  progress: number;
  error?: string;
}

function formatBytes(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function statusLabel(status: StudentFileRow["status"]) {
  const map: Record<StudentFileRow["status"], string> = {
    pending: "Pending",
    ready: "Ready",
    uploading: "Uploading",
    evaluating: "Evaluating",
    done: "Done",
    error: "Failed",
  };
  return map[status];
}

interface StudentFileListProps {
  files: StudentFileRow[];
  onRemove: (id: string) => void;
  disabled?: boolean;
}

export function StudentFileList({ files, onRemove, disabled }: StudentFileListProps) {
  if (!files.length) return null;

  return (
    <div className="space-y-2">
      {files.map((item) => (
        <div key={item.id} className="rounded-xl border p-3 space-y-2 bg-muted/10">
          <div className="flex items-center gap-2">
            <FileText className="h-4 w-4 text-primary shrink-0" />
            <div className="flex-1 min-w-0">
              <p className="text-sm font-medium truncate">{item.file.name}</p>
              <p className="text-xs text-muted-foreground">
                {formatBytes(item.file.size)}
                {item.pages != null
                  ? ` · ${item.pages} page${item.pages !== 1 ? "s" : ""}`
                  : " · counting pages…"}
              </p>
            </div>
            <Badge
              variant="outline"
              className={cn(
                "text-[10px] shrink-0",
                item.status === "done" && "text-green-700 border-green-300",
                item.status === "error" && "text-destructive border-destructive/30",
                (item.status === "uploading" || item.status === "evaluating") && "text-primary border-primary/30",
              )}
            >
              {(item.status === "uploading" || item.status === "evaluating") && (
                <Loader2 className="h-2.5 w-2.5 mr-1 animate-spin inline" />
              )}
              {statusLabel(item.status)}
            </Badge>
            <button
              type="button"
              onClick={() => onRemove(item.id)}
              disabled={disabled || item.status === "uploading" || item.status === "evaluating"}
              className="h-7 w-7 flex items-center justify-center rounded-md text-muted-foreground hover:text-destructive hover:bg-destructive/10 disabled:opacity-40"
              aria-label={`Remove ${item.file.name}`}
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
          {item.progress > 0 && (
            <div className="h-1.5 rounded-full bg-muted overflow-hidden">
              <div
                className="h-full bg-primary transition-all duration-300"
                style={{ width: `${Math.min(100, item.progress)}%` }}
              />
            </div>
          )}
          {item.error && <p className="text-xs text-destructive">{item.error}</p>}
        </div>
      ))}
    </div>
  );
}

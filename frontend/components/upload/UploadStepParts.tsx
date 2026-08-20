"use client";

import { useId } from "react";
import { Loader2, Upload } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";

interface StepSectionHeaderProps {
  step: number;
  title: string;
  required?: boolean;
  description?: string;
}

export function StepSectionHeader({
  step,
  title,
  required = false,
  description,
}: StepSectionHeaderProps) {
  return (
    <div className="space-y-1">
      <div className="flex items-center gap-2 flex-wrap">
        <span className="h-6 w-6 rounded-full bg-primary text-primary-foreground flex items-center justify-center text-xs font-bold shrink-0">
          {step}
        </span>
        <h2 className="text-base font-semibold">{title}</h2>
        {required ? (
          <Badge variant="outline" className="text-[10px] text-destructive border-destructive/30 bg-destructive/5">
            Required
          </Badge>
        ) : (
          <Badge variant="outline" className="text-[10px] text-muted-foreground">
            Optional
          </Badge>
        )}
      </div>
      {description && (
        <p className="text-xs text-muted-foreground pl-8">{description}</p>
      )}
    </div>
  );
}

interface PasteOrUploadBoxProps {
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
  onFileSelect: (file: File) => void;
  uploadLabel?: string;
  accept?: string;
  disabled?: boolean;
  loading?: boolean;
  rows?: number;
  className?: string;
}

export function PasteOrUploadBox({
  value,
  onChange,
  placeholder,
  onFileSelect,
  uploadLabel = "Or upload a file",
  accept = "application/pdf",
  disabled = false,
  loading = false,
  rows = 6,
  className,
}: PasteOrUploadBoxProps) {
  const inputId = useId();

  return (
    <div className={cn("rounded-xl border overflow-hidden bg-background", className)}>
      <Textarea
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        rows={rows}
        disabled={disabled || loading}
        className="border-0 rounded-none resize-y min-h-[140px] focus-visible:ring-0 focus-visible:ring-offset-0"
      />
      <label
        htmlFor={inputId}
        className={cn(
          "w-full flex items-center justify-center gap-2 py-2.5 bg-muted/50 border-t text-sm text-muted-foreground transition-colors",
          disabled || loading
            ? "opacity-50 cursor-not-allowed"
            : "cursor-pointer hover:bg-muted/80",
        )}
      >
        {loading ? (
          <Loader2 className="h-4 w-4 animate-spin" />
        ) : (
          <Upload className="h-4 w-4" />
        )}
        {uploadLabel}
        <input
          id={inputId}
          type="file"
          accept={accept}
          className="sr-only"
          disabled={disabled || loading}
          onChange={(e) => {
            const file = e.target.files?.[0];
            if (file) onFileSelect(file);
            e.target.value = "";
          }}
        />
      </label>
    </div>
  );
}

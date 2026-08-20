import { cn } from "@/lib/utils";
import { GraduationCap } from "lucide-react";

export function Logo({
  className,
  iconClassName,
  showText = true,
  size = "md",
}: {
  className?: string;
  iconClassName?: string;
  showText?: boolean;
  size?: "sm" | "md" | "lg";
}) {
  const sizes = {
    sm: { box: "h-8 w-8", icon: "h-4 w-4", text: "text-base" },
    md: { box: "h-9 w-9", icon: "h-5 w-5", text: "text-xl" },
    lg: { box: "h-11 w-11", icon: "h-6 w-6", text: "text-2xl" },
  };
  const s = sizes[size];

  return (
    <div className={cn("flex items-center gap-2.5", className)}>
      <div
        className={cn(
          "rounded-xl gradient-brand flex items-center justify-center shadow-lg shadow-brand-600/20",
          s.box,
          iconClassName,
        )}
      >
        <GraduationCap className={cn("text-white", s.icon)} />
      </div>
      {showText && (
        <span className={cn("font-bold tracking-tight gradient-text", s.text)}>
          TopperGrade
        </span>
      )}
    </div>
  );
}

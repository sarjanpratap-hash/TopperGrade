"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  LayoutDashboard, Upload, FileText, BarChart3, Settings,
  Users, CreditCard, LogOut, GraduationCap, BookOpen, ShieldCheck, ChevronLeft,
  ClipboardList, Sparkles, Wand2,
} from "lucide-react";
import { useAuth } from "@/contexts/AuthContext";
import { Logo } from "@/components/brand/Logo";
import { cn } from "@/lib/utils";

interface NavItem { label: string; href: string; icon: React.ElementType; badge?: string; }

const teacherNav: NavItem[] = [
  { label: "Dashboard",    href: "/dashboard",    icon: LayoutDashboard },
  { label: "Upload",       href: "/upload",       icon: Upload },
  { label: "Results",      href: "/results",      icon: FileText },
  { label: "Exams",        href: "/exams",        icon: ClipboardList },
  { label: "AI Paper Gen", href: "/papers",       icon: Wand2, badge: "Pro" },
  { label: "AI Evaluate",  href: "/evaluations",  icon: Sparkles },
  { label: "Analytics",    href: "/dashboard#analytics", icon: BarChart3 },
  { label: "Subscription", href: "/subscription", icon: CreditCard },
  { label: "Settings",     href: "/settings",     icon: Settings },
];

const studentNav: NavItem[] = [
  { label: "Dashboard",   href: "/student",    icon: LayoutDashboard },
  { label: "My Results",  href: "/results",    icon: FileText },
  { label: "Performance", href: "/student#performance", icon: BarChart3 },
  { label: "Settings",    href: "/settings",   icon: Settings },
];

const adminNav: NavItem[] = [
  { label: "Dashboard",   href: "/admin",      icon: ShieldCheck },
  { label: "Users",       href: "/admin/users",icon: Users },
  { label: "Analytics",   href: "/admin/analytics", icon: BarChart3 },
  { label: "Subscriptions",href:"/admin/subscriptions",icon: CreditCard },
  { label: "Settings",    href: "/settings",   icon: Settings },
];

interface SidebarProps { collapsed?: boolean; onToggle?: () => void; }

export function Sidebar({ collapsed = false, onToggle }: SidebarProps) {
  const pathname = usePathname();
  const { user, logout, isAdmin, isTeacher } = useAuth();

  const navItems = isAdmin ? adminNav : isTeacher ? teacherNav : studentNav;
  const roleLabel = isAdmin ? "Admin" : isTeacher ? "Teacher" : "Student";
  const RoleIcon = isAdmin ? ShieldCheck : isTeacher ? BookOpen : GraduationCap;

  return (
    <aside
      className={cn(
        "flex flex-col h-full border-r bg-card/50 backdrop-blur-xl transition-all duration-300",
        collapsed ? "w-[4.5rem]" : "w-64",
      )}
    >
      <div className={cn("flex items-center h-16 px-4 border-b", collapsed && "justify-center px-2")}>
        <Logo showText={!collapsed} size="sm" />
      </div>

      {!collapsed && user && (
        <div className="mx-3 mt-3 rounded-xl border bg-muted/30 p-3">
          <div className="flex items-center gap-2.5">
            <div className="h-9 w-9 rounded-full gradient-brand flex items-center justify-center text-white text-sm font-bold flex-shrink-0 shadow-md">
              {user.name.charAt(0).toUpperCase()}
            </div>
            <div className="min-w-0">
              <p className="text-sm font-semibold truncate">{user.name}</p>
              <div className="flex items-center gap-1">
                <RoleIcon className="h-3 w-3 text-muted-foreground" />
                <p className="text-xs text-muted-foreground">{roleLabel}</p>
              </div>
            </div>
          </div>
        </div>
      )}

      <nav className="flex-1 overflow-y-auto py-3 px-2 space-y-0.5">
        {navItems.map((item) => {
          const active = pathname === item.href || pathname.startsWith(item.href + "/");
          return (
            <Link
              key={item.href}
              href={item.href}
              className={cn(
                "flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium transition-all",
                active
                  ? "bg-primary text-primary-foreground shadow-md shadow-primary/20"
                  : "text-muted-foreground hover:bg-muted/60 hover:text-foreground",
                collapsed && "justify-center px-2",
              )}
              title={collapsed ? item.label : undefined}
            >
              <item.icon className={cn("h-4 w-4 flex-shrink-0", active && "text-primary-foreground")} />
              {!collapsed && <span>{item.label}</span>}
              {!collapsed && item.badge && (
                <span className="ml-auto text-[10px] font-semibold bg-primary/15 text-primary rounded-full px-2 py-0.5">
                  {item.badge}
                </span>
              )}
            </Link>
          );
        })}
      </nav>

      <div className={cn("border-t p-2 space-y-0.5", collapsed && "px-1")}>
        <button
          type="button"
          onClick={logout}
          className={cn(
            "flex items-center gap-3 w-full rounded-xl px-3 py-2.5 text-sm font-medium text-muted-foreground hover:bg-destructive/10 hover:text-destructive transition-colors",
            collapsed && "justify-center px-2",
          )}
          title={collapsed ? "Sign out" : undefined}
        >
          <LogOut className="h-4 w-4 flex-shrink-0" />
          {!collapsed && "Sign out"}
        </button>

        {onToggle && (
          <button
            type="button"
            onClick={onToggle}
            className={cn(
              "flex items-center gap-3 w-full rounded-xl px-3 py-2 text-xs text-muted-foreground hover:bg-muted/60 transition-colors",
              collapsed && "justify-center",
            )}
          >
            <ChevronLeft className={cn("h-3.5 w-3.5 transition-transform", collapsed && "rotate-180")} />
            {!collapsed && "Collapse"}
          </button>
        )}
      </div>
    </aside>
  );
}

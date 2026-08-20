"use client";

import { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useTheme } from "next-themes";
import {
  Bell, Moon, Sun, Menu, Search, ChevronDown, LogOut, Settings, User, Plus,
} from "lucide-react";
import { Sidebar } from "./Sidebar";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useAuth } from "@/contexts/AuthContext";
import { cn } from "@/lib/utils";

export function DashboardLayout({
  children,
  title,
  fullWidth = false,
}: {
  children: React.ReactNode;
  title?: string;
  fullWidth?: boolean;
}) {
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  const { theme, setTheme } = useTheme();
  const { user, logout, isAdmin, isTeacher } = useAuth();
  const pathname = usePathname();

  const dashboardHref = isAdmin ? "/admin" : isTeacher ? "/dashboard" : "/student";
  const quickActionHref = isTeacher ? "/upload" : dashboardHref;

  return (
    <div className="flex h-screen overflow-hidden bg-background">
      <div className="hidden md:flex flex-shrink-0">
        <Sidebar collapsed={collapsed} onToggle={() => setCollapsed((v) => !v)} />
      </div>

      {mobileOpen && (
        <div className="fixed inset-0 z-40 flex md:hidden">
          <div className="fixed inset-0 bg-black/50 backdrop-blur-sm" onClick={() => setMobileOpen(false)} />
          <div className="relative w-64 flex-shrink-0 z-50 animate-slide-in-left">
            <Sidebar onToggle={() => setMobileOpen(false)} />
          </div>
        </div>
      )}

      <div className="flex flex-1 flex-col overflow-hidden">
        <header className="sticky top-0 z-30 flex h-16 items-center justify-between gap-4 border-b bg-background/80 backdrop-blur-xl px-4 lg:px-6">
          <div className="flex items-center gap-3 min-w-0 flex-1">
            <Button
              variant="ghost"
              size="icon"
              className="md:hidden shrink-0 rounded-lg"
              onClick={() => setMobileOpen(true)}
            >
              <Menu className="h-4 w-4" />
            </Button>
            {title && (
              <h1 className="text-lg font-semibold truncate hidden sm:block">{title}</h1>
            )}
            <div className="relative max-w-md flex-1 hidden lg:block">
              <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
              <Input
                placeholder="Search exams, students, results…"
                className="pl-9 h-9 bg-muted/40 border-transparent focus-visible:bg-background"
              />
            </div>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <Link href={quickActionHref}>
              <Button variant="gradient" size="sm" className="hidden sm:flex gap-1.5 shadow-md shadow-brand-600/20">
                <Plus className="h-3.5 w-3.5" />
                Quick upload
              </Button>
            </Link>

            <Button
              variant="ghost"
              size="icon"
              className="rounded-lg"
              onClick={() => setTheme(theme === "dark" ? "light" : "dark")}
            >
              <Sun className="h-4 w-4 dark:hidden" />
              <Moon className="h-4 w-4 hidden dark:block" />
            </Button>

            <Button variant="ghost" size="icon" className="rounded-lg relative">
              <Bell className="h-4 w-4" />
              <span className="absolute top-2 right-2 h-1.5 w-1.5 rounded-full bg-primary" />
            </Button>

            {user && (
              <div className="relative">
                <button
                  type="button"
                  onClick={() => setProfileOpen((v) => !v)}
                  className="flex items-center gap-2 rounded-xl pl-1 pr-2 py-1 hover:bg-muted/60 transition-colors"
                >
                  <div className="h-8 w-8 rounded-full gradient-brand flex items-center justify-center text-white text-sm font-bold shadow-md">
                    {user.name.charAt(0).toUpperCase()}
                  </div>
                  <ChevronDown className="h-3.5 w-3.5 text-muted-foreground hidden sm:block" />
                </button>

                {profileOpen && (
                  <div
                    className="absolute right-0 mt-2 w-52 rounded-xl border bg-popover shadow-xl p-1 z-50"
                    onMouseLeave={() => setProfileOpen(false)}
                  >
                    <div className="px-3 py-2 border-b mb-1">
                      <p className="text-sm font-medium truncate">{user.name}</p>
                      <p className="text-xs text-muted-foreground truncate">{user.email}</p>
                    </div>
                    <Link
                      href={dashboardHref}
                      className="flex items-center gap-2 px-3 py-2 text-sm rounded-lg hover:bg-muted"
                      onClick={() => setProfileOpen(false)}
                    >
                      <User className="h-4 w-4" /> Dashboard
                    </Link>
                    <Link
                      href="/settings"
                      className={cn(
                        "flex items-center gap-2 px-3 py-2 text-sm rounded-lg hover:bg-muted",
                        pathname === "/settings" && "bg-muted",
                      )}
                      onClick={() => setProfileOpen(false)}
                    >
                      <Settings className="h-4 w-4" /> Settings
                    </Link>
                    <button
                      type="button"
                      onClick={() => { setProfileOpen(false); logout(); }}
                      className="flex items-center gap-2 w-full px-3 py-2 text-sm text-destructive rounded-lg hover:bg-muted"
                    >
                      <LogOut className="h-4 w-4" /> Sign out
                    </button>
                  </div>
                )}
              </div>
            )}
          </div>
        </header>

        <main className="flex-1 overflow-y-auto">
          <div
            className={cn(
              "mx-auto p-4 lg:p-6 animate-fade-in",
              fullWidth ? "max-w-[1600px] w-full" : "max-w-7xl",
            )}
          >
            {title && <h1 className="text-lg font-semibold mb-4 sm:hidden">{title}</h1>}
            {children}
          </div>
        </main>
      </div>
    </div>
  );
}

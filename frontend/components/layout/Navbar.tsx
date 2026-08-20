"use client";

import { useState } from "react";
import Link from "next/link";
import { useTheme } from "next-themes";
import { Moon, Sun, Menu, X, Bell, ChevronDown, LogOut, Settings, User } from "lucide-react";
import { useAuth } from "@/contexts/AuthContext";
import { Button } from "@/components/ui/button";
import { Logo } from "@/components/brand/Logo";

export function Navbar() {
  const { theme, setTheme } = useTheme();
  const { user, logout, isAdmin, isTeacher } = useAuth();
  const [menuOpen, setMenuOpen] = useState(false);
  const [dropOpen, setDropOpen] = useState(false);

  const dashboardHref =
    isAdmin ? "/admin" : isTeacher ? "/dashboard" : "/student";

  const navLinks = [
    { label: "Features", href: "/#features" },
    { label: "How it works", href: "/#how-it-works" },
    { label: "Pricing", href: "/#pricing" },
    { label: "About", href: "/#about" },
  ];

  return (
    <nav className="sticky top-0 z-50 border-b border-border/60 bg-background/70 backdrop-blur-xl supports-[backdrop-filter]:bg-background/60">
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        <div className="flex h-16 items-center justify-between">
          <Link href="/">
            <Logo size="sm" />
          </Link>

          <div className="hidden md:flex items-center gap-1">
            {navLinks.map((l) => (
              <Link
                key={l.href}
                href={l.href}
                className="px-3 py-2 text-sm text-muted-foreground hover:text-foreground rounded-lg hover:bg-muted/60 transition-colors"
              >
                {l.label}
              </Link>
            ))}
          </div>

          <div className="flex items-center gap-2">
            <Button
              variant="ghost"
              size="icon"
              onClick={() => setTheme(theme === "dark" ? "light" : "dark")}
              aria-label="Toggle theme"
              className="rounded-lg"
            >
              <Sun className="h-4 w-4 rotate-0 scale-100 transition-all dark:-rotate-90 dark:scale-0" />
              <Moon className="absolute h-4 w-4 rotate-90 scale-0 transition-all dark:rotate-0 dark:scale-100" />
            </Button>

            {user ? (
              <>
                <Button variant="ghost" size="icon" className="rounded-lg hidden sm:flex">
                  <Bell className="h-4 w-4" />
                </Button>

                <div className="relative">
                  <button
                    type="button"
                    onClick={() => setDropOpen((v) => !v)}
                    className="flex items-center gap-2 rounded-xl px-2 py-1.5 hover:bg-muted/60 transition-colors"
                  >
                    <div className="h-8 w-8 rounded-full gradient-brand flex items-center justify-center text-white text-sm font-bold shadow-md">
                      {user.name.charAt(0).toUpperCase()}
                    </div>
                    <span className="hidden sm:block text-sm font-medium max-w-[100px] truncate">{user.name}</span>
                    <ChevronDown className="h-3.5 w-3.5 text-muted-foreground" />
                  </button>

                  {dropOpen && (
                    <div
                      className="absolute right-0 mt-2 w-52 rounded-xl border bg-popover/95 backdrop-blur p-1 shadow-xl"
                      onMouseLeave={() => setDropOpen(false)}
                    >
                      <div className="px-3 py-2 text-xs text-muted-foreground border-b mb-1">
                        <p className="font-medium text-foreground truncate">{user.name}</p>
                        <p className="truncate">{user.email}</p>
                      </div>
                      <Link
                        href={dashboardHref}
                        className="flex items-center gap-2 w-full px-3 py-2 text-sm hover:bg-muted rounded-lg"
                        onClick={() => setDropOpen(false)}
                      >
                        <User className="h-4 w-4" /> Dashboard
                      </Link>
                      <Link
                        href="/settings"
                        className="flex items-center gap-2 w-full px-3 py-2 text-sm hover:bg-muted rounded-lg"
                        onClick={() => setDropOpen(false)}
                      >
                        <Settings className="h-4 w-4" /> Settings
                      </Link>
                      <button
                        type="button"
                        onClick={() => { setDropOpen(false); logout(); }}
                        className="flex items-center gap-2 w-full px-3 py-2 text-sm text-destructive hover:bg-muted rounded-lg"
                      >
                        <LogOut className="h-4 w-4" /> Sign out
                      </button>
                    </div>
                  )}
                </div>
              </>
            ) : (
              <div className="hidden md:flex items-center gap-2">
                <Link href="/login">
                  <Button variant="ghost" size="sm">Sign in</Button>
                </Link>
                <Link href="/signup">
                  <Button variant="gradient" size="sm" className="shadow-md shadow-brand-600/20">Start Free</Button>
                </Link>
              </div>
            )}

            <Button
              variant="ghost"
              size="icon"
              className="md:hidden rounded-lg"
              onClick={() => setMenuOpen((v) => !v)}
            >
              {menuOpen ? <X className="h-4 w-4" /> : <Menu className="h-4 w-4" />}
            </Button>
          </div>
        </div>
      </div>

      {menuOpen && (
        <div className="md:hidden border-t px-4 pb-4 pt-2 space-y-1 bg-background/95 backdrop-blur">
          {navLinks.map((l) => (
            <Link
              key={l.href}
              href={l.href}
              className="block px-3 py-2.5 text-sm hover:bg-muted rounded-lg"
              onClick={() => setMenuOpen(false)}
            >
              {l.label}
            </Link>
          ))}
          {!user && (
            <div className="flex gap-2 pt-3">
              <Link href="/login" className="flex-1" onClick={() => setMenuOpen(false)}>
                <Button variant="outline" className="w-full" size="sm">Sign in</Button>
              </Link>
              <Link href="/signup" className="flex-1" onClick={() => setMenuOpen(false)}>
                <Button variant="gradient" className="w-full" size="sm">Start Free</Button>
              </Link>
            </div>
          )}
        </div>
      )}
    </nav>
  );
}

"use client";

import { useState, type ElementType } from "react";
import Link from "next/link";
import Image from "next/image";
import { useRouter } from "next/navigation";
import { Eye, EyeOff, Mail, Lock, User, GraduationCap, BookOpen } from "lucide-react";
import { useAuth } from "@/contexts/AuthContext";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Card, CardContent } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import type { UserRole } from "@/lib/types";

const roles: { value: UserRole; label: string; desc: string; icon: ElementType }[] = [
  { value: "teacher", label: "Teacher",  desc: "Grade and manage exams",     icon: BookOpen     },
  { value: "student", label: "Student",  desc: "View results and feedback",  icon: GraduationCap },
];

export default function SignupPage() {
  const router = useRouter();
  const { signup, login } = useAuth();

  const [name,     setName]     = useState("");
  const [email,    setEmail]    = useState("");
  const [password, setPassword] = useState("");
  const [showPw,   setShowPw]   = useState(false);
  const [role,     setRole]     = useState<UserRole>("teacher");
  const [loading,  setLoading]  = useState(false);
  const [error,    setError]    = useState("");

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    if (password.length < 8) { setError("Password must be at least 8 characters."); return; }
    setLoading(true);
    try {
      await signup(name, email, password, role);
      await login(email, password);
      router.push(role === "teacher" ? "/dashboard" : "/student");
    } catch (err: unknown) {
      const msg = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
      setError(msg ?? "Registration failed. Please try again.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center bg-muted/30 px-4 py-12">
      <div className="w-full max-w-md">
        <div className="text-center mb-8">
          <Link href="/" className="inline-flex flex-col items-center gap-2">
            <Image src="/logo.png" alt="TopperGrade" width={56} height={56} className="rounded-2xl" />
            <span className="text-2xl font-extrabold gradient-text">TopperGrade</span>
          </Link>
          <p className="mt-2 text-muted-foreground text-sm">Create your free account</p>
        </div>

        <Card className="shadow-xl">
          <CardContent className="p-6 sm:p-8">
            {error && (
              <div className="mb-4 rounded-lg bg-destructive/10 border border-destructive/20 px-4 py-3 text-sm text-destructive">
                {error}
              </div>
            )}

            {/* Role selector */}
            <div className="mb-5">
              <p className="text-sm font-medium mb-2">I am a…</p>
              <div className="grid grid-cols-2 gap-3">
                {roles.map((r) => (
                  <button
                    key={r.value}
                    type="button"
                    onClick={() => setRole(r.value)}
                    className={cn(
                      "flex flex-col items-center gap-2 rounded-xl border p-4 transition-all text-sm",
                      role === r.value
                        ? "border-primary bg-primary/5 ring-2 ring-primary/20"
                        : "border-border hover:border-muted-foreground/30 hover:bg-muted"
                    )}
                  >
                    <r.icon className={cn("h-6 w-6", role === r.value ? "text-primary" : "text-muted-foreground")} />
                    <span className={cn("font-semibold", role === r.value ? "text-primary" : "")}>{r.label}</span>
                    <span className="text-xs text-muted-foreground text-center">{r.desc}</span>
                  </button>
                ))}
              </div>
            </div>

            <form onSubmit={handleSubmit} className="space-y-4">
              <div>
                <label className="block text-sm font-medium mb-1.5" htmlFor="name">Full Name</label>
                <div className="relative">
                  <User className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
                  <Input
                    id="name" type="text" required autoComplete="name"
                    value={name} onChange={(e) => setName(e.target.value)}
                    placeholder="Rahul Sharma"
                    className="pl-9"
                  />
                </div>
              </div>

              <div>
                <label className="block text-sm font-medium mb-1.5" htmlFor="email">Email</label>
                <div className="relative">
                  <Mail className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
                  <Input
                    id="email" type="email" required autoComplete="email"
                    value={email} onChange={(e) => setEmail(e.target.value)}
                    placeholder="you@school.edu"
                    className="pl-9"
                  />
                </div>
              </div>

              <div>
                <label className="block text-sm font-medium mb-1.5" htmlFor="password">Password</label>
                <div className="relative">
                  <Lock className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
                  <Input
                    id="password" type={showPw ? "text" : "password"} required minLength={8}
                    value={password} onChange={(e) => setPassword(e.target.value)}
                    placeholder="Min. 8 characters"
                    className="pl-9 pr-9"
                  />
                  <button
                    type="button"
                    className="absolute right-3 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
                    onClick={() => setShowPw((v) => !v)}
                  >
                    {showPw ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                  </button>
                </div>
              </div>

              <Button type="submit" variant="gradient" size="lg" className="w-full" loading={loading}>
                Create Account
              </Button>
            </form>

            <p className="mt-6 text-center text-sm">
              <span className="text-muted-foreground">Already have an account? </span>
              <Link href="/login" className="font-semibold text-brand-600 hover:underline">Sign in</Link>
            </p>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

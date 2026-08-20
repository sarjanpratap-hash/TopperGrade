"use client";

import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { User, Lock, Bell, Moon, Sun, Shield, Trash2, Save, Eye, EyeOff } from "lucide-react";
import { useTheme } from "next-themes";
import { api } from "@/lib/api";
import { useAuth } from "@/contexts/AuthContext";
import { DashboardLayout } from "@/components/layout/DashboardLayout";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";

function SectionHeader({ icon: Icon, title, desc }: { icon: React.ElementType; title: string; desc: string }) {
  return (
    <div className="flex items-start gap-3 mb-5">
      <div className="h-10 w-10 rounded-xl gradient-brand flex items-center justify-center flex-shrink-0">
        <Icon className="h-5 w-5 text-white" />
      </div>
      <div>
        <h3 className="font-semibold">{title}</h3>
        <p className="text-sm text-muted-foreground">{desc}</p>
      </div>
    </div>
  );
}

export default function SettingsPage() {
  const { user, refreshUser } = useAuth();
  const { theme, setTheme }   = useTheme();

  const [name,      setName]      = useState(user?.name ?? "");
  const [email,     setEmail]     = useState(user?.email ?? "");
  const [oldPw,     setOldPw]     = useState("");
  const [newPw,     setNewPw]     = useState("");
  const [confirmPw, setConfirmPw] = useState("");
  const [showPw,    setShowPw]    = useState(false);
  const [saved,     setSaved]     = useState(false);

  const [notif, setNotif] = useState({
    email_results: true,
    email_grades:  true,
    email_uploads: false,
    push_new:      true,
  });

  const profileMutation = useMutation({
    mutationFn: (data: Record<string, string>) => api.patch("/auth/me", data),
    onSuccess: async () => {
      await refreshUser();
      setSaved(true);
      setTimeout(() => setSaved(false), 3000);
    },
  });

  const passwordMutation = useMutation({
    mutationFn: (data: { old_password: string; new_password: string }) =>
      api.post("/auth/change-password", data),
    onSuccess: () => {
      setOldPw(""); setNewPw(""); setConfirmPw("");
    },
  });

  const handleSaveProfile = () => {
    if (!name.trim()) return;
    profileMutation.mutate({ name, email });
  };

  const handleChangePassword = () => {
    if (newPw.length < 8) { alert("Password must be at least 8 characters."); return; }
    if (newPw !== confirmPw) { alert("Passwords do not match."); return; }
    passwordMutation.mutate({ old_password: oldPw, new_password: newPw });
  };

  return (
    <DashboardLayout title="Settings">
      <div className="max-w-2xl mx-auto space-y-6">

        {/* Profile */}
        <Card>
          <CardContent className="p-6">
            <SectionHeader icon={User} title="Profile" desc="Update your name and email address." />
            <div className="space-y-4">
              <div>
                <label className="block text-sm font-medium mb-1.5">Full Name</label>
                <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="Your name" />
              </div>
              <div>
                <label className="block text-sm font-medium mb-1.5">Email</label>
                <Input value={email} onChange={(e) => setEmail(e.target.value)} type="email" placeholder="you@example.com" />
              </div>
              <div className="flex items-center gap-3">
                <Button
                  variant="gradient"
                  onClick={handleSaveProfile}
                  loading={profileMutation.isPending}
                  className="gap-1.5"
                >
                  <Save className="h-4 w-4" /> Save Changes
                </Button>
                {saved && <p className="text-sm text-emerald-600">Profile saved!</p>}
              </div>
              {profileMutation.isError && (
                <p className="text-sm text-destructive">Failed to save profile. Please try again.</p>
              )}
            </div>
          </CardContent>
        </Card>

        {/* Password */}
        <Card>
          <CardContent className="p-6">
            <SectionHeader icon={Lock} title="Password" desc="Change your account password." />
            <div className="space-y-4">
              <div>
                <label className="block text-sm font-medium mb-1.5">Current Password</label>
                <div className="relative">
                  <Input
                    type={showPw ? "text" : "password"}
                    value={oldPw} onChange={(e) => setOldPw(e.target.value)}
                    placeholder="••••••••"
                    className="pr-9"
                  />
                  <button type="button" className="absolute right-2.5 top-1/2 -translate-y-1/2 text-muted-foreground" onClick={() => setShowPw((v) => !v)}>
                    {showPw ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                  </button>
                </div>
              </div>
              <div>
                <label className="block text-sm font-medium mb-1.5">New Password</label>
                <Input type="password" value={newPw} onChange={(e) => setNewPw(e.target.value)} placeholder="Min. 8 characters" />
              </div>
              <div>
                <label className="block text-sm font-medium mb-1.5">Confirm New Password</label>
                <Input type="password" value={confirmPw} onChange={(e) => setConfirmPw(e.target.value)} placeholder="Repeat new password" />
              </div>
              <Button
                variant="outline"
                onClick={handleChangePassword}
                loading={passwordMutation.isPending}
                disabled={!oldPw || !newPw || !confirmPw}
              >
                Update Password
              </Button>
              {passwordMutation.isSuccess && <p className="text-sm text-emerald-600">Password updated successfully!</p>}
              {passwordMutation.isError && <p className="text-sm text-destructive">Failed to update password.</p>}
            </div>
          </CardContent>
        </Card>

        {/* Appearance */}
        <Card>
          <CardContent className="p-6">
            <SectionHeader icon={Moon} title="Appearance" desc="Choose your preferred colour scheme." />
            <div className="grid grid-cols-3 gap-3">
              {(["light", "dark", "system"] as const).map((t) => (
                <button
                  key={t}
                  onClick={() => setTheme(t)}
                  className={cn(
                    "flex flex-col items-center gap-2 rounded-xl border p-4 text-sm font-medium transition-all capitalize",
                    theme === t
                      ? "border-primary bg-primary/5 ring-2 ring-primary/20"
                      : "hover:bg-muted"
                  )}
                >
                  {t === "light"  && <Sun  className="h-5 w-5" />}
                  {t === "dark"   && <Moon className="h-5 w-5" />}
                  {t === "system" && <Shield className="h-5 w-5" />}
                  {t}
                </button>
              ))}
            </div>
          </CardContent>
        </Card>

        {/* Notifications */}
        <Card>
          <CardContent className="p-6">
            <SectionHeader icon={Bell} title="Notifications" desc="Control which emails and alerts you receive." />
            <div className="space-y-3">
              {[
                { key: "email_results" as const, label: "Email when results are ready",   desc: "Get notified when AI evaluation completes." },
                { key: "email_grades"  as const, label: "Email when grades are shared",   desc: "Receive a copy when results are emailed to students." },
                { key: "email_uploads" as const, label: "Email on new uploads",           desc: "Alert when someone uploads an answer sheet." },
                { key: "push_new"      as const, label: "In-app notifications",           desc: "Badges and toasts inside the dashboard." },
              ].map(({ key, label, desc }) => (
                <div key={key} className="flex items-center justify-between rounded-xl border p-3.5">
                  <div>
                    <p className="text-sm font-medium">{label}</p>
                    <p className="text-xs text-muted-foreground">{desc}</p>
                  </div>
                  <button
                    onClick={() => setNotif((v) => ({ ...v, [key]: !v[key] }))}
                    className={cn(
                      "relative inline-flex h-5 w-9 flex-shrink-0 rounded-full border-2 border-transparent transition-colors",
                      notif[key] ? "bg-primary" : "bg-muted"
                    )}
                  >
                    <span className={cn("inline-block h-4 w-4 rounded-full bg-white shadow transition-transform", notif[key] ? "translate-x-4" : "translate-x-0")} />
                  </button>
                </div>
              ))}
            </div>
          </CardContent>
        </Card>

        {/* Danger zone */}
        <Card className="border-destructive/30">
          <CardContent className="p-6">
            <SectionHeader icon={Trash2} title="Danger Zone" desc="Irreversible actions — proceed with caution." />
            <div className="rounded-xl border border-destructive/30 p-4 flex items-center justify-between gap-4">
              <div>
                <p className="text-sm font-semibold">Delete Account</p>
                <p className="text-xs text-muted-foreground">All your data will be permanently deleted. This cannot be undone.</p>
              </div>
              <Button variant="destructive" size="sm">Delete Account</Button>
            </div>
          </CardContent>
        </Card>
      </div>
    </DashboardLayout>
  );
}

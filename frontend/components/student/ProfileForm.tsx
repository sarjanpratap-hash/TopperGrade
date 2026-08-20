"use client";

/**
 * frontend/components/student/ProfileForm.tsx
 *
 * Student profile edit form with avatar upload.
 *
 * Exports
 * -------
 *   <ProfileForm />        — full profile update form
 *   <AvatarUpload />       — drag-to-replace avatar with preview
 *
 * Features
 * --------
 *   • Name, email, roll number, class fields
 *   • Password change section (current + new + confirm)
 *   • Avatar upload with instant local preview
 *   • Client-side validation (empty check, password rules, confirm match)
 *   • Saving state with success / error toast feedback
 *   • Full dark-mode support
 *   • Accessible: labelled inputs, error messages linked via aria-describedby
 */

import React, {
  ChangeEvent,
  FormEvent,
  useRef,
  useState,
} from "react";

// ─── Types ────────────────────────────────────────────────────────────────────

export interface ProfileData {
  name:                string;
  email:               string;
  roll_number:         string;
  class_name:          string;
  profile_picture_url: string | null;
}

interface ProfileFormProps {
  initialData: ProfileData;
  onSave:      (data: Partial<ProfileData> & { current_password?: string; new_password?: string }) => Promise<void>;
  onAvatarUpload?: (file: File) => Promise<string>;  // returns new URL
  className?:  string;
}

// ─── Helpers ─────────────────────────────────────────────────────────────────

const PASSWORD_RE = /^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)(?=.*[!@#$%^&*()_+\-=[\]{};':"\\|,.<>/?]).+$/;

function validatePassword(pw: string): string | null {
  if (pw.length < 8)  return "Password must be at least 8 characters.";
  if (pw.length > 128) return "Password must be at most 128 characters.";
  if (!PASSWORD_RE.test(pw))
    return "Must include uppercase, lowercase, digit, and special character.";
  return null;
}

// ─── AvatarUpload ─────────────────────────────────────────────────────────────

interface AvatarUploadProps {
  currentUrl:  string | null;
  name:        string;
  onFileReady: (file: File) => void;
  uploading?:  boolean;
}

export function AvatarUpload({
  currentUrl,
  name,
  onFileReady,
  uploading = false,
}: AvatarUploadProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [drag,    setDrag]    = useState(false);

  const handleFile = (file: File) => {
    if (!file.type.startsWith("image/")) return;
    const url = URL.createObjectURL(file);
    setPreview(url);
    onFileReady(file);
  };

  const initials = name
    .split(" ")
    .map((w) => w[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();

  const imgSrc = preview ?? currentUrl;

  return (
    <div className="flex flex-col items-center gap-3">
      {/* Avatar circle */}
      <button
        type="button"
        aria-label="Change profile picture"
        onClick={() => inputRef.current?.click()}
        onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
        onDragLeave={() => setDrag(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDrag(false);
          const file = e.dataTransfer.files[0];
          if (file) handleFile(file);
        }}
        className={[
          "relative h-24 w-24 overflow-hidden rounded-full border-4 cursor-pointer",
          "focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500",
          "transition-all duration-200",
          drag
            ? "border-indigo-400 scale-105"
            : "border-gray-200 dark:border-gray-700 hover:border-indigo-300",
        ].join(" ")}
      >
        {imgSrc ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={imgSrc}
            alt={`${name}'s profile picture`}
            className="h-full w-full object-cover"
          />
        ) : (
          <div className="flex h-full w-full items-center justify-center bg-indigo-100 dark:bg-indigo-900/50 text-indigo-700 dark:text-indigo-300 text-2xl font-bold">
            {initials}
          </div>
        )}

        {/* Overlay */}
        <div className="absolute inset-0 flex items-center justify-center bg-black/0 hover:bg-black/30 transition-colors duration-200">
          <svg
            className="h-6 w-6 text-white opacity-0 group-hover:opacity-100 transition-opacity"
            viewBox="0 0 20 20"
            fill="currentColor"
            aria-hidden="true"
          >
            <path d="M13.586 3.586a2 2 0 1 1 2.828 2.828l-.793.793-2.828-2.828.793-.793ZM11.379 5.793 3 14.172V17h2.828l8.38-8.379-2.83-2.828Z" />
          </svg>
        </div>

        {/* Uploading spinner */}
        {uploading && (
          <div className="absolute inset-0 flex items-center justify-center bg-black/50">
            <svg className="h-6 w-6 animate-spin text-white" fill="none" viewBox="0 0 24 24" aria-hidden="true">
              <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
              <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 0 1 8-8V0C5.373 0 0 5.373 0 12h4Z" />
            </svg>
          </div>
        )}
      </button>

      <p className="text-xs text-gray-400 dark:text-gray-500">
        Click or drag to replace · PNG / JPEG / WebP · Max 5 MB
      </p>

      <input
        ref={inputRef}
        type="file"
        accept="image/png,image/jpeg,image/webp"
        className="sr-only"
        aria-hidden="true"
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (file) handleFile(file);
          e.target.value = "";
        }}
      />
    </div>
  );
}

// ─── FormField ────────────────────────────────────────────────────────────────

interface FieldProps {
  id:          string;
  label:       string;
  type?:       string;
  value:       string;
  onChange:    (v: string) => void;
  error?:      string | null;
  placeholder?: string;
  autoComplete?: string;
  required?:   boolean;
  hint?:       string;
}

function FormField({
  id, label, type = "text", value, onChange,
  error, placeholder, autoComplete, required, hint,
}: FieldProps) {
  const errId = `${id}-error`;
  return (
    <div>
      <label
        htmlFor={id}
        className="mb-1 block text-sm font-medium text-gray-700 dark:text-gray-300"
      >
        {label}
        {required && <span className="ml-1 text-red-500" aria-hidden="true">*</span>}
      </label>
      <input
        id={id}
        type={type}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        autoComplete={autoComplete}
        aria-describedby={error ? errId : hint ? `${id}-hint` : undefined}
        aria-invalid={!!error}
        className={[
          "w-full rounded-xl border px-3.5 py-2.5 text-sm",
          "bg-white dark:bg-gray-900 text-gray-900 dark:text-gray-100",
          "placeholder-gray-400 dark:placeholder-gray-600",
          "focus:outline-none focus:ring-2 transition-colors",
          error
            ? "border-red-400 focus:ring-red-300 dark:border-red-600"
            : "border-gray-300 dark:border-gray-600 focus:border-indigo-400 focus:ring-indigo-200 dark:focus:ring-indigo-800",
        ].join(" ")}
      />
      {hint && !error && (
        <p id={`${id}-hint`} className="mt-1 text-xs text-gray-400 dark:text-gray-500">{hint}</p>
      )}
      {error && (
        <p id={errId} role="alert" className="mt-1 text-xs font-medium text-red-600 dark:text-red-400">{error}</p>
      )}
    </div>
  );
}

// ─── Toast ────────────────────────────────────────────────────────────────────

function Toast({ type, message }: { type: "success" | "error"; message: string }) {
  return (
    <div
      role="status"
      aria-live="polite"
      className={[
        "flex items-center gap-2 rounded-xl px-4 py-3 text-sm font-medium shadow-lg",
        "animate-in slide-in-from-top-2 duration-300",
        type === "success"
          ? "bg-green-50 text-green-800 border border-green-200 dark:bg-green-900/40 dark:text-green-300 dark:border-green-700"
          : "bg-red-50 text-red-800 border border-red-200 dark:bg-red-900/40 dark:text-red-300 dark:border-red-700",
      ].join(" ")}
    >
      {type === "success" ? (
        <svg className="h-4 w-4 shrink-0" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true">
          <path fillRule="evenodd" d="M10 18a8 8 0 1 0 0-16 8 8 0 0 0 0 16Zm3.857-9.809a.75.75 0 0 0-1.214-.882l-3.483 4.79-1.88-1.88a.75.75 0 1 0-1.06 1.061l2.5 2.5a.75.75 0 0 0 1.137-.089l4-5.5Z" clipRule="evenodd" />
        </svg>
      ) : (
        <svg className="h-4 w-4 shrink-0" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true">
          <path fillRule="evenodd" d="M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0Zm-8-5a.75.75 0 0 1 .75.75v4.5a.75.75 0 0 1-1.5 0v-4.5A.75.75 0 0 1 10 5Zm0 10a1 1 0 1 0 0-2 1 1 0 0 0 0 2Z" clipRule="evenodd" />
        </svg>
      )}
      {message}
    </div>
  );
}

// ─── ProfileForm ─────────────────────────────────────────────────────────────

export function ProfileForm({
  initialData,
  onSave,
  onAvatarUpload,
  className = "",
}: ProfileFormProps) {
  // Profile fields
  const [name,       setName]       = useState(initialData.name);
  const [email,      setEmail]      = useState(initialData.email);
  const [rollNo,     setRollNo]     = useState(initialData.roll_number);
  const [className2, setClassName2] = useState(initialData.class_name);
  const [avatarUrl,  setAvatarUrl]  = useState(initialData.profile_picture_url);

  // Password change
  const [showPw,       setShowPw]       = useState(false);
  const [currentPw,    setCurrentPw]    = useState("");
  const [newPw,        setNewPw]        = useState("");
  const [confirmPw,    setConfirmPw]    = useState("");

  // UI state
  const [saving,         setSaving]         = useState(false);
  const [avatarUploading, setAvatarUploading] = useState(false);
  const [toast,           setToast]          = useState<{ type: "success" | "error"; msg: string } | null>(null);

  // Errors
  const [errors, setErrors] = useState<Record<string, string>>({});

  const showToast = (type: "success" | "error", msg: string) => {
    setToast({ type, msg });
    setTimeout(() => setToast(null), 4_000);
  };

  const validate = (): boolean => {
    const errs: Record<string, string> = {};
    if (!name.trim())  errs.name  = "Name is required.";
    if (!email.trim()) errs.email = "Email is required.";
    if (showPw) {
      if (!currentPw) errs.currentPw = "Enter your current password.";
      const pwErr = validatePassword(newPw);
      if (pwErr) errs.newPw = pwErr;
      if (newPw && newPw !== confirmPw) errs.confirmPw = "Passwords do not match.";
    }
    setErrors(errs);
    return Object.keys(errs).length === 0;
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!validate()) return;
    setSaving(true);
    try {
      await onSave({
        name:             name.trim(),
        email:            email.trim(),
        roll_number:      rollNo.trim(),
        class_name:       className2.trim(),
        ...(showPw && newPw
          ? { current_password: currentPw, new_password: newPw }
          : {}),
      });
      showToast("success", "Profile updated successfully.");
      if (showPw) { setCurrentPw(""); setNewPw(""); setConfirmPw(""); setShowPw(false); }
    } catch {
      showToast("error", "Failed to update profile. Please try again.");
    } finally {
      setSaving(false);
    }
  };

  const handleAvatarReady = async (file: File) => {
    if (!onAvatarUpload) return;
    setAvatarUploading(true);
    try {
      const url = await onAvatarUpload(file);
      setAvatarUrl(url);
      showToast("success", "Profile picture updated.");
    } catch {
      showToast("error", "Failed to upload picture.");
    } finally {
      setAvatarUploading(false);
    }
  };

  return (
    <div className={`relative ${className}`}>
      {/* Toast */}
      {toast && (
        <div className="absolute -top-14 left-0 right-0 z-10">
          <Toast type={toast.type} message={toast.msg} />
        </div>
      )}

      <form onSubmit={handleSubmit} noValidate className="space-y-6">

        {/* Avatar */}
        <div className="flex justify-center">
          <AvatarUpload
            currentUrl={avatarUrl}
            name={name || "Student"}
            onFileReady={handleAvatarReady}
            uploading={avatarUploading}
          />
        </div>

        {/* Personal info */}
        <section>
          <h3 className="mb-4 text-sm font-semibold uppercase tracking-wider text-gray-400 dark:text-gray-500">
            Personal Information
          </h3>
          <div className="grid gap-4 sm:grid-cols-2">
            <FormField
              id="name" label="Full Name" value={name}
              onChange={setName} error={errors.name}
              placeholder="Arjun Sharma" autoComplete="name" required
            />
            <FormField
              id="email" label="Email Address" type="email" value={email}
              onChange={setEmail} error={errors.email}
              placeholder="arjun@school.edu" autoComplete="email" required
              hint="Changing email will require re-verification."
            />
            <FormField
              id="roll_number" label="Roll Number" value={rollNo}
              onChange={setRollNo}
              placeholder="10A01"
            />
            <FormField
              id="class_name" label="Class / Section" value={className2}
              onChange={setClassName2}
              placeholder="Class 10 A"
            />
          </div>
        </section>

        {/* Password change */}
        <section>
          <button
            type="button"
            onClick={() => setShowPw((v) => !v)}
            className="flex w-full items-center justify-between rounded-xl border border-gray-200 px-4 py-3 text-sm font-medium text-gray-700 dark:border-gray-700 dark:text-gray-300 hover:bg-gray-50 dark:hover:bg-gray-800 transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500"
            aria-expanded={showPw}
          >
            <span className="flex items-center gap-2">
              <svg className="h-4 w-4 text-gray-400" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true">
                <path fillRule="evenodd" d="M8 7a5 5 0 0 1 9.192-2.69.75.75 0 1 1-1.384.58A3.5 3.5 0 0 0 8 7v.819A5.984 5.984 0 0 1 10 7a6 6 0 0 1 5.4 3.36.75.75 0 0 1-1.35.651A4.5 4.5 0 0 0 10 8.5a4.5 4.5 0 0 0-4.5 4.5v.25H7a.75.75 0 0 1 0 1.5H4.75A.75.75 0 0 1 4 14v-1a6 6 0 0 1 4-5.659V7Z" clipRule="evenodd" />
              </svg>
              Change Password
            </span>
            <svg
              className={`h-4 w-4 text-gray-400 transition-transform ${showPw ? "rotate-180" : ""}`}
              viewBox="0 0 20 20" fill="currentColor" aria-hidden="true"
            >
              <path fillRule="evenodd" d="M5.22 8.22a.75.75 0 0 1 1.06 0L10 11.94l3.72-3.72a.75.75 0 1 1 1.06 1.06l-4.25 4.25a.75.75 0 0 1-1.06 0L5.22 9.28a.75.75 0 0 1 0-1.06Z" clipRule="evenodd" />
            </svg>
          </button>

          {showPw && (
            <div className="mt-4 grid gap-4 rounded-xl border border-gray-200 p-4 dark:border-gray-700 sm:grid-cols-1">
              <FormField
                id="current_pw" label="Current Password" type="password"
                value={currentPw} onChange={setCurrentPw}
                error={errors.currentPw} autoComplete="current-password"
                placeholder="Enter current password"
              />
              <FormField
                id="new_pw" label="New Password" type="password"
                value={newPw} onChange={setNewPw}
                error={errors.newPw} autoComplete="new-password"
                placeholder="Min 8 chars, uppercase, digit, symbol"
              />
              <FormField
                id="confirm_pw" label="Confirm New Password" type="password"
                value={confirmPw} onChange={setConfirmPw}
                error={errors.confirmPw} autoComplete="new-password"
                placeholder="Repeat new password"
              />
            </div>
          )}
        </section>

        {/* Submit */}
        <div className="flex justify-end">
          <button
            type="submit"
            disabled={saving}
            className={[
              "inline-flex items-center gap-2 rounded-xl px-6 py-2.5 text-sm font-semibold text-white",
              "bg-indigo-600 hover:bg-indigo-700 disabled:opacity-60 disabled:cursor-not-allowed",
              "focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 focus-visible:ring-offset-2",
              "transition-colors duration-150",
            ].join(" ")}
          >
            {saving && (
              <svg className="h-4 w-4 animate-spin" fill="none" viewBox="0 0 24 24" aria-hidden="true">
                <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 0 1 8-8V0C5.373 0 0 5.373 0 12h4Z" />
              </svg>
            )}
            {saving ? "Saving…" : "Save Changes"}
          </button>
        </div>
      </form>
    </div>
  );
}

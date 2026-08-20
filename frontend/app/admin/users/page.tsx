"use client";

/**
 * frontend/app/admin/users/page.tsx
 *
 * Admin User Management page.
 *
 * Features:
 *   • Paginated, searchable, filterable user table
 *   • Role filter (all | teacher | student | admin)
 *   • Status filter (all | active | suspended)
 *   • Actions: Suspend / Activate / Delete (with confirmation dialog)
 *   • Status badges, role badges
 *
 * API:
 *   GET   /api/v1/admin/users
 *   PATCH /api/v1/admin/users/{id}/status?action=suspend|activate|delete
 *
 * NOTE: Replace MOCK_USERS with real API calls.
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";

// ─── Types ────────────────────────────────────────────────────────────────────

type Role   = "teacher" | "student" | "admin";
type Status = "active" | "suspended";

interface AdminUser {
  id:         string;
  name:       string;
  email:      string;
  role:       Role;
  is_active:  boolean;
  is_verified:boolean;
  created_at: string;
}

// ─── Mock data ────────────────────────────────────────────────────────────────

const MOCK_USERS: AdminUser[] = Array.from({ length: 48 }, (_, i) => ({
  id:          `user-${i + 1}`,
  name:        ["Aarav Sharma", "Priya Patel", "Rohit Verma", "Sneha Gupta", "Amit Kumar"][i % 5] + ` #${i + 1}`,
  email:       `user${i + 1}@school.edu`,
  role:        (["teacher", "student", "admin"] as Role[])[i % 3],
  is_active:   i % 7 !== 0,
  is_verified: i % 5 !== 0,
  created_at:  new Date(Date.now() - i * 864e5).toISOString(),
}));

const PAGE_SIZE = 12;

// ─── Helpers ──────────────────────────────────────────────────────────────────

const ROLE_BADGE: Record<Role, string> = {
  teacher: "bg-indigo-100 text-indigo-700 dark:bg-indigo-900/40 dark:text-indigo-300",
  student: "bg-sky-100    text-sky-700    dark:bg-sky-900/40    dark:text-sky-300",
  admin:   "bg-purple-100 text-purple-700 dark:bg-purple-900/40 dark:text-purple-300",
};

// ─── Confirmation dialog ──────────────────────────────────────────────────────

function ConfirmDialog({
  open, title, body, confirmLabel, danger,
  onConfirm, onCancel,
}: {
  open: boolean; title: string; body: string; confirmLabel: string; danger?: boolean;
  onConfirm: () => void; onCancel: () => void;
}) {
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm" role="dialog" aria-modal="true">
      <div className="mx-4 w-full max-w-sm rounded-2xl bg-white p-6 shadow-xl dark:bg-gray-900">
        <h3 className="text-base font-bold text-gray-900 dark:text-gray-100">{title}</h3>
        <p className="mt-2 text-sm text-gray-600 dark:text-gray-400">{body}</p>
        <div className="mt-5 flex justify-end gap-3">
          <button onClick={onCancel} className="rounded-xl border border-gray-200 px-4 py-2 text-sm font-medium text-gray-600 hover:bg-gray-50 dark:border-gray-700 dark:text-gray-400 dark:hover:bg-gray-800 transition-colors">Cancel</button>
          <button onClick={onConfirm}
            className={`rounded-xl px-4 py-2 text-sm font-semibold text-white transition-colors ${danger ? "bg-red-600 hover:bg-red-700" : "bg-indigo-600 hover:bg-indigo-700"}`}>
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}

// ═══════════════════════════════════════════════════════════════════════════════
// PAGE
// ═══════════════════════════════════════════════════════════════════════════════

export default function AdminUsersPage() {
  const [users,     setUsers]     = useState<AdminUser[]>(MOCK_USERS);
  const [search,    setSearch]    = useState("");
  const [roleFilter,setRole]      = useState<"all" | Role>("all");
  const [statusFlt, setStatusFlt] = useState<"all" | "active" | "suspended">("all");
  const [page,      setPage]      = useState(1);
  const [dialog,    setDialog]    = useState<{ user: AdminUser; action: "suspend"|"activate"|"delete" } | null>(null);

  // ── Filtered list ──────────────────────────────────────────────────────────
  const filtered = useMemo(() => {
    return users.filter((u) => {
      const matchesSearch = search === "" || u.name.toLowerCase().includes(search.toLowerCase()) || u.email.toLowerCase().includes(search.toLowerCase());
      const matchesRole   = roleFilter === "all" || u.role === roleFilter;
      const matchesStatus = statusFlt === "all" || (statusFlt === "active" ? u.is_active : !u.is_active);
      return matchesSearch && matchesRole && matchesStatus;
    });
  }, [users, search, roleFilter, statusFlt]);

  const pages     = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
  const pageUsers = filtered.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);

  useEffect(() => { setPage(1); }, [search, roleFilter, statusFlt]);

  // ── Action handlers ────────────────────────────────────────────────────────
  const handleAction = useCallback(() => {
    if (!dialog) return;
    const { user, action } = dialog;
    // ── TODO: PATCH /api/v1/admin/users/{user.id}/status?action=... ──
    if (action === "delete") {
      setUsers((prev) => prev.filter((u) => u.id !== user.id));
    } else {
      setUsers((prev) => prev.map((u) => u.id === user.id ? { ...u, is_active: action === "activate" } : u));
    }
    setDialog(null);
  }, [dialog]);

  return (
    <div className="min-h-screen bg-gray-50 dark:bg-gray-950">
      {/* Header */}
      <header className="border-b border-gray-200 bg-white px-6 py-4 dark:border-gray-800 dark:bg-gray-900">
        <div className="mx-auto flex max-w-7xl items-center gap-4">
          <Link href="/admin" className="text-sm text-gray-500 hover:text-indigo-600 dark:text-gray-400 dark:hover:text-indigo-300">← Dashboard</Link>
          <h1 className="text-lg font-bold text-gray-900 dark:text-gray-100">User Management</h1>
          <span className="ml-auto rounded-full bg-indigo-100 px-2.5 py-0.5 text-xs font-semibold text-indigo-700 dark:bg-indigo-900/40 dark:text-indigo-300">
            {filtered.length} users
          </span>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-6 py-8 space-y-6">
        {/* Toolbar */}
        <div className="flex flex-wrap gap-3">
          <div className="relative flex-1 min-w-[200px]">
            <svg className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" viewBox="0 0 20 20" fill="currentColor"><path fillRule="evenodd" d="M9 3.5a5.5 5.5 0 1 0 0 11 5.5 5.5 0 0 0 0-11ZM2 9a7 7 0 1 1 12.452 4.391l3.328 3.329a.75.75 0 1 1-1.06 1.06l-3.329-3.328A7 7 0 0 1 2 9Z" clipRule="evenodd" /></svg>
            <input type="search" placeholder="Search name or email…" value={search} onChange={(e) => setSearch(e.target.value)}
              className="w-full rounded-xl border border-gray-200 bg-white pl-9 pr-3 py-2 text-sm dark:border-gray-700 dark:bg-gray-800 dark:text-gray-100 focus:outline-none focus:ring-2 focus:ring-indigo-300" />
          </div>
          <select value={roleFilter} onChange={(e) => setRole(e.target.value as any)}
            className="rounded-xl border border-gray-200 bg-white px-3 py-2 text-sm dark:border-gray-700 dark:bg-gray-800 dark:text-gray-100 focus:outline-none">
            <option value="all">All Roles</option>
            <option value="teacher">Teachers</option>
            <option value="student">Students</option>
            <option value="admin">Admins</option>
          </select>
          <select value={statusFlt} onChange={(e) => setStatusFlt(e.target.value as any)}
            className="rounded-xl border border-gray-200 bg-white px-3 py-2 text-sm dark:border-gray-700 dark:bg-gray-800 dark:text-gray-100 focus:outline-none">
            <option value="all">All Statuses</option>
            <option value="active">Active</option>
            <option value="suspended">Suspended</option>
          </select>
        </div>

        {/* Table */}
        <div className="overflow-hidden rounded-2xl border border-gray-200 bg-white shadow-sm dark:border-gray-700 dark:bg-gray-800">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-700/50">
                  {["Name", "Email", "Role", "Status", "Verified", "Joined", "Actions"].map((h) => (
                    <th key={h} className="px-4 py-3 text-left text-xs font-semibold uppercase tracking-wider text-gray-500 dark:text-gray-400">{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100 dark:divide-gray-700">
                {pageUsers.length === 0 ? (
                  <tr><td colSpan={7} className="px-4 py-12 text-center text-gray-400 dark:text-gray-500">No users match your filters.</td></tr>
                ) : pageUsers.map((u) => (
                  <tr key={u.id} className="hover:bg-gray-50 dark:hover:bg-gray-700/30 transition-colors">
                    <td className="px-4 py-3 font-medium text-gray-900 dark:text-gray-100">{u.name}</td>
                    <td className="px-4 py-3 text-gray-500 dark:text-gray-400">{u.email}</td>
                    <td className="px-4 py-3">
                      <span className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${ROLE_BADGE[u.role]}`}>{u.role}</span>
                    </td>
                    <td className="px-4 py-3">
                      <span className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${u.is_active ? "bg-green-100 text-green-700 dark:bg-green-900/40 dark:text-green-300" : "bg-red-100 text-red-700 dark:bg-red-900/40 dark:text-red-300"}`}>
                        {u.is_active ? "Active" : "Suspended"}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-center">
                      {u.is_verified
                        ? <svg className="h-4 w-4 text-green-500 mx-auto" viewBox="0 0 20 20" fill="currentColor"><path fillRule="evenodd" d="M10 18a8 8 0 1 0 0-16 8 8 0 0 0 0 16Zm3.857-9.809a.75.75 0 0 0-1.214-.882l-3.483 4.79-1.88-1.88a.75.75 0 1 0-1.06 1.061l2.5 2.5a.75.75 0 0 0 1.137-.089l4-5.5Z" clipRule="evenodd" /></svg>
                        : <svg className="h-4 w-4 text-gray-300 mx-auto" viewBox="0 0 20 20" fill="currentColor"><path fillRule="evenodd" d="M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0ZM8.28 7.22a.75.75 0 0 0-1.06 1.06L8.94 10l-1.72 1.72a.75.75 0 1 0 1.06 1.06L10 11.06l1.72 1.72a.75.75 0 1 0 1.06-1.06L11.06 10l1.72-1.72a.75.75 0 0 0-1.06-1.06L10 8.94 8.28 7.22Z" clipRule="evenodd" /></svg>
                      }
                    </td>
                    <td className="px-4 py-3 text-gray-400 dark:text-gray-500 text-xs">
                      {new Date(u.created_at).toLocaleDateString("en-IN", { day:"2-digit", month:"short", year:"numeric" })}
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-1">
                        {u.is_active
                          ? <button onClick={() => setDialog({ user: u, action: "suspend" })}
                              className="rounded-lg border border-amber-200 px-2 py-1 text-xs font-medium text-amber-700 hover:bg-amber-50 dark:border-amber-700 dark:text-amber-300 dark:hover:bg-amber-900/30 transition-colors">Suspend</button>
                          : <button onClick={() => setDialog({ user: u, action: "activate" })}
                              className="rounded-lg border border-green-200 px-2 py-1 text-xs font-medium text-green-700 hover:bg-green-50 dark:border-green-700 dark:text-green-300 dark:hover:bg-green-900/30 transition-colors">Activate</button>
                        }
                        <button onClick={() => setDialog({ user: u, action: "delete" })}
                          className="rounded-lg border border-red-200 px-2 py-1 text-xs font-medium text-red-600 hover:bg-red-50 dark:border-red-700 dark:text-red-400 dark:hover:bg-red-900/30 transition-colors">Delete</button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        {/* Pagination */}
        {pages > 1 && (
          <div className="flex items-center justify-between">
            <p className="text-sm text-gray-500 dark:text-gray-400">
              Showing {(page - 1) * PAGE_SIZE + 1}–{Math.min(page * PAGE_SIZE, filtered.length)} of {filtered.length}
            </p>
            <div className="flex gap-1">
              <button disabled={page === 1} onClick={() => setPage((p) => p - 1)}
                className="rounded-xl border border-gray-200 px-3 py-1.5 text-xs font-medium disabled:opacity-40 hover:bg-gray-100 dark:border-gray-700 dark:hover:bg-gray-800 transition-colors">← Prev</button>
              {Array.from({ length: Math.min(pages, 7) }, (_, i) => i + 1).map((p) => (
                <button key={p} onClick={() => setPage(p)}
                  className={`rounded-xl border px-3 py-1.5 text-xs font-medium transition-colors ${page === p ? "border-indigo-500 bg-indigo-600 text-white" : "border-gray-200 hover:bg-gray-100 dark:border-gray-700 dark:hover:bg-gray-800"}`}>{p}</button>
              ))}
              <button disabled={page === pages} onClick={() => setPage((p) => p + 1)}
                className="rounded-xl border border-gray-200 px-3 py-1.5 text-xs font-medium disabled:opacity-40 hover:bg-gray-100 dark:border-gray-700 dark:hover:bg-gray-800 transition-colors">Next →</button>
            </div>
          </div>
        )}
      </main>

      {/* Confirm dialog */}
      <ConfirmDialog
        open={!!dialog}
        title={dialog?.action === "delete" ? "Delete User" : dialog?.action === "suspend" ? "Suspend User" : "Activate User"}
        body={
          dialog?.action === "delete"
            ? `Permanently delete "${dialog?.user.name}"? This action cannot be undone.`
            : dialog?.action === "suspend"
            ? `Suspend "${dialog?.user.name}"? They will lose access immediately.`
            : `Re-activate "${dialog?.user.name}"? They will be able to log in again.`
        }
        confirmLabel={dialog?.action === "delete" ? "Delete" : dialog?.action === "suspend" ? "Suspend" : "Activate"}
        danger={dialog?.action === "delete" || dialog?.action === "suspend"}
        onConfirm={handleAction}
        onCancel={() => setDialog(null)}
      />
    </div>
  );
}

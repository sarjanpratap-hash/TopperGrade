"use client";

import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import { authApi, persistLoginResponse } from "@/lib/api";
import { clearSession, getAccessToken, getStoredUser } from "@/lib/auth-storage";
import type { User, UserRole } from "@/lib/types";

interface AuthContextValue {
  user:        User | null;
  loading:     boolean;
  login:       (email: string, password: string) => Promise<User>;
  signup:      (name: string, email: string, password: string, role: UserRole) => Promise<void>;
  logout:      () => void;
  refreshUser: () => Promise<void>;
  isTeacher:   boolean;
  isStudent:   boolean;
  isAdmin:     boolean;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user,    setUser]    = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  const refreshUser = useCallback(async () => {
    const profile = await authApi.me();
    setUser(profile);
  }, []);

  useEffect(() => {
    const token = getAccessToken();
    if (!token) {
      setLoading(false);
      return;
    }

    const cached = getStoredUser();
    if (cached) setUser(cached);

    refreshUser()
      .catch(() => {
        if (!cached) {
          clearSession();
          setUser(null);
        }
      })
      .finally(() => setLoading(false));
  }, [refreshUser]);

  const login = async (email: string, password: string): Promise<User> => {
    const data = await authApi.login(email, password);
    const sessionUser = persistLoginResponse(data);
    setUser(sessionUser);
    void authApi.me().then(setUser).catch(() => undefined);
    return sessionUser;
  };

  const signup = async (name: string, email: string, password: string, role: UserRole) => {
    await authApi.signup(name, email, password, role);
  };

  const logout = () => {
    clearSession();
    setUser(null);
    window.location.href = "/login";
  };

  const value: AuthContextValue = {
    user,
    loading,
    login,
    signup,
    logout,
    refreshUser,
    isTeacher: user?.role === "teacher",
    isStudent: user?.role === "student",
    isAdmin:   user?.role === "admin",
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}

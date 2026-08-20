import Cookies from "js-cookie";
import type { LoginResponse, LoginUser, User } from "@/lib/types";

const ACCESS_KEY = "access_token";
const REFRESH_KEY = "refresh_token";
const USER_KEY = "user";

export function getAccessToken(): string | null {
  if (typeof window === "undefined") return null;
  return Cookies.get(ACCESS_KEY) ?? localStorage.getItem(ACCESS_KEY);
}

export function getRefreshToken(): string | null {
  if (typeof window === "undefined") return null;
  return Cookies.get(REFRESH_KEY) ?? localStorage.getItem(REFRESH_KEY);
}

export function loginUserToUser(loginUser: LoginUser): User {
  const now = new Date().toISOString();
  return {
    id: "",
    name: loginUser.email.split("@")[0] ?? loginUser.email,
    email: loginUser.email,
    role: loginUser.role,
    is_active: true,
    is_verified: false,
    created_at: now,
    updated_at: now,
  };
}

export function saveAccessToken(access: string): void {
  Cookies.set(ACCESS_KEY, access, { expires: 1 / 96, sameSite: "strict" });
  localStorage.setItem(ACCESS_KEY, access);
}

export function saveRefreshToken(refresh: string): void {
  Cookies.set(REFRESH_KEY, refresh, { expires: 7, sameSite: "strict" });
  localStorage.setItem(REFRESH_KEY, refresh);
}

export function saveSession(data: LoginResponse): User {
  saveAccessToken(data.access_token);
  saveRefreshToken(data.refresh_token);

  const user = loginUserToUser(data.user);
  localStorage.setItem(USER_KEY, JSON.stringify(user));
  return user;
}

export function saveUser(user: User): void {
  localStorage.setItem(USER_KEY, JSON.stringify(user));
}

export function getStoredUser(): User | null {
  if (typeof window === "undefined") return null;
  const raw = localStorage.getItem(USER_KEY);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as User;
  } catch {
    return null;
  }
}

export function clearSession(): void {
  Cookies.remove(ACCESS_KEY);
  Cookies.remove(REFRESH_KEY);
  localStorage.removeItem(ACCESS_KEY);
  localStorage.removeItem(REFRESH_KEY);
  localStorage.removeItem(USER_KEY);
}

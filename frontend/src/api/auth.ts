import { apiGet, apiSend } from "./client";

export interface Me {
  name: string;
  email: string;
  role: "USER" | "ADMIN";
  organisation: string;
  /** false on a local single-user install: no sign-in, no sign-out button. */
  auth_enabled: boolean;
}

export const getMe = (signal?: AbortSignal) => apiGet<Me>("/auth/me", { signal });

export const signIn = (email: string, password: string) => apiSend<Me>("POST", "/auth/login", { email, password });

export const signOut = () => apiSend<null>("POST", "/auth/logout", {});

"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";
import * as api from "@/lib/api";

interface AuthState {
  user: api.MeResponse | null;
  loading: boolean;
  error: string | null;
}

interface AuthContextValue extends AuthState {
  login: (email: string, password: string) => Promise<void>;
  register: (
    email: string,
    password: string,
    name: string,
    organizationName: string,
    accessCode?: string
  ) => Promise<void>;
  logout: () => Promise<void>;
  refresh: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AuthState>({
    user: null,
    loading: true,
    error: null,
  });

  const refresh = useCallback(async () => {
    try {
      const user = await api.me();
      setState({ user, loading: false, error: null });
    } catch {
      setState({ user: null, loading: false, error: null });
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const loginFn = useCallback(
    async (email: string, password: string) => {
      setState((s) => ({ ...s, error: null }));
      try {
        await api.login({ email, password });
        await refresh();
      } catch (err: unknown) {
        const message =
          err instanceof Error ? err.message : "Login failed";
        setState((s) => ({ ...s, error: message }));
        throw err;
      }
    },
    [refresh]
  );

  const registerFn = useCallback(
    async (
      email: string,
      password: string,
      name: string,
      organizationName: string,
      accessCode?: string
    ) => {
      setState((s) => ({ ...s, error: null }));
      try {
        await api.register({
          email,
          password,
          name: name || undefined,
          organization_name: organizationName,
          access_code: accessCode || undefined,
        });
        await refresh();
      } catch (err: unknown) {
        const message =
          err instanceof Error ? err.message : "Registration failed";
        setState((s) => ({ ...s, error: message }));
        throw err;
      }
    },
    [refresh]
  );

  const logoutFn = useCallback(async () => {
    try {
      await api.logout();
    } catch (e) {
      console.error("Logout error", e);
    }
    setState({ user: null, loading: false, error: null });
  }, []);

  return (
    <AuthContext.Provider
      value={{
        ...state,
        login: loginFn,
        register: registerFn,
        logout: logoutFn,
        refresh,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}

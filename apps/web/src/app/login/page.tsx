"use client";

import { useAuth } from "@/lib/auth-context";
import Link from "next/link";
import { AuthFrame } from "@/components/auth-frame";
import { useRouter } from "next/navigation";
import { safeNext } from "@/lib/plain-errors";
import { getUiPreferences } from "@/lib/api";
import { FormEvent, useEffect, useRef, useState } from "react";

const START_PAGES = new Set(["/", "/hiring", "/candidates"]);

/** The recruiter's chosen start page (Settings → Preferences); Home if unset or unreachable. */
async function startPage(): Promise<string> {
  // Signed out mid-work: go back to the page they were on.
  const next = safeNext(new URLSearchParams(window.location.search).get("next"));
  if (next) return next;
  try {
    const prefs = await getUiPreferences();
    return START_PAGES.has(prefs.default_landing_page) ? prefs.default_landing_page : "/";
  } catch {
    return "/";
  }
}

export default function LoginPage() {
  const { user, loading, login, error } = useAuth();
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);
  const signingIn = useRef(false);
  const [returning, setReturning] = useState(false);
  useEffect(() => {
    setReturning(!!safeNext(new URLSearchParams(window.location.search).get("next")));
  }, []);

  useEffect(() => {
    // Already signed in (not mid-submit): go home. A fresh sign-in routes to the start page below.
    if (!loading && user && !signingIn.current) {
      router.replace(safeNext(new URLSearchParams(window.location.search).get("next")) ?? "/");
    }
  }, [loading, user, router]);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setLocalError(null);
    setSubmitting(true);
    signingIn.current = true;
    try {
      await login(email, password);
      router.replace(await startPage());
    } catch (err: unknown) {
      signingIn.current = false;
      setLocalError(
        err instanceof Error ? err.message : "Login failed"
      );
    } finally {
      setSubmitting(false);
    }
  };

  if (loading) {
    return (
      <div className="auth-page" role="main">
        <div className="spinner" />
      </div>
    );
  }

  return (
    <AuthFrame>
      <div className="auth-card">
        <h1>Welcome back</h1>
        <p className="subtitle">
          {returning
            ? "You were signed out. Sign in and you'll go straight back to the page you were on."
            : "Sign in to your Recruiter AI workspace."}
        </p>

        {localError && (
          <div className="alert alert-error" role="alert">{localError}</div>
        )}

        <form onSubmit={handleSubmit}>
          <div className="form-group">
            <label htmlFor="login-email">Email</label>
            <input
              id="login-email"
              type="email"
              autoComplete="email"
              className="form-input"
              placeholder="you@company.example"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
              autoFocus
            />
          </div>

          <div className="form-group">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline" }}>
              <label htmlFor="login-password">Password</label>
              <Link href="/forgot-password" style={{ fontSize: "13px" }}>
                Forgot password?
              </Link>
            </div>
            <div style={{ position: "relative", display: "flex", alignItems: "center" }}>
              <input
                id="login-password"
                type={showPassword ? "text" : "password"}
                className="form-input"
                placeholder=""
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
                minLength={8}
                style={{ paddingRight: "40px", width: "100%" }}
              />
              <button
                type="button"
                onClick={() => setShowPassword(!showPassword)}
                aria-label={showPassword ? "Hide password" : "Show password"}
                className="password-toggle"
                aria-pressed={showPassword}
                style={{
                  position: "absolute",
                  right: "10px",
                  background: "none",
                  border: "none",
                  cursor: "pointer",
                  color: "var(--text-secondary)",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  padding: "4px",
                }}
              >
                {showPassword ? (
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    <path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24" />
                    <line x1="1" y1="1" x2="23" y2="23" />
                  </svg>
                ) : (
                  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z" />
                    <circle cx="12" cy="12" r="3" />
                  </svg>
                )}
              </button>
            </div>
          </div>

          <button
            type="submit"
            className="btn btn-primary btn-lg btn-full"
            disabled={submitting}
          >
            {submitting ? "Signing in…" : "Sign in"}
          </button>
        </form>

        <p className="auth-footer">
          New to Recruiter AI? <Link href="/register">Create an account</Link>
        </p>
      </div>
    </AuthFrame>
  );
}

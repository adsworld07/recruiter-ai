"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { AuthFrame } from "@/components/auth-frame";
import * as api from "@/lib/api";

export default function ResetPasswordPage() {
  const { token } = useParams<{ token: string }>();
  const [email, setEmail] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);

  useEffect(() => {
    let mounted = true;
    api
      .viewPasswordReset(token)
      .then((data) => mounted && setEmail(data.email))
      .catch((err: unknown) => mounted && setLoadError(err instanceof Error ? err.message : "This reset link is not valid."));
    return () => {
      mounted = false;
    };
  }, [token]);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    if (password !== confirm) {
      setError("The two passwords don't match.");
      return;
    }
    setSubmitting(true);
    try {
      await api.completePasswordReset(token, password);
      setDone(true);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not set the password.");
    } finally {
      setSubmitting(false);
    }
  };

  if (loadError) {
    return (
      <AuthFrame>
        <div className="auth-card">
          <h1>This link isn&apos;t available</h1>
          <p className="subtitle">{loadError}</p>
          <p className="auth-footer">
            <Link href="/forgot-password">Get a new link</Link>
          </p>
        </div>
      </AuthFrame>
    );
  }

  if (!email) {
    return (
      <div className="auth-page" role="main">
        <div className="spinner" />
      </div>
    );
  }

  return (
    <AuthFrame>
      <div className="auth-card">
        <h1>Set a new password</h1>
        {done ? (
          <>
            <div className="alert alert-success" role="status">
              Your password is set. You&apos;ve been signed out everywhere else.
            </div>
            <Link href="/login" className="btn btn-primary btn-lg btn-full">
              Sign in
            </Link>
          </>
        ) : (
          <>
            <p className="subtitle">For {email}. This signs you out of every other session.</p>
            {error && <div className="alert alert-error">{error}</div>}
            <form onSubmit={handleSubmit}>
              <div className="form-group">
                <label htmlFor="new-password">New password</label>
                <input
                  id="new-password"
                  type="password"
                  autoComplete="new-password"
                  className="form-input"
                  placeholder="Minimum 8 characters"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                  minLength={8}
                  autoFocus
                />
              </div>
              <div className="form-group">
                <label htmlFor="confirm-password">Repeat it</label>
                <input
                  id="confirm-password"
                  type="password"
                  autoComplete="new-password"
                  className="form-input"
                  value={confirm}
                  onChange={(e) => setConfirm(e.target.value)}
                  required
                  minLength={8}
                />
              </div>
              <button type="submit" className="btn btn-primary btn-lg btn-full" disabled={submitting}>
                {submitting ? "Saving…" : "Set password"}
              </button>
            </form>
          </>
        )}
      </div>
    </AuthFrame>
  );
}

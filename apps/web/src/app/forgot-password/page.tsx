"use client";

import Link from "next/link";
import { FormEvent, useState } from "react";
import { AuthFrame } from "@/components/auth-frame";
import * as api from "@/lib/api";

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [sent, setSent] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      const res = await api.requestPasswordReset(email.trim());
      setSent(res.message);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not send the link. Try again.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <AuthFrame>
      <div className="auth-card">
        <h1>Reset your password</h1>
        {sent ? (
          <>
            <div className="alert alert-success" role="status">
              {sent}
            </div>
            <p className="subtitle">
              No email after a few minutes? Check spam, or ask your workspace admin for a reset link from Settings →
              Organization.
            </p>
          </>
        ) : (
          <>
            <p className="subtitle">Enter the email you sign in with. We&apos;ll send you a link to set a new password.</p>
            {error && <div className="alert alert-error">{error}</div>}
            <form onSubmit={handleSubmit}>
              <div className="form-group">
                <label htmlFor="reset-email">Email</label>
                <input
                  id="reset-email"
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
              <button type="submit" className="btn btn-primary btn-lg btn-full" disabled={submitting}>
                {submitting ? "Sending…" : "Send reset link"}
              </button>
            </form>
          </>
        )}
        <p className="auth-footer">
          <Link href="/login">Back to sign in</Link>
        </p>
      </div>
    </AuthFrame>
  );
}

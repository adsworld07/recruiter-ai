"use client";

import Link from "next/link";
import { useState } from "react";
import { useParams } from "next/navigation";
import { AuthFrame } from "@/components/auth-frame";
import { useAuth } from "@/lib/auth-context";
import * as api from "@/lib/api";

/** The link from "Confirm your email for Recruiter AI". Confirming is a button, not
 * automatic on load: mail scanners open links, and the person should see what
 * they are confirming. */
export default function VerifyEmailPage() {
  const { token } = useParams<{ token: string }>();
  const { user, refresh } = useAuth();
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [email, setEmail] = useState<string | null>(null);

  const confirm = async () => {
    setError(null);
    setConfirming(true);
    try {
      const res = await api.verifyEmail(token);
      setEmail(res.email);
      await refresh();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "This confirmation link is not valid.");
    } finally {
      setConfirming(false);
    }
  };

  return (
    <AuthFrame>
      <div className="auth-card">
        <h1>{email ? "Your email is confirmed" : "Confirm your email"}</h1>
        {email ? (
          <>
            <div className="alert alert-success" role="status">
              {email} is confirmed. Recruiter AI can now email candidates you approve and publish your job pages.
            </div>
            {/* The one next step, not a footnote link. */}
            <Link href={user ? "/" : "/login"} className="btn btn-primary btn-lg btn-full">{user ? "Continue to Home" : "Sign in"}</Link>
          </>
        ) : (
          <>
            <p className="subtitle">
              Confirming tells candidates that emails and job pages from your workspace really come from your team.
            </p>
            {error && (
              <div className="alert alert-error" role="alert">
                {error}
              </div>
            )}
            <button type="button" className="btn btn-primary btn-lg btn-full" onClick={confirm} disabled={confirming}>
              {confirming ? "Confirming…" : "Confirm my email"}
            </button>
            <p className="auth-footer">
              <Link href={user ? "/" : "/login"}>{user ? "Back to Recruiter AI" : "Sign in"}</Link>
            </p>
          </>
        )}
      </div>
    </AuthFrame>
  );
}

"use client";

import { useAuth } from "@/lib/auth-context";
import Link from "next/link";
import { AuthFrame } from "@/components/auth-frame";
import { useRouter } from "next/navigation";
import { FormEvent, useEffect, useState } from "react";
import * as api from "@/lib/api";

export default function RegisterPage() {
  const { user, loading, register, error } = useAuth();
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [orgName, setOrgName] = useState("");
  const [accessCode, setAccessCode] = useState("");
  // Pilot access: whether a new workspace can be created here at all.
  const [access, setAccess] = useState<api.RegistrationStatus | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);

  useEffect(() => {
    if (!loading && user) router.replace("/");
  }, [loading, user, router]);

  useEffect(() => {
    let mounted = true;
    api
      .registrationStatus()
      // If the check fails, show the form: the server still decides.
      .then((s) => mounted && setAccess(s))
      .catch(() => mounted && setAccess({ mode: "open", accepts_code: false }));
    return () => {
      mounted = false;
    };
  }, []);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setLocalError(null);
    setSubmitting(true);
    try {
      await register(email, password, name, orgName, accessCode.trim());
      router.replace("/");
    } catch (err: unknown) {
      setLocalError(
        err instanceof Error ? err.message : "Registration failed"
      );
    } finally {
      setSubmitting(false);
    }
  };

  if (loading || !access) {
    return (
      <div className="auth-page" role="main">
        <div className="spinner" />
      </div>
    );
  }

  return (
    <AuthFrame>
      <div className="auth-card">
        <h1>Create your workspace</h1>
        {access.mode === "closed" ? (
          <>
            <p className="subtitle">
              Recruiter AI is invite-only. If your team already uses Recruiter AI, ask a teammate who is an
              admin to invite you from Settings → Organization.
            </p>
            <p className="auth-footer">
              Already have an account? <Link href="/login">Sign in</Link>
            </p>
          </>
        ) : (
          <>
          <p className="subtitle">
            {access.mode === "invite_only"
              ? "Recruiter AI is invite-only. Sign up with your work email, or enter the access code you were given."
              : "Set up your workspace. The assistant starts reading candidates as soon as you describe a role."}
          </p>

          {localError && (
            <div className="alert alert-error">{localError}</div>
          )}

          <form onSubmit={handleSubmit}>
            <div className="form-group">
              <label htmlFor="reg-org">Organization name</label>
              <input
                id="reg-org"
                type="text"
                className="form-input"
                placeholder="Acme Corp"
                value={orgName}
                onChange={(e) => setOrgName(e.target.value)}
                required
                autoFocus
              />
            </div>

            <div className="form-group">
              <label htmlFor="reg-name">Your name</label>
              <input
                id="reg-name"
                type="text"
                className="form-input"
                placeholder="Jane Smith"
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </div>

            <div className="form-group">
              <label htmlFor="reg-email">Work email</label>
              <input
                id="reg-email"
                type="email"
                autoComplete="email"
                className="form-input"
                placeholder="jane@acme.example"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
              />
            </div>

            <div className="form-group">
              <label htmlFor="reg-password">Password</label>
              <input
                id="reg-password"
                type="password"
                className="form-input"
                placeholder=""
                autoComplete="new-password"
                aria-describedby="reg-password-hint"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
                minLength={8}
              />
              <p id="reg-password-hint" className="form-hint">At least 8 characters.</p>
            </div>

            {(access.accepts_code || access.mode === "invite_only") && (
              <div className="form-group">
                <label htmlFor="reg-code">Access code</label>
                <input
                  id="reg-code"
                  type="text"
                  className="form-input"
                  autoComplete="off"
                  aria-describedby="reg-code-hint"
                  value={accessCode}
                  onChange={(e) => setAccessCode(e.target.value)}
                />
                <p id="reg-code-hint" className="form-hint">
                  From your Recruiter AI contact. Not needed if your company&apos;s email is already set up for the pilot.
                </p>
              </div>
            )}

            <button
              type="submit"
              className="btn btn-primary btn-lg btn-full"
              disabled={submitting}
            >
              {submitting ? "Creating account…" : "Create account"}
            </button>
          </form>

          <p className="auth-footer">
            Already have an account? <Link href="/login">Sign in</Link>
          </p>
          </>
        )}
      </div>
    </AuthFrame>
  );
}

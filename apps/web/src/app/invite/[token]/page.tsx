"use client";

import { AuthFrame } from "@/components/auth-frame";

import { FormEvent, useEffect, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import * as api from "@/lib/api";
import { useAuth } from "@/lib/auth-context";

type Invite = { organization_name: string; email: string; role: api.TeamRole };

export default function AcceptInvitationPage() {
  const { token } = useParams<{ token: string }>();
  const router = useRouter();
  const { refresh } = useAuth();
  const [invite, setInvite] = useState<Invite | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let mounted = true;
    api
      .viewInvitation(token)
      .then((data) => mounted && setInvite(data))
      .catch((err: unknown) =>
        mounted && setLoadError(err instanceof Error ? err.message : "It may have expired or already been used. Ask your workspace admin to send you a new one.")
      );
    return () => {
      mounted = false;
    };
  }, [token]);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await api.acceptInvitation(token, { name: name.trim(), password });
      await refresh();
      router.replace("/");
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not join the workspace.");
    } finally {
      setSubmitting(false);
    }
  };

  if (loadError) {
    return (
      <AuthFrame>
        <div className="auth-card">
          <h1>This invitation isn&apos;t available</h1>
          <p className="subtitle">{loadError}</p>
          <p className="auth-footer">
            Already joined? <Link href="/login">Sign in</Link>
          </p>
        </div>
      </AuthFrame>
    );
  }

  if (!invite) {
    return (
      <div className="auth-page" role="main">
        <div className="spinner" />
      </div>
    );
  }

  return (
    <AuthFrame>
      <div className="auth-card">
        <h1>Join {invite.organization_name}</h1>
        <p className="subtitle">
          You were invited as {invite.role === "admin" ? "an admin" : "a recruiter"}. Create your account to join
          the team&apos;s hiring workspace.
        </p>

        {error && <div className="alert alert-error">{error}</div>}

        <form onSubmit={handleSubmit}>
          <div className="form-group">
            <label htmlFor="inv-email">Work email</label>
            <input id="inv-email" type="email" className="form-input" value={invite.email} disabled readOnly />
          </div>
          <div className="form-group">
            <label htmlFor="inv-name">Your name</label>
            <input
              id="inv-name"
              type="text"
              className="form-input"
              value={name}
              onChange={(e) => setName(e.target.value)}
              required
              autoFocus
              maxLength={200}
            />
          </div>
          <div className="form-group">
            <label htmlFor="inv-password">Password</label>
            <input
              id="inv-password"
              type="password"
              className="form-input"
              placeholder="Minimum 8 characters"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
              minLength={8}
            />
          </div>
          <button type="submit" className="btn btn-primary btn-lg btn-full" disabled={submitting || !name.trim()}>
            {submitting ? "Joining…" : "Join workspace"}
          </button>
        </form>
      </div>
    </AuthFrame>
  );
}

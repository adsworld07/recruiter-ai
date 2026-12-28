"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import { usePathname } from "next/navigation";
import * as api from "@/lib/api";
import { SESSION_ENDED_EVENT } from "@/lib/plain-errors";
import { useDialogFocus } from "@/lib/use-dialog-focus";

/**
 * When the session ends mid-work, sign in again here, over the page, so the
 * open candidate, a half-written reason or an unsent draft stay exactly as
 * they were. Signing in as someone else reloads, because this page belongs to
 * the person who was signed in.
 */
export function SessionEndedDialog({ email }: { email: string }) {
  const [open, setOpen] = useState(false);
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const dialogRef = useRef<HTMLDivElement>(null);
  const pathname = usePathname();
  useDialogFocus(dialogRef, open);

  useEffect(() => {
    const onEnded = () => setOpen(true);
    window.addEventListener(SESSION_ENDED_EVENT, onEnded);
    return () => window.removeEventListener(SESSION_ENDED_EVENT, onEnded);
  }, []);

  if (!open) return null;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res = await api.login({ email, password });
      setPassword("");
      setOpen(false);
      if (res.email.toLowerCase() !== email.toLowerCase()) window.location.reload();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "That didn't work. Check your password and try again.");
    } finally {
      setBusy(false);
    }
  };

  const next = typeof window === "undefined" ? pathname : window.location.pathname + window.location.search;

  return (
    <div className="modal-backdrop report-problem-backdrop">
      <div
        ref={dialogRef}
        className="report-problem-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="session-ended-title"
        aria-describedby="session-ended-text"
      >
        <h2 id="session-ended-title">Sign in to carry on</h2>
        <p id="session-ended-text" className="text-secondary">
          You&apos;ve been signed out. Nothing on this page has been lost; sign in and it stays as it is.
        </p>
        <form onSubmit={submit}>
          <label className="session-ended-label" htmlFor="session-ended-email">Email</label>
          <input id="session-ended-email" className="form-input" value={email} readOnly />
          <label className="session-ended-label" htmlFor="session-ended-password">Password</label>
          <input
            id="session-ended-password"
            className="form-input"
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            data-autofocus
            required
          />
          {error && <div className="alert alert-error" role="alert">{error}</div>}
          <div className="report-problem-actions">
            <a className="btn btn-ghost btn-sm" href={`/login?next=${encodeURIComponent(next || "/")}`}>
              Use another account
            </a>
            <button className="btn btn-primary btn-sm" type="submit" disabled={busy || !password}>
              {busy ? "Signing in…" : "Sign in"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

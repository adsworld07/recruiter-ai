"use client";

import { FormEvent, useRef, useState } from "react";
import { usePathname } from "next/navigation";
import { CircleHelp } from "lucide-react";
import { useDialogFocus } from "@/lib/use-dialog-focus";
import * as api from "@/lib/api";

/** "Report a problem": a recruiter tells the Recruiter AI team what went wrong
 * without leaving the page. The page they were on is attached (path only). */
export function ReportProblem({ className }: { /** A labelled button in this style; without it, an icon in the top bar. */ className?: string }) {
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const [message, setMessage] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [thanks, setThanks] = useState<string | null>(null);
  const dialogRef = useRef<HTMLDivElement>(null);

  const close = () => {
    setOpen(false);
    setError(null);
    if (thanks) {
      setThanks(null);
      setMessage("");
    }
  };
  useDialogFocus(dialogRef, open, close);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!message.trim()) {
      setError("Write a few words about what happened.");
      return;
    }
    setSending(true);
    setError(null);
    try {
      const res = await api.reportProblem(message.trim(), pathname || undefined);
      setThanks(res.message);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not send your report. Try again in a moment.");
    } finally {
      setSending(false);
    }
  };

  return (
    <>
      <button
        type="button"
        className={className ?? "icon-button"}
        onClick={() => setOpen(true)}
        aria-label={className ? undefined : "Report a problem"}
        title={className ? undefined : "Report a problem"}
      >
        <CircleHelp size={18} aria-hidden="true" />
        {className && <span>Report a problem</span>}
      </button>
      {open && (
        <div className="modal-backdrop report-problem-backdrop" onMouseDown={(e) => e.target === e.currentTarget && close()}>
          <div
            ref={dialogRef}
            className="report-problem-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="report-problem-title"
          >
            <h2 id="report-problem-title">Report a problem</h2>
            {thanks ? (
              <>
                <div className="alert alert-success" role="status">
                  {thanks}
                </div>
                <div className="report-problem-actions">
                  <button type="button" className="btn btn-primary btn-sm" onClick={close} data-autofocus>
                    Done
                  </button>
                </div>
              </>
            ) : (
              <form onSubmit={submit}>
                <p className="form-hint" id="report-problem-hint">
                  What happened, and what did you expect? We&apos;ll see which page you were on. Avoid pasting a
                  candidate&apos;s personal details.
                </p>
                <textarea
                  className="form-input"
                  rows={5}
                  maxLength={4000}
                  aria-label="Describe the problem"
                  aria-describedby="report-problem-hint"
                  value={message}
                  onChange={(e) => setMessage(e.target.value)}
                  data-autofocus
                />
                {error && (
                  <div className="alert alert-error" role="alert">
                    {error}
                  </div>
                )}
                <div className="report-problem-actions">
                  <button type="button" className="btn btn-ghost btn-sm" onClick={close}>
                    Cancel
                  </button>
                  <button type="submit" className="btn btn-primary btn-sm" disabled={sending}>
                    {sending ? "Sending…" : "Send"}
                  </button>
                </div>
              </form>
            )}
          </div>
        </div>
      )}
    </>
  );
}

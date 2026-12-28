"use client";

import { useState } from "react";
import * as api from "@/lib/api";

/** Shown until the account email is confirmed: says what is held back and
 * offers a new link. Everything else in Recruiter AI works meanwhile. */
export function VerifyEmailBanner({ email }: { email: string }) {
  const [state, setState] = useState<"idle" | "sending" | "sent" | "error">("idle");
  const [message, setMessage] = useState<string | null>(null);

  const resend = async () => {
    setState("sending");
    try {
      const res = await api.resendEmailVerification();
      setMessage(res.message);
      setState("sent");
    } catch (err: unknown) {
      setMessage(err instanceof Error ? err.message : "Could not send a new link. Try again in a moment.");
      setState("error");
    }
  };

  return (
    <div className="verify-email-banner" role="status">
      <span className="verify-email-dot" aria-hidden="true" />
      <span className="verify-email-text">
        <strong>Confirm your email</strong> to let Recruiter AI email candidates and publish job pages. We sent a link to{" "}
        {email}.
      </span>
      {state === "sent" || state === "error" ? (
        <span className="verify-email-note">{message}</span>
      ) : (
        <button type="button" className="btn btn-secondary btn-sm" onClick={resend} disabled={state === "sending"}>
          {state === "sending" ? "Sending…" : "Send a new link"}
        </button>
      )}
    </div>
  );
}

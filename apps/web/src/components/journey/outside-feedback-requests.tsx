"use client";

/**
 * D31: ask an interviewer outside the workspace for feedback. Recruiter AI emails them
 * a link that works once and for 14 days; what they send lands here as ordinary
 * feedback, labelled as theirs. The link is also shown once, to share by hand if
 * the email does not arrive.
 */

import { useCallback, useEffect, useState } from "react";
import type * as api from "@/lib/api";
import * as sapi from "@/lib/sourcing-api";
import { btn, card, inputStyle } from "./message-card";

const STATUS: Record<sapi.FeedbackRequestOut["status"], string> = {
  open: "Waiting for their feedback",
  submitted: "Feedback received",
  cancelled: "Cancelled",
  expired: "Link expired",
};
const EMAIL: Record<sapi.FeedbackRequestOut["email_state"], string> = {
  pending: "sending the email…",
  sent: "email sent",
  failed: "the email could not be sent: share the link yourself or send again",
  uncertain: "the email may not have arrived: send again if they didn't get it",
};

/** A cancelled interview has nothing to attach; two with one name are told apart by time. */
export function InterviewOptions({ interviews }: { interviews: api.InterviewOut[] }) {
  return interviews.filter((i) => i.status !== "cancelled").map((i) => (
    <option key={i.id} value={i.id}>
      {`${i.interview_type} with ${i.with_whom ?? i.interviewer_name}${i.confirmed_label ? `, ${i.confirmed_label}` : ""}`}
    </option>
  ));
}

const preparing = (r: sapi.FeedbackRequestOut) => r.status === "open" && r.automatic && !r.asked_at;

export function OutsideFeedbackRequests({
  applicationId,
  interviews,
  onChanged,
  startOpen = false,
  refreshKey = 0,
}: {
  applicationId: string;
  interviews: api.InterviewOut[];
  onChanged: () => Promise<void>;
  /** Open with the request form showing. */
  startOpen?: boolean;
  /** Goes up when the interviews change: cancelling one closes its request. */
  refreshKey?: number;
}) {
  const [requests, setRequests] = useState<sapi.FeedbackRequestOut[]>([]);
  const [open, setOpen] = useState(startOpen);
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [interviewId, setInterviewId] = useState<string>("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [link, setLink] = useState<{ id: string; url: string } | null>(null);
  const [copied, setCopied] = useState(false);

  const load = useCallback(async () => {
    try {
      setRequests(await sapi.listFeedbackRequests(applicationId));
    } catch {
      setRequests([]);
    }
  }, [applicationId]);
  useEffect(() => {
    void load();
  }, [load, refreshKey]);

  const pickInterview = (id: string) => {
    setInterviewId(id);
    const iv = interviews.find((i) => i.id === id);
    if (iv) {
      if (!name) setName(iv.interviewer_name);
      if (!email && iv.interviewer_email) setEmail(iv.interviewer_email);
    }
  };

  const ask = async () => {
    setBusy(true);
    setError(null);
    try {
      const iv = interviews.find((i) => i.id === interviewId);
      const res = await sapi.createFeedbackRequest(applicationId, {
        reviewer_name: name.trim(),
        reviewer_email: email.trim(),
        interview_id: interviewId || null,
        interview_type: iv?.interview_type,
      });
      if (res.link) setLink({ id: res.id, url: res.link });
      setOpen(false);
      setName("");
      setEmail("");
      setInterviewId("");
      await load();
      await onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "That did not go through.");
    } finally {
      setBusy(false);
    }
  };

  const act = async (fn: () => Promise<sapi.FeedbackRequestOut>) => {
    setError(null);
    try {
      const res = await fn();
      if (res.link) setLink({ id: res.id, url: res.link });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "That did not go through.");
    }
  };

  const copy = async (url: string) => {
    try {
      await navigator.clipboard.writeText(url);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  };

  return (
    <div style={{ ...card, marginBottom: "12px" }} aria-label="Feedback from outside interviewers">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
        <div>
          <div style={{ fontSize: "14px", fontWeight: 500 }}>Ask an interviewer by email</div>
          <div style={{ fontSize: "12px", color: "var(--color-text-secondary)" }}>
            They get a link, no account needed; their ratings land here.
          </div>
        </div>
        {!open && (
          <button type="button" style={btn(false)} onClick={() => setOpen(true)}>
            Ask for feedback by link
          </button>
        )}
      </div>

      {open && (
        <form
          style={{ marginTop: "10px" }}
          onSubmit={(e) => {
            e.preventDefault();
            void ask();
          }}
        >
          {interviews.length > 0 && (
            <label style={{ display: "block", fontSize: "12px", color: "var(--color-text-secondary)", margin: "6px 0 3px" }}>
              Interview
              <select style={inputStyle} value={interviewId} onChange={(e) => pickInterview(e.target.value)}>
                <option value="">Not linked to a scheduled interview</option>
                <InterviewOptions interviews={interviews} />
              </select>
            </label>
          )}
          <label style={{ display: "block", fontSize: "12px", color: "var(--color-text-secondary)", margin: "6px 0 3px" }}>
            Their name
            <input style={inputStyle} value={name} onChange={(e) => setName(e.target.value)} maxLength={120} required />
          </label>
          <label style={{ display: "block", fontSize: "12px", color: "var(--color-text-secondary)", margin: "6px 0 3px" }}>
            Their email
            <input style={inputStyle} type="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
          </label>
          <p style={{ fontSize: "12px", color: "var(--color-text-tertiary)", margin: "6px 0" }}>
            They will see the candidate&apos;s name, the role and its requirements. Nothing the Twin concluded, no
            contact details, no resume.
          </p>
          <div style={{ display: "flex", gap: "8px" }}>
            <button type="submit" style={btn(true)} disabled={busy || !name.trim() || !email.trim()}>
              {busy ? "Sending…" : "Send link"}
            </button>
            <button type="button" style={btn(false)} onClick={() => setOpen(false)}>
              Cancel
            </button>
          </div>
        </form>
      )}

      {error && (
        <div role="alert" style={{ fontSize: "13px", color: "var(--color-danger)", marginTop: "8px" }}>
          {error}
        </div>
      )}

      {link && (
        <div role="status" style={{ marginTop: "10px", fontSize: "13px" }}>
          <div style={{ marginBottom: "4px" }}>Their link (shown once):</div>
          <div style={{ display: "flex", gap: "6px", alignItems: "center", flexWrap: "wrap" }}>
            <code style={{ fontSize: "12px", wordBreak: "break-all" }}>{link.url}</code>
            <button type="button" style={btn(false)} onClick={() => void copy(link.url)}>
              {copied ? "Copied" : "Copy"}
            </button>
          </div>
        </div>
      )}

      {requests.length > 0 && (
        <ul style={{ listStyle: "none", margin: "10px 0 0", padding: 0, fontSize: "13px" }}>
          {requests.map((r) => (
            <li
              key={r.id}
              style={{ display: "flex", justifyContent: "space-between", gap: "8px", flexWrap: "wrap", padding: "6px 0", borderTop: "1px solid var(--color-border-subtle)" }}
            >
              <span>
                <strong>{r.reviewer_name}</strong> ({r.reviewer_email}) · {r.interview_type} · {preparing(r) ? "Has the link to prepare. Asked for feedback when the interview ends." : STATUS[r.status]}
                {r.automatic && r.asked_at && <span style={{ color: "var(--color-text-tertiary)" }}> · asked automatically when the interview ended</span>}
                {r.status === "open" && r.reminded_at && <span style={{ color: "var(--color-text-tertiary)" }}> · reminded</span>}
                {r.status === "open" && <span style={{ color: "var(--color-text-tertiary)" }}> · {EMAIL[r.email_state]}</span>}
              </span>
              {r.status === "open" || r.status === "expired" ? (
                <span style={{ display: "flex", gap: "6px" }}>
                  {r.status === "open" && (
                    <>
                      <button type="button" style={btn(false)} onClick={() => void act(() => sapi.resendFeedbackRequest(r.id))}>
                        Send again
                      </button>
                      <button type="button" style={btn(false, true)} onClick={() => void act(() => sapi.cancelFeedbackRequest(r.id))}>
                        Cancel
                      </button>
                    </>
                  )}
                </span>
              ) : null}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

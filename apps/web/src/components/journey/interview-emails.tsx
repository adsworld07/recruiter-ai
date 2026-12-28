"use client";

/**
 * The invitation, the confirmation and the reminder, shown in full and approved
 * together (B-06, D37). The later two are sent only once the candidate has
 * chosen one of the offered times; the only thing filled in is which one.
 */

import { useState } from "react";
import * as api from "@/lib/api";
import { aroundSignOff } from "@/lib/sign-off";
import { LiveEmailPreview } from "@/components/email-preview";
import { btn, inputStyle } from "./message-card";

const WHEN: Partial<Record<api.MessageKind, { title: string; when: string }>> = {
  interview_invitation: { title: "Invitation", when: "Sent now" },
  interview_confirmation: { title: "Confirmation", when: "Sent when they choose a time" },
  interview_reminder: { title: "Reminder", when: "Sent the day before" },
};
const ADDED: Partial<Record<api.MessageKind, string>> = { interview_invitation: "\n[Link for the candidate to choose a time]" };

/** As the server writes it (domain/interviews.CHOSEN_TIME): filled in once a time is chosen. */
const CHOSEN_TIME = "[the time they choose]";
/** domain/candidate_messages: REMIND_BEFORE + REMINDER_GRACE. Sooner than this, the server drops the reminder. */
const TOO_SOON_FOR_REMINDER_MS = 26 * 3600_000;

export function InterviewEmails({ messages, onChanged, agreed = null }: {
  messages: api.CandidateMessageOut[];
  onChanged: () => void | Promise<void>;
  /** The time is already settled (recorded by the team, or chosen): the emails carry it, and go when approved. */
  agreed?: { start: string; label: string | null } | null;
}) {
  const [text, setText] = useState<Record<string, { subject: string; body: string }>>({});
  const tooSoon = (m: api.CandidateMessageOut) =>
    m.kind === "interview_reminder" && !!agreed && new Date(agreed.start).getTime() - Date.now() < TOO_SOON_FOR_REMINDER_MS;
  // A reminder for an interview less than a day away would never be sent: leave it out from the start.
  const [left, setLeft] = useState<Set<string>>(() => new Set(messages.filter(tooSoon).map((m) => m.id)));
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const of = (m: api.CandidateMessageOut) => text[m.id] ?? { subject: m.subject, body: m.body };
  const going = messages.filter((m) => !left.has(m.id));
  const to = messages[0].recipient_email ?? "";
  const first = messages.some((m) => m.kind === "interview_invitation");
  const blank = going.some((m) => !of(m).subject.trim() || !of(m).body.trim());

  const send = async () => {
    setBusy(true);
    setError(null);
    try {
      const items: api.ApprovalItem[] = [];
      for (const m of going) {
        const t = of(m);
        const now = t.subject === m.subject && t.body === m.body ? m : await api.editMessage(m.id, t);
        items.push({ message_id: m.id, recipient_email: to, content_hash: now.content_hash });
      }
      await api.approveMessages(items);
    } catch (err) {
      setError(err instanceof Error ? err.message : "That wasn't approved. Nothing was sent.");
    } finally {
      setBusy(false);
      setConfirming(false);
    }
    await onChanged();
  };

  return (
    <section aria-label="Emails for this interview" style={{ marginTop: "20px", paddingTop: "20px", borderTop: "1px solid var(--color-border)" }}>
      <div style={{ fontSize: "15px", fontWeight: 500 }}>
        {first ? "Review the emails, then approve them together" : "Also tell them by email?"}
      </div>
      <div style={{ fontSize: "13px", color: "var(--color-text-secondary)", margin: "4px 0 12px", overflowWrap: "anywhere" }}>
        To {to || "no email address"}{messages[0].from_label ? ` · from ${messages[0].from_label}` : ""}{messages[0].reply_to ? ` · replies go to ${messages[0].reply_to}` : ""}
      </div>
      {messages.map((m) => {
        const base = WHEN[m.kind] ?? { title: "Email", when: "" };
        const copy = !agreed ? base
          : m.kind === "interview_confirmation" ? { ...base, when: "Sent when you approve" }
            : tooSoon(m) ? { ...base, when: "Not needed: the interview is less than a day away" } : base;
        const on = !left.has(m.id);
        return (
          <fieldset key={m.id} disabled={busy} style={{ border: "none", borderTop: "1px solid var(--color-border-subtle)", margin: 0, padding: "12px 0" }}>
            <legend style={{ float: "left", width: "100%", padding: 0, marginBottom: "8px", fontSize: "14px", fontWeight: 500 }}>
              {m.kind === "interview_invitation" ? copy.title : (
                <label style={{ display: "inline-flex", gap: "8px", alignItems: "center", cursor: "pointer" }}>
                  <input
                    type="checkbox" checked={on}
                    onChange={() => { setConfirming(false); setLeft((s) => { const n = new Set(s); if (!n.delete(m.id)) n.add(m.id); return n; }); }}
                  />
                  {copy.title}
                </label>
              )}
              <span style={{ fontWeight: 400, color: "var(--color-text-tertiary)", fontSize: "13px" }}> · {copy.when}</span>
            </legend>
            {on && (
              <div style={{ clear: "both" }}>
                <input
                  aria-label={`${copy.title} subject`} value={of(m).subject} maxLength={200} style={{ ...inputStyle, marginBottom: "6px" }}
                  onChange={(e) => { setConfirming(false); setText((t) => ({ ...t, [m.id]: { ...of(m), subject: e.target.value } })); }}
                />
                <textarea
                  aria-label={`${copy.title} message`} value={of(m).body} rows={Math.min(9, of(m).body.split("\n").length + 1)} maxLength={5000} style={inputStyle}
                  onChange={(e) => { setConfirming(false); setText((t) => ({ ...t, [m.id]: { ...of(m), body: e.target.value } })); }}
                />
                {m.fixed_block && (
                  <div style={{ fontSize: "13px", whiteSpace: "pre-wrap", color: "var(--color-text-secondary)", background: "var(--color-surface-sunken)", padding: "8px 10px", borderRadius: "var(--radius-md)", marginTop: "6px" }}>
                    <div style={{ fontSize: "12px", color: "var(--color-text-tertiary)" }}>Added by Recruiter AI {aroundSignOff(of(m).body)[1] ? "above your sign-off" : "below your message"}</div>
                    {agreed?.label ? m.fixed_block.replace(CHOSEN_TIME, agreed.label) : m.fixed_block}{ADDED[m.kind] ?? ""}
                  </div>
                )}
                <div style={{ marginTop: "10px" }}>
                  <LiveEmailPreview label={`${copy.title}: the email they'll get`} draft={{ kind: m.kind, ...of(m), message_id: m.id }} />
                </div>
              </div>
            )}
          </fieldset>
        );
      })}
      {error && <div role="alert" style={{ fontSize: "13px", color: "var(--color-danger)", marginBottom: "8px" }}>{error}</div>}
      {confirming ? (
        <div role="group" aria-label="Confirm sending" style={{ fontSize: "13px", padding: "10px 12px", borderRadius: "var(--radius-md)", border: "1px solid var(--color-accent)", background: "var(--color-surface-sunken)" }}>
          This approves the exact {going.length === 1 ? "email" : "emails"} above for <strong>{to}</strong>.
          {first ? " The invitation goes out now." : ""} A sent email can&apos;t be recalled.
          <div style={{ display: "flex", gap: "8px", marginTop: "8px", flexWrap: "wrap" }}>
            <button type="button" style={btn(true)} disabled={busy} onClick={() => void send()}>{busy ? "Approving…" : `Send to ${to}`}</button>
            <button type="button" style={btn(false)} disabled={busy} onClick={() => setConfirming(false)}>Not yet</button>
          </div>
        </div>
      ) : (
        <button type="button" data-approve style={btn(true)} disabled={busy || blank || !to || going.length === 0} onClick={() => setConfirming(true)}>
          {going.length === 1 ? "Approve" : `Approve ${going.length === messages.length ? "all " : ""}${going.length}`}
        </button>
      )}
    </section>
  );
}

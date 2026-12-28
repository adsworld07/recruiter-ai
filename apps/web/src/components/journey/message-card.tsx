"use client";

/**
 * One candidate email awaiting approval or already handled (D26).
 *
 * The recruiter sees exactly what would be sent: recipient, reply-to, subject,
 * message, and the part Recruiter AI adds (offered times, the link). Approving binds
 * those exact words to that recipient; editing clears the approval.
 */

import { useEffect, useRef, useState } from "react";
import * as api from "@/lib/api";
import { deliveryNote } from "@/lib/delivery-note";
import { aroundSignOff } from "@/lib/sign-off";
import { LiveEmailPreview } from "@/components/email-preview";
import { TwinGlyph } from "@/components/twin-glyph";
import { BrandLabel } from "@/components/ui/brand-logo";
import { firstName } from "@/lib/first-name";

export const KIND_LABEL: Record<api.MessageKind, string> = {
  rejection: "Rejection email",
  interview_invitation: "Interview invitation",
  interview_cancellation: "Interview cancellation",
  general: "Email to candidate",
  apply_invitation: "Invitation to apply",
  interview_confirmation: "Interview confirmation",
  interview_reminder: "Interview reminder",
  acknowledgement: "Application received",
  role_closed: "Role closed",
};

/** The same, inside "I drafted this …". */
const inASentence = (kind: api.MessageKind) =>
  kind === "role_closed" ? "email about the role closing" : kind === "acknowledgement" ? "reply to their application" : KIND_LABEL[kind].toLowerCase();

export const DELIVERY_COPY: Record<api.MessageDeliveryState, { label: string; tone: string }> = {
  draft: { label: "Draft. Nothing has been sent.", tone: "var(--color-warning)" },
  scheduled: { label: "Approved. It goes out at the right time, not now.", tone: "var(--color-text-secondary)" },
  queued: { label: "Approved and queued for sending.", tone: "var(--color-text-secondary)" },
  approved_not_sent: { label: "Approved, not sent yet.", tone: "var(--color-warning)" },
  sending: { label: "Sending…", tone: "var(--color-text-secondary)" },
  unconfirmed: {
    label: "Delivery unconfirmed. It is not known whether the candidate received this email.",
    tone: "var(--color-danger)",
  },
  sent: { label: "Sent to the candidate.", tone: "var(--color-success)" },
  not_sent: { label: "Not sent.", tone: "var(--color-danger)" },
  bounced: { label: "Bounced. It never reached them.", tone: "var(--color-danger)" },
  cancelled: { label: "Cancelled. Nothing was sent.", tone: "var(--color-text-secondary)" },
};

export const TRANSIENT: api.MessageDeliveryState[] = ["queued", "sending"];

export const btn = (primary: boolean, danger = false): React.CSSProperties => ({
  display: "inline-flex",
  alignItems: "center",
  gap: "6px",
  height: "32px",
  padding: "0 12px",
  borderRadius: "var(--radius-md)",
  fontSize: "13px",
  fontWeight: 500,
  cursor: "pointer",
  whiteSpace: "nowrap",
  border: primary ? "1px solid var(--color-accent)" : "1px solid var(--color-border-strong)",
  background: primary ? "var(--color-accent)" : "var(--color-surface)",
  color: primary ? "var(--color-accent-foreground)" : danger ? "var(--color-danger)" : "var(--color-text-primary)",
});

export const card: React.CSSProperties = {
  border: "1px solid var(--color-border)",
  borderRadius: "var(--radius-lg)",
  padding: "20px",
  marginBottom: "12px",
  background: "var(--color-surface)",
};

const labelStyle: React.CSSProperties = {
  display: "block",
  fontSize: "13px",
  fontWeight: 500,
  color: "var(--color-text-secondary)",
  marginBottom: "4px",
};

export const inputStyle: React.CSSProperties = {
  width: "100%",
  fontSize: "14px",
  padding: "8px 10px",
  borderRadius: "var(--radius-md)",
  border: "1px solid var(--color-border-input)",
  background: "var(--color-surface)",
  color: "var(--color-text-primary)",
  fontFamily: "inherit",
};

/** "today, 18:31", "12 Dec, 09:05", or "12 Dec 2025, 09:05" (no seconds). */
export function when(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const now = new Date();
  const time = d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
  if (d.toDateString() === now.toDateString()) return `today, ${time}`;
  const date = d.toLocaleDateString(undefined, {
    day: "numeric",
    month: "short",
    ...(d.getFullYear() === now.getFullYear() ? {} : { year: "numeric" }),
  });
  return `${date}, ${time}`;
}

/** Kinds the Twin drafts from the role and the stage; a "general" email may be the recruiter's own words. */
const TWIN_DRAFTS: api.MessageKind[] = [
  "rejection", "interview_invitation", "interview_cancellation", "apply_invitation",
  "interview_confirmation", "interview_reminder", "acknowledgement", "role_closed",
];

/** Who it goes to, as the recruiter says it: a first name, else the address. */
export function recipientWord(message: Pick<api.CandidateMessageOut, "candidate_name" | "recipient_email">): string {
  return firstName(message.candidate_name) || message.recipient_email || "the candidate";
}

/** Words the candidate was already sent, offered again where they may read them sooner (B-19). */
const IN_WHATSAPP: api.MessageKind[] = ["general", "interview_invitation", "interview_confirmation", "interview_reminder"];

export function MessageCard({
  message,
  onChanged,
  onDirty,
  approveLabel = "Approve and send",
}: {
  message: api.CandidateMessageOut;
  onChanged: (msg?: api.CandidateMessageOut) => void | Promise<void>;
  /** Told when an edit is waiting to be saved, and when it no longer is. */
  onDirty?: (id: string, dirty: boolean) => void;
  approveLabel?: string;
}) {
  const [subject, setSubject] = useState(message.subject);
  const [body, setBody] = useState(message.body);
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const copy = DELIVERY_COPY[message.delivery_state];
  const dirty = subject !== message.subject || body !== message.body;
  const id = message.id;
  useEffect(() => {
    onDirty?.(id, dirty);
    return () => onDirty?.(id, false);
  }, [onDirty, id, dirty]);
  const [discarding, setDiscarding] = useState(false);
  // The last step comes to the recruiter: on a long email it opened out of sight.
  const sendRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!confirming) return;
    sendRef.current?.focus({ preventScroll: true });
    sendRef.current?.scrollIntoView?.({ block: "center" });
  }, [confirming]);
  /** Approves the words on screen: an unsaved edit is saved first, and that saved text is what is approved. */
  const approve = async () => {
    const hash = dirty ? (await api.editMessage(id, { subject, body })).content_hash : message.content_hash;
    await api.approveMessages([{ message_id: id, recipient_email: message.recipient_email ?? "", content_hash: hash }]);
  };

  const inWhatsApp = async () => {
    // Opened during the click, or the browser blocks it; the link follows.
    const tab = window.open("", "_blank");
    if (tab) tab.opener = null;
    setNote(null);
    try {
      const { url } = await api.whatsappLink(id);
      if (tab) tab.location.href = url;
      else window.location.href = url;
      setNote("Opened in WhatsApp with these words. It's only sent when you press send there.");
    } catch (err) {
      tab?.close();
      setNote(err instanceof Error ? err.message : "Couldn't open WhatsApp.");
    }
  };

  const run = async (fn: () => Promise<unknown>, done?: string) => {
    setBusy(true);
    setNote(null);
    try {
      await fn();
      if (done) setNote(done);
      setConfirming(false);
      await onChanged();
    } catch (err) {
      setNote(err instanceof Error ? err.message : "That didn't work.");
    } finally {
      setBusy(false);
    }
  };

  const [before, signOff] = aroundSignOff(message.can_edit ? body : message.body);
  return (
    <article aria-label={KIND_LABEL[message.kind]} data-testid="candidate-message" style={card}>
      <div style={{ display: "flex", justifyContent: "space-between", gap: "8px", flexWrap: "wrap" }}>
        <div style={{ fontSize: "15px", fontWeight: 500, color: "var(--color-text-primary)" }}>{KIND_LABEL[message.kind]}</div>
        <div style={{ fontSize: "12px", color: "var(--color-text-tertiary)" }}>
          {message.sent_at ? `Sent ${when(message.sent_at)}` : message.created_at ? `Drafted ${when(message.created_at)}` : ""}
        </div>
      </div>
      <div role="status" style={{ fontSize: "13px", color: copy.tone, margin: "4px 0 12px" }}>
        {copy.label}
        {message.approved_by && message.delivery_state !== "draft" && message.delivery_state !== "cancelled"
          ? ` Approved by ${message.approved_by}.`
          : ""}
      </div>

      {message.delivery_state === "draft" && TWIN_DRAFTS.includes(message.kind) && (
        <p className="twin-line twin-did" style={{ fontSize: "14px", margin: "0 0 12px" }}>
          <TwinGlyph />
          <span>I drafted this {inASentence(message.kind)} for {recipientWord(message)}. Read it, change anything, then approve. Nothing is sent until you do.</span>
        </p>
      )}

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))", gap: "8px", marginBottom: "10px" }}>
        <div>
          <span style={labelStyle}>To</span>
          <span style={{ fontSize: "14px", overflowWrap: "anywhere" }}>{message.recipient_email || "No email address"}</span>
        </div>
        {message.from_label && (
          <div>
            <span style={labelStyle}>From</span>
            <span style={{ fontSize: "14px", overflowWrap: "anywhere" }}>{message.from_label}</span>
          </div>
        )}
        {message.reply_to && (
          <div>
            <span style={labelStyle}>Replies go to</span>
            <span style={{ fontSize: "14px", overflowWrap: "anywhere" }}>{message.reply_to}</span>
          </div>
        )}
      </div>

      {message.can_edit ? (
        <>
          <label style={labelStyle} htmlFor={`subject-${id}`}>Subject</label>
          <input id={`subject-${id}`} value={subject} onChange={(e) => setSubject(e.target.value)} style={{ ...inputStyle, marginBottom: "8px" }} maxLength={200} readOnly={confirming} />
          <label style={labelStyle} htmlFor={`body-${id}`}>Message</label>
          <textarea id={`body-${id}`} value={body} onChange={(e) => setBody(e.target.value)} rows={8} style={inputStyle} maxLength={5000} readOnly={confirming} />
        </>
      ) : (
        <>
          <span style={labelStyle}>Subject</span>
          <div style={{ fontSize: "14px", marginBottom: "8px" }}>{message.subject}</div>
          <span style={labelStyle}>Message</span>
          <div style={{ fontSize: "14px", whiteSpace: "pre-wrap" }}>{message.fixed_block ? before : message.body}</div>
        </>
      )}
      {message.fixed_block && (
        <div style={{ marginTop: "10px" }}>
          <span style={labelStyle}>Added by Recruiter AI {signOff ? "above your sign-off" : "below your message"} (not editable)</span>
          <div style={{ fontSize: "13px", whiteSpace: "pre-wrap", color: "var(--color-text-secondary)", background: "var(--color-surface-sunken)", padding: "8px 10px", borderRadius: "var(--radius-md)" }}>
            {message.fixed_block}
            {message.kind === "interview_invitation" ? "\n[Link for the candidate to choose a time]" : ""}
            {message.kind === "apply_invitation" ? "\n[Link to view the role and apply]" : ""}
          </div>
          {!message.can_edit && signOff && <div style={{ fontSize: "14px", whiteSpace: "pre-wrap", marginTop: "8px" }}>{signOff}</div>}
        </div>
      )}
      {message.kind === "general" && message.delivery_state === "sent" && (
        <div style={{ fontSize: "13px", color: "var(--color-text-secondary)", marginTop: "8px" }}>
          Their reply comes to {message.reply_to || "your own inbox"}, not to this page. To keep it here, tell me what they said, or add a note under Interviews.
        </div>
      )}
      {(message.can_edit || message.can_approve) && (
        <div style={{ marginTop: "12px" }}>
          <LiveEmailPreview draft={{ kind: message.kind, subject, body, message_id: id }} />
        </div>
      )}
      {deliveryNote(message.error_detail) && (
        <div style={{ fontSize: "13px", color: "var(--color-text-secondary)", marginTop: "8px" }}>{deliveryNote(message.error_detail)}</div>
      )}

      {confirming && (
        <div role="group" aria-label="Confirm sending" style={{ marginTop: "12px", padding: "10px 12px", borderRadius: "var(--radius-md)", border: "1px solid var(--color-accent)", background: "var(--color-surface-sunken)", fontSize: "13px" }}>
          This sends the exact message above to <strong>{message.recipient_email}</strong>. A sent email cannot be recalled.
          <div style={{ display: "flex", gap: "8px", marginTop: "8px", flexWrap: "wrap" }}>
            <button
              type="button"
              ref={sendRef}
              style={btn(true)}
              disabled={busy}
              onClick={() => run(approve, "Approved. Sending now.")}
            >
              Send to {message.recipient_email}
            </button>
            <button type="button" style={btn(false)} disabled={busy} onClick={() => setConfirming(false)}>
              Not yet
            </button>
          </div>
        </div>
      )}

      <div style={{ display: "flex", gap: "8px", marginTop: "12px", flexWrap: "wrap" }}>
        {message.can_edit && dirty && !confirming && (
          <button
            type="button"
            style={btn(false)}
            disabled={busy || !subject.trim() || !body.trim()}
            onClick={() => run(() => api.editMessage(id, { subject, body }), "Saved. Approve it to send.")}
          >
            Save changes
          </button>
        )}
        {message.can_approve && !confirming && (
          <button type="button" data-approve style={btn(true)} disabled={busy || !subject.trim() || !body.trim()} onClick={() => setConfirming(true)}>
            {approveLabel} to {recipientWord(message)}
          </button>
        )}
        {message.can_retry && (
          <button type="button" style={btn(true)} disabled={busy} onClick={() => run(() => api.retryMessage(id), "Queued again.")}>
            Retry sending
          </button>
        )}
        {message.can_confirm_delivery && (
          <>
            <button type="button" style={btn(false)} disabled={busy} onClick={() => run(() => api.confirmMessageDelivery(id, "sent"))}>
              It was delivered
            </button>
            <button type="button" style={btn(false)} disabled={busy} onClick={() => run(() => api.confirmMessageDelivery(id, "not_sent"))}>
              It was not delivered
            </button>
          </>
        )}
        {IN_WHATSAPP.includes(message.kind) && message.delivery_state === "sent" && (
          <button type="button" style={btn(false)} disabled={busy} onClick={() => void inWhatsApp()}>
            <BrandLabel brand="whatsapp">Open in WhatsApp</BrandLabel>
          </button>
        )}
        {message.can_cancel && !discarding && (
          <button type="button" style={btn(false, true)} disabled={busy} onClick={() => setDiscarding(true)}>
            {message.delivery_state === "draft" ? "Discard draft" : "Don't send"}
          </button>
        )}
        {message.can_cancel && discarding && (
          // Asked once more, and to the right of where the first press was: in a list the next
          // person's button moves up into this one's place.
          <span style={{ display: "inline-flex", gap: "8px", alignItems: "center", fontSize: "13px" }}>
            {message.delivery_state === "draft" ? "Discard this draft?" : "Stop this email?"}
            <button type="button" style={btn(false)} disabled={busy} onClick={() => setDiscarding(false)}>Keep it</button>
            <button type="button" style={btn(false, true)} disabled={busy} onClick={() => run(() => api.cancelMessage(id), "Cancelled. Nothing was sent.")}>
              {message.delivery_state === "draft" ? "Discard it" : "Stop it"}
            </button>
          </span>
        )}
      </div>
      {message.can_edit && dirty && message.approved_at && (
        <div style={{ fontSize: "12px", color: "var(--color-text-tertiary)", marginTop: "6px" }}>
          Your changes clear the earlier approval.
        </div>
      )}
      {note && (
        <div role="status" style={{ fontSize: "13px", color: "var(--color-text-secondary)", marginTop: "8px" }}>
          {note}
        </div>
      )}
    </article>
  );
}

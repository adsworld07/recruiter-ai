"use client";

/**
 * D32/D35: someone found on LinkedIn or Naukri and added without a resume, or from "People you
 * know" (an earlier application here), doesn't know about the role. They are held as "Not yet applied" — not read, not judged — until they
 * apply. This card is how the recruiter invites them: one email with the job
 * and a link to apply. Nothing is sent until the recruiter presses Send, which
 * is the recorded approval of this exact text and address (D1).
 */

import { useCallback, useEffect, useState } from "react";
import * as api from "@/lib/api";
import { deliveryNote } from "@/lib/delivery-note";
import { DELIVERY_COPY, TRANSIENT, btn, card } from "./message-card";
import { LiveEmailPreview } from "@/components/email-preview";
import { TwinGlyph } from "@/components/twin-glyph";

const label: React.CSSProperties = {
  display: "block",
  fontSize: "12px",
  fontWeight: 500,
  letterSpacing: "0",
  color: "var(--color-text-tertiary)",
  margin: "12px 0 4px",
};

const field: React.CSSProperties = {
  width: "100%",
  boxSizing: "border-box",
  padding: "8px 10px",
  borderRadius: "var(--radius-md)",
  border: "1px solid var(--color-border)",
  background: "var(--color-surface)",
  color: "var(--color-text-primary)",
  fontSize: "14px",
  fontFamily: "inherit",
};

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export function InviteToApplyPanel({
  applicationId,
  onChanged,
}: {
  applicationId: string;
  onChanged?: () => void;
}) {
  const [view, setView] = useState<api.InvitationView | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [email, setEmail] = useState("");
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const v = await api.getInvitation(applicationId);
      setView(v);
      setLoadError(null);
      return v;
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : "Couldn't load the invitation.");
      return null;
    }
  }, [applicationId]);

  useEffect(() => {
    void load().then((v) => {
      if (!v) return;
      const source = v.message ?? v.preview;
      setEmail(v.recipient_email ?? "");
      setSubject(source?.subject ?? "");
      setBody(source?.body ?? "");
    });
  }, [load]);

  // While it is on its way, follow it until it lands.
  const state = view?.message?.delivery_state;
  useEffect(() => {
    if (!state || !TRANSIENT.includes(state)) return;
    const t = setInterval(() => void load(), 5000);
    return () => clearInterval(t);
  }, [state, load]);

  if (loadError) {
    return (
      <section aria-label="Invite to apply" style={card}>
        <div style={{ fontWeight: 500 }}>Invite to apply</div>
        <p role="alert" style={{ color: "var(--color-danger)", fontSize: "13px" }}>{loadError}</p>
        <button type="button" style={btn(false)} onClick={() => void load()}>Try again</button>
      </section>
    );
  }
  if (!view || !view.held) return null;

  const sent = view.message && view.message.delivery_state !== "draft" ? view.message : null;
  // D35: someone from "People you know" applied here once, to a different role.
  const fromEarlier = view.found_via === "earlier_application";

  const send = async () => {
    const to = email.trim();
    if (!EMAIL_RE.test(to)) {
      setError(
        fromEarlier
          ? "Add their email address first. Their earlier resume didn't include one."
          : "Add their email address first. An invitation needs an address to go to.",
      );
      return;
    }
    if (!subject.trim() || !body.trim()) {
      setError("The subject and message can't be empty.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const draft = await api.draftInvitation(applicationId, { email: to, subject, body });
      // Pressing Send approves exactly this text, to exactly this address.
      await api.approveMessages([
        { message_id: draft.id, recipient_email: draft.recipient_email ?? to, content_hash: draft.content_hash },
      ]);
      await load();
      onChanged?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : "The invitation wasn't sent.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section aria-label="Invite to apply" style={{ ...card, borderColor: "var(--color-accent-border, var(--color-border-subtle))" }}>
      <div style={{ fontSize: "15px", fontWeight: 500, color: "var(--color-text-primary)" }}>
        {sent ? "Invitation to apply" : "Not yet applied: invite them to apply"}
      </div>
      <p style={{ fontSize: "13px", color: "var(--color-text-secondary)", margin: "6px 0 0" }}>
        {sent
          ? "When they apply through the link, I read their resume and carry on from there. Until then nothing else happens."
          : fromEarlier
            ? "Added from your earlier candidates, so they don't know about this role yet. Recruiter AI hasn't read or judged them for it. Send one email with the job and a link to apply; they can use the resume you have or send a newer one."
            : "Added without a resume, so they don't know about this role yet. Recruiter AI hasn't read or judged them. Send one email with the job and a link to apply, or add their resume yourself."}
      </p>

      {sent ? (
        <div style={{ marginTop: "10px", fontSize: "13px" }}>
          <span style={{ color: DELIVERY_COPY[sent.delivery_state].tone, fontWeight: 500 }}>
            {DELIVERY_COPY[sent.delivery_state].label}
          </span>
          {sent.recipient_email && (
            <span style={{ color: "var(--color-text-secondary)" }}> To {sent.recipient_email}.</span>
          )}
          {deliveryNote(sent.error_detail) && (
            <div style={{ color: "var(--color-danger)", marginTop: "4px" }}>{deliveryNote(sent.error_detail)}</div>
          )}
        </div>
      ) : !view.can_invite ? (
        <p style={{ marginTop: "10px", fontSize: "13px", color: "var(--color-text-secondary)" }}>
          {view.reason ?? "An invitation can't be sent right now."}
        </p>
      ) : (
        <div>
          {error && (
            <p role="alert" style={{ color: "var(--color-danger)", fontSize: "13px", margin: "10px 0 0" }}>{error}</p>
          )}
          <p className="twin-line twin-did" style={{ fontSize: "14px", margin: "10px 0 0" }}>
            <TwinGlyph />
            <span>I drafted this invitation from the job. Read it, then send it yourself.</span>
          </p>
          <label style={label} htmlFor="invite-email">Their email</label>
          <input id="invite-email" type="email" style={field} value={email} placeholder="name@example.com"
                 autoComplete="off" spellCheck={false} onChange={(e) => setEmail(e.target.value)} />
          <div style={{ fontSize: "12px", color: "var(--color-text-secondary)", marginTop: "8px" }}>
            From <strong>{view.from_label}</strong>
            {view.reply_to ? ` · replies go to ${view.reply_to}` : ""}
          </div>
          <label style={label} htmlFor="invite-subject">Subject</label>
          <input id="invite-subject" type="text" style={field} value={subject} onChange={(e) => setSubject(e.target.value)} />
          <label style={label} htmlFor="invite-body">Message</label>
          <textarea id="invite-body" rows={8} style={{ ...field, resize: "vertical", lineHeight: 1.5 }} value={body}
                    onChange={(e) => setBody(e.target.value)} />
          {(view.message?.fixed_block ?? view.preview?.fixed_block) && (
            <>
              <span style={label}>Added by Recruiter AI (not editable)</span>
              <div style={{ fontSize: "13px", whiteSpace: "pre-wrap", color: "var(--color-text-secondary)", background: "var(--color-surface-sunken)", padding: "8px 10px", borderRadius: "var(--radius-md)" }}>
                {"[Link to view the role and apply]\n"}
                {view.message?.fixed_block ?? view.preview?.fixed_block}
              </div>
            </>
          )}
          <div style={{ marginTop: "12px" }}>
            <LiveEmailPreview draft={{ kind: "apply_invitation", subject, body, fixed_block: view.message?.fixed_block ?? view.preview?.fixed_block ?? "" }} />
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: "10px", marginTop: "14px", flexWrap: "wrap" }}>
            <button type="button" style={btn(true)} disabled={busy} onClick={() => void send()}>
              {busy ? "Sending…" : email.trim() ? `Send invitation to ${email.trim()}` : "Send invitation"}
            </button>
            <span style={{ fontSize: "12px", color: "var(--color-text-tertiary)" }}>
              Pressing Send is your approval. One email; if they don&apos;t apply, they aren&apos;t contacted again about this role.
            </span>
          </div>
        </div>
      )}
    </section>
  );
}

"use client";

/**
 * The candidate's floating action bar (D26): decide in one key, then
 * optionally tell the candidate.
 *
 *   [Not progressing N] [Shortlist S] [▾]   → a one-line reason (required, internal)
 *                                            → after Not progressing: "Also tell Asha?" with the email prefilled
 *
 * Once decided, the bar shows the one expected next step: "Schedule interview"
 * while none is arranged, then "Offer made", "Offer accepted", "Hired". Outcomes
 * that need no reason are recorded in one press, with Undo; the ▾ menu keeps
 * the same outcomes with room for a note.
 *
 * Recruiter AI's rules hold: every decision has a reason, a decision never
 * contacts anyone, and the email goes out only when the recruiter presses
 * Send on the exact text and recipient shown (that press is the approval).
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { ChevronDown, X } from "lucide-react";
import * as api from "@/lib/api";
import { announceMessagesChanged } from "@/lib/messages-events";
import { LiveEmailPreview } from "@/components/email-preview";
import { TwinGlyph } from "@/components/twin-glyph";
import { when } from "./message-card";
import { firstName } from "@/lib/first-name";

type Action = api.RecruiterAction;
type Step =
  | { kind: "reason"; action: Action }
  | { kind: "reply"; action: Action; preview: api.MessagePreview };

const ACTION_COPY: Record<Action, { verb: string; done: string; key?: string }> = {
  advance: { verb: "Shortlist", done: "Shortlisted", key: "S" },
  hold: { verb: "Put on hold", done: "On hold", key: "H" },
  reject: { verb: "Not progressing", done: "Not progressing", key: "N" },
  // B-02: what happened after the interviews. Recording one contacts nobody.
  offer_made: { verb: "Offer made", done: "Offer made" },
  offer_accepted: { verb: "Offer accepted", done: "Offer accepted" },
  offer_declined: { verb: "Offer declined", done: "Offer declined" },
  withdrew: { verb: "Withdrew", done: "Withdrew" },
  hired: { verb: "Hired", done: "Hired" },
};
const ENDED: Action[] = ["reject", "offer_declined", "withdrew"];
/** These say everything themselves; the server agrees (recruiter_decisions.REASON_OPTIONAL). */
const REASON_OPTIONAL: Action[] = ["offer_made", "offer_accepted", "hired"];

/** Outcomes that make sense from here, in the order they happen. The server enforces the same rules. */
function outcomesFrom(current: Action | null): Action[] {
  const offer: Action[] =
    current === "advance" ? ["offer_made"]
      : current === "offer_made" ? ["offer_accepted", "offer_declined"]
        : current === "offer_accepted" ? ["hired"] : [];
  return current && ENDED.includes(current) ? offer : [...offer, "withdrew"];
}

/** Next steps where a draft waits for approval, or someone outside waits for an answer: what the bar's button says. */
const REVIEW: Record<string, string> = {
  send_invitation: "Review invitation",
  screening_approval: "Review question",
  message_draft: "Review email",
  reviewer_question: "Reply to client",
  interview_times: "Offer other times",
  new_times: "Offer other times",
};

const told = (iso: string) => (/^today/.test(when(iso)) ? when(iso) : `on ${when(iso)}`);

const isMac = () => typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform);

function typingIn(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  return target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName);
}

function Kbd({ children, dark = false }: { children: React.ReactNode; dark?: boolean }) {
  return (
    <kbd
      className="cw-kbd"
      aria-hidden="true"
      style={{
        marginLeft: "8px",
        minWidth: "20px",
        padding: "1px 5px",
        borderRadius: "var(--radius-md)",
        fontSize: "12px",
        fontFamily: "inherit",
        border: `1px solid ${dark ? "var(--on-ink-tint-strong)" : "var(--color-border)"}`,
        color: dark ? "var(--white)" : "var(--color-text-secondary)",
      }}
    >
      {children}
    </kbd>
  );
}


const popover: React.CSSProperties = {
  position: "absolute",
  bottom: "calc(100% + 10px)",
  right: 0,
  width: "min(460px, calc(100vw - 32px))",
  background: "var(--color-surface)",
  border: "1px solid var(--color-border)",
  borderRadius: "var(--radius-lg)",
  boxShadow: "var(--shadow-pop)",
  padding: "16px",
  textAlign: "left",
};

const field: React.CSSProperties = {
  width: "100%",
  fontSize: "14px",
  padding: "10px 12px",
  borderRadius: "var(--radius-lg)",
  border: "1px solid var(--color-border-input)",
  background: "var(--color-surface)",
  color: "var(--color-text-primary)",
  fontFamily: "inherit",
  resize: "vertical",
};

export function CandidateActionBar({
  applicationId,
  candidateName,
  onChanged,
  onScheduleInterview,
  onWriteEmail,
  onReview,
  refreshKey = 0,
  nextKind = null,
  roleClosed = false,
  spare = false,
}: {
  refreshKey?: number;
  /** The person's next step (domain/next_step.py), to offer the expected one. */
  nextKind?: string | null;
  applicationId: string;
  candidateName: string;
  onChanged: () => void;
  onScheduleInterview: () => void;
  onWriteEmail: () => void;
  /** Go to the draft that waits for approval (an invitation, a question, an email). */
  onReview?: () => void;
  /** The role is closed: nothing here is pushed as the next thing to do. */
  roleClosed?: boolean;
  /** Their other entry on this role is still going on, so turning this one down tells nobody. */
  spare?: boolean;
}) {
  const [current, setCurrent] = useState<api.DecisionOut | null>(null);
  const [step, setStep] = useState<Step | null>(null);
  const [menuOpen, setMenuOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [missed, setMissed] = useState("");
  const [showMissed, setShowMissed] = useState(false);
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [showSubject, setShowSubject] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const firstField = useRef<HTMLTextAreaElement>(null);
  // The bar's buttons change under the cursor after a decision. For a moment they
  // take no press, so a double-click on "Offer made" can't record "Offer declined".
  const [settling, setSettling] = useState(false);
  useEffect(() => {
    if (!settling) return;
    const t = setTimeout(() => setSettling(false), 1000);
    return () => clearTimeout(t);
  }, [settling]);
  const first = firstName(candidateName || "the candidate");
  const send = isMac() ? "⌘↵" : "Ctrl↵";

  const load = useCallback(async () => {
    try {
      const ds = await api.listDecisions(applicationId);
      setCurrent(ds.find((d) => d.is_current && d.by === "recruiter" && d.action) ?? null);
    } catch {
      setCurrent(null);
    }
  }, [applicationId]);
  // A new candidate (← →) starts clean; a refresh only re-reads the decision.
  useEffect(() => {
    setStep(null);
    setMenuOpen(false);
    setToast(null);
  }, [applicationId]);
  useEffect(() => {
    void load();
  }, [load, refreshKey]);

  useEffect(() => {
    if (step) firstField.current?.focus();
  }, [step]);

  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(null), 5000);
    return () => clearTimeout(t);
  }, [toast]);

  const begin = useCallback((action: Action) => {
    setMenuOpen(false);
    setError(null);
    setReason("");
    setStep({ kind: "reason", action });
  }, []);

  // One-key decisions, as in the rest of the room: S, N, H. Never while typing.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (step || e.metaKey || e.ctrlKey || e.altKey || typingIn(e.target)) return;
      const k = e.key.toLowerCase();
      const action: Action | null = k === "s" ? "advance" : k === "n" ? "reject" : k === "h" ? "hold" : null;
      if (action && current?.action !== action && current?.action !== "hired") {
        e.preventDefault();
        begin(action);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [step, current, begin]);

  const close = () => {
    setStep(null);
    setError(null);
  };

  // Escape closes what is open here, wherever the cursor is, and nothing behind it:
  // caught before the page's own Escape, which closes the whole candidate.
  const open = menuOpen || step !== null;
  useEffect(() => {
    if (!open) return;
    const onEscape = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.preventDefault();
      e.stopImmediatePropagation();
      setMenuOpen(false);
      setStep(null);
      setError(null);
    };
    window.addEventListener("keydown", onEscape, true);
    return () => window.removeEventListener("keydown", onEscape, true);
  }, [open]);

  /** One press for an outcome that needs no reason: recorded at once, with Undo. */
  const recordNow = async (action: Action) => {
    setMenuOpen(false);
    setStep(null);
    setBusy(true);
    try {
      const res = await api.recordDecision(applicationId, { action, reason: "", missed: [] });
      setSettling(true);
      await load();
      onChanged();
      setToast(`${ACTION_COPY[action].done}. Nothing was sent to ${first}.${res.notice ? ` ${res.notice}` : ""}`);
    } catch (err) {
      setToast(err instanceof Error ? err.message : "Could not record it.");
    } finally {
      setBusy(false);
    }
  };

  const confirmDecision = async () => {
    if (!step || step.kind !== "reason") return;
    const optional = REASON_OPTIONAL.includes(step.action) && !reason.trim();
    if (!optional && reason.trim().length < 3) {
      setError("Add a short reason. It stays internal.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const res = await api.recordDecision(applicationId, {
        action: step.action,
        reason: reason.trim(),
        missed: missed.trim() ? [{ note: missed.trim() }] : [],
      });
      setMissed("");
      setShowMissed(false);
      setSettling(true);
      await load();
      onChanged();
      const done = ACTION_COPY[step.action].done;
      // Only a rejection leads on to an email: telling them is usually the point.
      // After a shortlisting the bar offers the next step instead (Write an email is in ▾).
      if (step.action !== "reject") {
        setStep(null);
        setToast(`${done}. Nothing was sent to ${first}.${res.notice ? ` ${res.notice}` : ""}`);
        return;
      }
      if (spare) {
        setStep(null);
        setToast(`${done}. Nothing was sent to ${first}: their other entry is still going on.`);
        return;
      }
      const preview = await api.previewMessage(applicationId, step.action === "reject" ? "rejection" : "general");
      if (preview.already_told_at) {
        setStep(null);
        setToast(`${done}. ${first} was already told ${told(preview.already_told_at)}, so nothing more was sent.`);
        return;
      }
      if (!preview.recipient_email) {
        setStep(null);
        setToast(`${done}. There is no email address for ${first}, so they can't be told from Recruiter AI.`);
        return;
      }
      setSubject(preview.subject);
      setBody(step.action === "reject" ? preview.body : "");
      setShowSubject(false);
      setStep({ kind: "reply", action: step.action, preview });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not record the decision.");
    } finally {
      setBusy(false);
    }
  };

  const sendReply = async () => {
    if (!step || step.kind !== "reply" || !body.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const draft =
        step.action === "reject"
          ? await api.draftRejectionWith(applicationId, { subject: subject.trim(), body: body.trim() })
          : await api.draftMessage(applicationId, { subject: subject.trim(), body: body.trim() });
      // Pressing Send on this exact text and recipient is the approval.
      await api.approveMessages([
        { message_id: draft.id, recipient_email: step.preview.recipient_email ?? "", content_hash: draft.content_hash },
      ]);
      setStep(null);
      setToast(`Sending to ${step.preview.recipient_email}. Track it in Messages.`);
      announceMessagesChanged();
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "The email was not sent.");
    } finally {
      setBusy(false);
    }
  };

  const undo = async () => {
    if (!current) return;
    setBusy(true);
    try {
      const res = await api.undoDecision(applicationId, current.id);
      setStep(null); // "Also tell them?" goes with the decision it was about
      setToast(res.message || "Decision undone.");
      await load();
      onChanged();
    } catch (err) {
      setToast(err instanceof Error ? err.message : "Could not undo.");
    } finally {
      setBusy(false);
    }
  };

  const onPopoverKey = (e: React.KeyboardEvent) => {
    // Only the decision has a shortcut. Sending can't be undone, so it is a button:
    // the same keys pressed twice must never email a rejection.
    if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
      e.preventDefault();
      if (step?.kind === "reason") void confirmDecision();
    }
  };

  const standing = current?.action ?? null;
  const outcomes = outcomesFrom(standing);
  // The expected answer to an offer is one press away; everything else is in the menu.
  // Schedule interview leads when no interview is arranged; an offer stays one press
  // too, since a client may have interviewed the person outside Recruiter AI.
  // After a client's no the question is whether they go on, so Not progressing takes the offer's
  // place; on a closed role nothing is pushed. Every outcome stays in the menu.
  const clientNo = nextKind === "client_no" && standing === "advance";
  const next = outcomes.filter((a) => a !== "withdrew" && !(a === "offer_made" && (clientNo || roleClosed)));
  const scheduleNext = standing === "advance" && nextKind === "schedule" && !roleClosed;
  // A draft waiting for approval, or a client or candidate waiting for an answer, is the
  // next step: it leads, whatever was decided.
  const review = onReview ? REVIEW[nextKind ?? ""] : undefined;
  const held = busy || settling;
  const decisions: Action[] = standing === "hired" ? [] : ["advance", "hold", "reject"];
  const menuItems: { label: string; key?: string; onSelect: () => void; current?: boolean; divider?: boolean }[] = [
    ...decisions.map((a) => ({
      label: ACTION_COPY[a].verb, key: ACTION_COPY[a].key, onSelect: () => begin(a), current: standing === a,
    })),
    ...outcomes.map((a, i) => ({ label: ACTION_COPY[a].verb, onSelect: () => begin(a), divider: i === 0 && decisions.length > 0 })),
    { label: "Schedule an interview", divider: true, onSelect: () => { setMenuOpen(false); onScheduleInterview(); } },
    { label: "Write an email", onSelect: () => { setMenuOpen(false); onWriteEmail(); } },
  ];

  // Rendered inside the candidate panel (and so inside the candidate modal's
  // dialog): its focus trap and aria-modal must include the bar.
  return (
    <div className="cw-action-bar" role="region" aria-label="Decide on this candidate">
      <div className="cw-action-bar-inner">
        {current ? (
          <>
            {/* The decision is a state, not a button: set as words. */}
            <span className="cw-action-bar-state" aria-live="polite">
              <span>Decided:&nbsp;</span>
              <strong style={{ color: "var(--color-text-primary)", fontWeight: 500 }}>{ACTION_COPY[current.action!].done}</strong>
            </span>
            {review && (
              <button type="button" data-emphasis="primary" className="btn btn-primary" disabled={held} onClick={onReview}>
                {review}
              </button>
            )}
            {clientNo && (
              <button type="button" data-emphasis="secondary" className="btn btn-secondary" disabled={held} onClick={() => begin("reject")} aria-keyshortcuts="N">
                Not progressing <Kbd>N</Kbd>
              </button>
            )}
            {scheduleNext && !review && (
              <button type="button" data-emphasis="primary" className="btn btn-primary" disabled={held} onClick={onScheduleInterview}>
                Schedule interview
              </button>
            )}
            {next.map((a, i) => {
              const lead = !scheduleNext && !review && i === 0 && !ENDED.includes(a);
              return (
                <button key={a} type="button" data-emphasis={lead ? "primary" : "secondary"} className={`btn ${lead ? "btn-primary" : "btn-secondary"}`} disabled={held} onClick={() => (REASON_OPTIONAL.includes(a) ? void recordNow(a) : begin(a))}>
                  {ACTION_COPY[a].verb}
                </button>
              );
            })}
            {current.undoable && (
              <button type="button" className="btn btn-secondary" disabled={held} onClick={undo}>
                Undo
              </button>
            )}
          </>
        ) : (
          <>
            {/* One primary per bar: the positive next step. Not progressing stays one press (and N). */}
            <button type="button" className="btn btn-secondary" onClick={() => begin("reject")} aria-keyshortcuts="N" data-emphasis="secondary">
              Not progressing <Kbd>N</Kbd>
            </button>
            <button type="button" className={`btn ${review || roleClosed ? "btn-secondary" : "btn-primary"}`} onClick={() => begin("advance")} aria-keyshortcuts="S" data-emphasis={review || roleClosed ? "secondary" : "primary"}>
              Shortlist <Kbd dark={!review && !roleClosed}>S</Kbd>
            </button>
            {review && (
              <button type="button" className="btn btn-primary" data-emphasis="primary" onClick={onReview}>
                {review}
              </button>
            )}
          </>
        )}
        <button
          type="button"
          aria-label="More actions"
          aria-haspopup="menu"
          aria-expanded={menuOpen}
          onClick={() => { setMenuOpen((v) => !v); setStep(null); }}
          className="btn btn-secondary"
          style={{ width: "36px", padding: 0 }}
        >
          <ChevronDown size={16} />
        </button>

        {menuOpen && (
          <div role="menu" aria-label="Actions" style={{ ...popover, width: "260px", padding: "6px" }}>
            {menuItems.map((m) => (
              <button
                key={m.label}
                type="button"
                role="menuitem"
                disabled={m.current}
                onClick={m.onSelect}
                style={{
                  display: "flex", justifyContent: "space-between", alignItems: "center", width: "100%",
                  padding: "9px 10px", border: "none", borderRadius: "var(--radius-md)", background: "none", fontSize: "14px",
                  cursor: m.current ? "default" : "pointer", color: m.current ? "var(--color-text-tertiary)" : "var(--color-text-primary)",
                  borderTop: m.divider ? "1px solid var(--color-border-subtle)" : "none",
                }}
              >
                <span>{m.current ? "✓ " : ""}{m.label}</span>
                {m.key && <Kbd>{m.key}</Kbd>}
              </button>
            ))}
          </div>
        )}

        {step?.kind === "reason" && (
          <div role="dialog" aria-label={`${ACTION_COPY[step.action].verb} ${first}`} style={popover} onKeyDown={onPopoverKey}>
            <Header title={`${ACTION_COPY[step.action].verb}: ${first}`} onClose={close} />
            <label htmlFor="bar-reason" style={{ display: "block", fontSize: "13px", color: "var(--color-text-secondary)", margin: "2px 0 6px" }}>
              {REASON_OPTIONAL.includes(step.action) ? "Anything to note? Optional, internal only." : "Why? Needed, internal only."} {step.action === "reject" ? `${first} is not told unless you send an email next.` : ""}
            </label>
            <textarea id="bar-reason" ref={firstField} value={reason} onChange={(e) => setReason(e.target.value)} rows={2} maxLength={2000} style={field} placeholder={decisionsPlaceholder(step.action)} />
            {!isJudgment(step.action) ? null : showMissed ? (
              <>
                <label htmlFor="bar-missed" style={{ display: "block", fontSize: "13px", color: "var(--color-text-secondary)", margin: "10px 0 6px" }}>
                  What did the Twin miss? Optional. Kept on their timeline with your reason.
                </label>
                <textarea id="bar-missed" value={missed} onChange={(e) => setMissed(e.target.value)} rows={2} maxLength={2000} style={field} />
              </>
            ) : (
              <button
                type="button"
                onClick={() => setShowMissed(true)}
                style={{ marginTop: "8px", background: "none", border: "none", padding: 0, fontSize: "13px", color: "var(--color-text-tertiary)", cursor: "pointer" }}
              >
                + Note what I missed
              </button>
            )}
            <Footer error={error} busy={busy} onCancel={close} onConfirm={confirmDecision} confirmLabel="Confirm" shortcut={send} />
          </div>
        )}

        {step?.kind === "reply" && (
          <div role="dialog" aria-label={replyTitle(step.action, first)} style={{ ...popover, maxHeight: "calc(100vh - 150px)", overflowY: "auto" }} onKeyDown={onPopoverKey}>
            <Header title={replyTitle(step.action, first)} onClose={close} />
            {step.action === "reject" && step.preview.body && (
              <p className="twin-line twin-did" style={{ fontSize: "13px", margin: "2px 0 6px" }}>
                <TwinGlyph />
                <span>I drafted a kind note for {first}. Change anything; nothing is sent until you press Send.</span>
              </p>
            )}
            <div style={{ fontSize: "13px", color: "var(--color-text-secondary)", margin: "2px 0 10px" }}>
              Goes to <strong>{step.preview.recipient_email}</strong>
              {step.preview.from_label ? <> from {step.preview.from_label}</> : null}; replies come to you.{" "}
              <button type="button" onClick={() => setShowSubject((v) => !v)} style={{ background: "none", border: "none", padding: 0, color: "var(--color-link)", textDecoration: "underline", cursor: "pointer", fontSize: "13px" }}>
                {showSubject ? "Hide subject" : "Edit subject"}
              </button>
            </div>
            {showSubject && (
              <input aria-label="Subject" value={subject} onChange={(e) => setSubject(e.target.value)} maxLength={200} style={{ ...field, marginBottom: "8px" }} />
            )}
            <textarea
              ref={firstField}
              aria-label="Message"
              value={body}
              onChange={(e) => setBody(e.target.value)}
              rows={5}
              maxLength={5000}
              style={field}
              placeholder="Write your message here…"
            />
            {body.trim() && (
              <div style={{ marginTop: "10px" }}>
                <LiveEmailPreview draft={{ kind: step.preview.kind, subject, body }} maxHeight="min(26vh, 260px)" />
              </div>
            )}
            {step.action === "advance" && (
              <button type="button" onClick={() => { close(); onScheduleInterview(); }} style={{ background: "none", border: "none", padding: "6px 0 0", color: "var(--color-link)", textDecoration: "underline", cursor: "pointer", fontSize: "13px" }}>
                Schedule an interview instead
              </button>
            )}
            <Footer
              error={error}
              busy={busy}
              onCancel={close}
              cancelLabel="Don't send"
              onConfirm={sendReply}
              confirmLabel={`Send to ${first}`}
              disabled={!body.trim()}
              note="A sent email can't be recalled."
            />
          </div>
        )}
      </div>
      {toast && (
        <div role="status" className="settle cw-action-bar-toast">
          {toast}
        </div>
      )}
    </div>
  );
}

/** Shortlist, hold and reject are judgments about fit; outcomes are facts. */
function isJudgment(action: Action): boolean {
  return action === "advance" || action === "hold" || action === "reject";
}

function decisionsPlaceholder(action: Action): string {
  // Questions, not examples: an example from another trade reads as the wrong role.
  if (action === "advance") return "What stood out?";
  if (action === "hold") return "What are you waiting for?";
  if (action === "reject") return "What was missing?";
  if (action === "offer_declined") return "e.g. Took another offer";
  if (action === "withdrew") return "e.g. Staying in their current job";
  return action === "hired" ? "e.g. Starts 12 January" : "";
}

function replyTitle(action: Action, first: string): string {
  return action === "reject" ? `Also tell ${first}?` : `Also send ${first} a message?`;
}

function Header({ title, onClose }: { title: string; onClose: () => void }) {
  return (
    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "4px" }}>
      <div style={{ fontSize: "16px", fontWeight: 500, color: "var(--color-text-primary)" }}>{title}</div>
      <button type="button" aria-label="Close" onClick={onClose} style={{ background: "none", border: "none", cursor: "pointer", color: "var(--color-text-tertiary)", display: "flex" }}>
        <X size={18} />
      </button>
    </div>
  );
}

function Footer({
  error, busy, onCancel, onConfirm, confirmLabel, cancelLabel = "Cancel", shortcut, disabled = false, note,
}: {
  error: string | null; busy: boolean; onCancel: () => void; onConfirm: () => void; confirmLabel: string;
  cancelLabel?: string; shortcut?: string; disabled?: boolean; note?: string;
}) {
  return (
    <>
      {error && <div role="alert" style={{ color: "var(--color-danger)", fontSize: "13px", marginTop: "8px" }}>{error}</div>}
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "10px", marginTop: "12px" }}>
        <button type="button" onClick={onCancel} disabled={busy} style={{ height: "42px", borderRadius: "var(--radius-lg)", border: "1px solid var(--color-border)", background: "var(--color-surface)", fontSize: "14px", fontWeight: 500, cursor: "pointer", color: "var(--color-text-primary)" }}>
          {cancelLabel}
        </button>
        <button type="button" onClick={onConfirm} disabled={busy || disabled} style={{ height: "42px", borderRadius: "var(--radius-lg)", border: "none", background: "var(--color-ink)", color: "var(--white)", fontSize: "14px", fontWeight: 500, cursor: busy || disabled ? "default" : "pointer", opacity: busy || disabled ? 0.6 : 1 }}>
          {busy ? "…" : confirmLabel}
          {shortcut && <Kbd dark>{shortcut}</Kbd>}
        </button>
      </div>
      {note && <div style={{ fontSize: "12px", color: "var(--color-text-tertiary)", marginTop: "6px" }}>{note}</div>}
    </>
  );
}

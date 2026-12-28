"use client";

/**
 * The same decision for several people (B-05). One reason, one click, and each
 * person still gets their own record and their own undo. Nobody is told anything:
 * after "Not progressing" it offers to draft the emails. They are shown in full,
 * with every recipient, in this same window, and go only when the recruiter
 * presses "Send these N emails" (all or nothing, exact text and address, D26).
 */

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { LiveEmailPreview } from "@/components/email-preview";
import { inputStyle } from "@/components/journey/message-card";
import * as api from "@/lib/api";
import { joinNames } from "@/lib/join-names";
import { announceMessagesChanged } from "@/lib/messages-events";

type Action = "advance" | "hold" | "reject";
const count = (n: number) => `${n} ${n === 1 ? "person" : "people"}`;
const COPY: Record<Action, { button: string; title: string; confirm: (n: number) => string; done: (n: number) => string }> = {
  advance: { button: "Shortlist", title: "Shortlist", confirm: (n) => `Shortlist ${count(n)}`, done: (n) => `${count(n)} shortlisted.` },
  hold: { button: "Put on hold", title: "Put on hold", confirm: (n) => `Put ${count(n)} on hold`, done: (n) => `${count(n)} on hold.` },
  reject: { button: "Not progressing", title: "Not progressing", confirm: (n) => `Mark ${count(n)} not progressing`, done: (n) => `${count(n)} marked not progressing.` },
};

export function BulkDecide({ hiringGoalId, people, onDone, onFinished }: {
  hiringGoalId: string;
  people: { id: string; name: string }[];
  /** Something was saved: reload the list. */
  onDone: () => void | Promise<void>;
  /** Decided and closed: nobody stays ticked, so the next decision can't land on them too. */
  onFinished?: () => void;
}) {
  const [action, setAction] = useState<Action | null>(null);
  const [asked, setAsked] = useState(people);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<api.BulkDecisionOut | null>(null);
  const [drafted, setDrafted] = useState<string | null>(null);
  const [drafts, setDrafts] = useState<api.CandidateMessageOut[]>([]);
  const [sent, setSent] = useState<string | null>(null);
  const [read, setRead] = useState<Set<string>>(new Set()); // drawn once opened, not all at once
  // Drafting sends nothing: the emails still wait for the named Send button.
  const [alsoDraft, setAlsoDraft] = useState(true);

  const open = (a: Action) => {
    setAsked(people);
    setAction(a);
    setReason("");
    setError(null);
    setResult(null);
    setDrafted(null);
    setDrafts([]);
    setSent(null);
    setAlsoDraft(true);
  };
  const run = async (fn: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
    } catch (err) {
      setError(err instanceof Error ? err.message : "That wasn't saved. Try again.");
    } finally {
      setBusy(false);
    }
  };
  const draftFor = async (ids: string[]) => {
    const { drafts: made, skipped } = await api.draftRejections(hiringGoalId, ids);
    setDrafts(made.filter((m) => m.can_approve));
    setDrafted(skipped.length ? `${count(skipped.length)} couldn't be drafted: ${skipped[0].reason}` : "");
    announceMessagesChanged();
  };
  const decide = () => run(async () => {
    const res = await api.decideSeveral(hiringGoalId, { application_ids: asked.map((p) => p.id), action: action!, reason: reason.trim() });
    setResult(res);
    if (action === "reject" && alsoDraft && res.decided.length > 0) await draftFor(res.decided.map((d) => d.application_id));
    await onDone();
  });
  const draft = () => run(async () => {
    await draftFor(result!.decided.map((d) => d.application_id));
    await onDone();
  });
  // Pressing this, under every recipient and the exact text, is the approval.
  const send = () => run(async () => {
    const res = await api.approveMessages(drafts.map((m) => ({ message_id: m.id, recipient_email: m.recipient_email ?? "", content_hash: m.content_hash })));
    setSent(`Approved ${res.approved}. Sending now. Track them under “Not progressing” on this page.`);
    setDrafts([]);
    announceMessagesChanged();
  });

  const close = () => {
    setAction(null);
    if (result && result.decided.length > 0) onFinished?.();
  };

  const copy = action && COPY[action];
  return (
    <>
      {(Object.keys(COPY) as Action[]).map((a) => (
        <button key={a} type="button" className={a === "advance" ? "hw-bulk-btn hw-bulk-btn--primary" : "hw-bulk-btn"} data-emphasis={a === "advance" ? "primary" : "secondary"} onClick={() => open(a)}>{COPY[a].button}</button>
      ))}
      {copy && (
        <Modal title={copy.title} onClose={close}>
          {!result ? (
            <form onSubmit={(e) => { e.preventDefault(); void decide(); }}>
              <p style={{ fontSize: "14px", margin: "0 0 12px" }}>{joinNames(asked.map((p) => p.name), 8)}.</p>
              <label htmlFor="bulk-reason" style={{ display: "block", fontSize: "13px", fontWeight: 500, marginBottom: "4px" }}>
                Reason, saved for each of them (only your team sees it)
              </label>
              <textarea id="bulk-reason" data-autofocus rows={2} value={reason} maxLength={2000} style={inputStyle} onChange={(e) => setReason(e.target.value)} />
              {action === "reject" && (
                <label style={{ display: "flex", gap: "8px", alignItems: "flex-start", fontSize: "14px", marginTop: "10px" }}>
                  <input type="checkbox" checked={alsoDraft} onChange={(e) => setAlsoDraft(e.target.checked)} style={{ marginTop: "3px" }} />
                  <span>Draft their emails to review</span>
                </label>
              )}
              <p style={{ fontSize: "13px", color: "var(--color-text-secondary)", margin: "8px 0 14px" }}>
                {action === "reject" && alsoDraft
                  ? "Nobody is emailed until you approve the drafts. You can undo it for anyone on their page."
                  : "Nobody is emailed. You can undo it for anyone on their page."}
              </p>
              {error && <p role="alert" style={{ color: "var(--color-danger)", fontSize: "13px" }}>{error}</p>}
              <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
                <Button type="submit" disabled={busy || reason.trim().length < 3}>{busy ? "Saving…" : copy.confirm(asked.length)}</Button>
                <Button type="button" variant="ghost" onClick={() => setAction(null)}>Cancel</Button>
              </div>
            </form>
          ) : (
            <div role="status">
              <p style={{ fontSize: "14px", margin: "0 0 10px" }}>
                {copy.done(result.decided.length)}
                {action === "reject" && result.decided.length > 0 && !sent && " They haven't been told."}
              </p>
              {result.skipped.length > 0 && (
                <div style={{ fontSize: "13px", color: "var(--color-text-secondary)", marginBottom: "10px" }}>
                  Not changed:
                  <ul style={{ margin: "4px 0 0", paddingLeft: "18px" }}>
                    {result.skipped.map((s) => <li key={s.application_id}>{s.candidate_name}: {s.reason}</li>)}
                  </ul>
                </div>
              )}
              {drafted && <p style={{ fontSize: "14px", margin: "0 0 14px" }}>{drafted}</p>}
              {drafts.length > 0 && (
                <section aria-label="Approve these emails" style={{ margin: "0 0 12px" }}>
                  <p style={{ fontSize: "14px", fontWeight: 500, margin: "0 0 6px" }}>
                    {drafts.length === 1 ? "This email goes" : `These ${drafts.length} emails go`} exactly as written:
                  </p>
                  <ol style={{ margin: 0, paddingLeft: "20px", fontSize: "13px", maxHeight: "40vh", overflowY: "auto" }}>
                    {drafts.map((m) => (
                      <li key={m.id} style={{ marginBottom: "8px" }}>
                        <strong>{m.candidate_name}</strong> &lt;{m.recipient_email}&gt;: “{m.subject}”
                        <details style={{ marginTop: "2px" }} onToggle={(e) => { if (e.currentTarget.open) setRead((s) => new Set(s).add(m.id)); }}>
                          <summary style={{ cursor: "pointer", color: "var(--color-text-secondary)" }}>Read the email</summary>
                          <div style={{ marginTop: "6px" }}>
                            {read.has(m.id) ? (
                              <LiveEmailPreview draft={{ kind: m.kind, subject: m.subject, body: m.body, message_id: m.id }}>
                                <div style={{ whiteSpace: "pre-wrap" }}>{[m.body, m.fixed_block].filter(Boolean).join("\n\n")}</div>
                              </LiveEmailPreview>
                            ) : (
                              <div style={{ whiteSpace: "pre-wrap" }}>{[m.body, m.fixed_block].filter(Boolean).join("\n\n")}</div>
                            )}
                          </div>
                        </details>
                      </li>
                    ))}
                  </ol>
                  <p style={{ fontSize: "12px", color: "var(--color-text-secondary)", margin: "6px 0 0" }}>
                    Sent emails can&apos;t be recalled. To change one first, choose Not yet and edit it under “Not progressing” on this page.
                  </p>
                </section>
              )}
              {sent && <p style={{ fontSize: "14px", margin: "0 0 14px" }}>{sent}</p>}
              {error && <p role="alert" style={{ color: "var(--color-danger)", fontSize: "13px" }}>{error}</p>}
              <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
                {action === "reject" && result.decided.length > 0 && drafted === null && (
                  <Button type="button" disabled={busy} onClick={() => void draft()}>
                    Draft {result.decided.length} {result.decided.length === 1 ? "email" : "emails"} to review
                  </Button>
                )}
                {drafts.length > 0 && (
                  <Button type="button" disabled={busy} onClick={() => void send()}>
                    {drafts.length === 1 ? `Send to ${drafts[0].recipient_email}` : `Send these ${drafts.length} emails`}
                  </Button>
                )}
                <Button type="button" variant="ghost" onClick={close}>{drafts.length > 0 ? "Not yet" : "Done"}</Button>
              </div>
            </div>
          )}
        </Modal>
      )}
    </>
  );
}

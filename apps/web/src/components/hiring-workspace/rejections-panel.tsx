"use client";

/**
 * Telling candidates marked "not progressing" (D26) and, once the role has closed,
 * the people nobody had decided on.
 *
 * Marking someone not progressing is internal. From here the recruiter drafts
 * rejection emails for the people they choose, reviews and edits each one,
 * and approves them: one by one, or together after seeing every recipient and
 * message in one list. Nothing is sent on a recommendation.
 */

import { ChevronDown, ChevronUp, MailX } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import * as api from "@/lib/api";
import { MessageCard, DELIVERY_COPY, TRANSIENT, btn, card, recipientWord } from "@/components/journey/message-card";
import { joinNames } from "@/lib/join-names";
import { announcePeopleChanged, onMessagesChanged } from "@/lib/messages-events";

/** States in which the email has reached them, or may have. */
const TOLD: api.MessageDeliveryState[] = ["sent", "queued", "sending", "unconfirmed"];

export function RejectionsPanel({ hiringGoalId }: { hiringGoalId: string }) {
  const [people, setPeople] = useState<api.RejectionPerson[]>([]);
  const [open, setOpen] = useState(false);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  // Emails being edited below. Sending the batch would send the words saved before the edit.
  const [unsaved, setUnsaved] = useState<Set<string>>(new Set());
  const onDirty = useCallback((id: string, dirty: boolean) => setUnsaved((s) => {
    if (s.has(id) === dirty) return s;
    const next = new Set(s);
    if (dirty) next.add(id);
    else next.delete(id);
    return next;
  }), []);
  const [note, setNote] = useState<string | null>(null);
  // The emails just approved here, watched until each has gone out or hasn't.
  const [sending, setSending] = useState<Set<string>>(new Set());

  const load = useCallback(async () => {
    try {
      setPeople((await api.rejectionOverview(hiringGoalId)).people);
    } catch {
      setPeople([]);
    }
  }, [hiringGoalId]);
  useEffect(() => {
    void load();
    // Emails drafted or sent elsewhere on the page (several people at once,
    // a candidate's own page) show up here without a reload.
    return onMessagesChanged(() => void load());
  }, [load]);
  const transient = people.some((p) => p.message && TRANSIENT.includes(p.message.delivery_state));
  useEffect(() => {
    if (!transient) return;
    const t = setInterval(() => void load(), 5000);
    return () => clearInterval(t);
  }, [transient, load]);

  // An email drafted, discarded or delivered here changes who still needs the recruiter.
  const states = people.map((p) => `${p.application_id}:${p.message?.delivery_state ?? ""}`).join();
  const seen = useRef<string | null>(null);
  useEffect(() => {
    if (seen.current !== null && states && seen.current !== states) announcePeopleChanged();
    if (states) seen.current = states;
  }, [states]);

  if (people.length === 0) return null;

  const untold = people.filter((p) => !p.message);
  // A draft or a failed send has told nobody anything.
  const notTold = people.filter((p) => !p.message || !TOLD.includes(p.message.delivery_state)).length;
  const watched = people.flatMap((p) => (p.message && sending.has(p.message.id) ? [p.message.delivery_state] : []));
  const settled = watched.length > 0 && watched.every((s) => s !== "draft" && !TRANSIENT.includes(s));
  const failed = watched.filter((s) => s !== "sent").length;
  const outcome = settled ? `${watched.length - failed} sent.${failed ? ` ${failed} didn't go out; try again below.` : ""}` : null;
  const undecided = people.filter((p) => p.role_closed).length;
  const title = undecided === 0 ? "Not progressing" : undecided === people.length ? "Open when the role closed" : "Not progressing, or open when the role closed";
  const drafts = people.filter((p) => p.message?.delivery_state === "draft").map((p) => p.message!);
  const approvable = drafts.filter((m) => m.can_approve);
  const editing = approvable.filter((m) => unsaved.has(m.id)).map(recipientWord);

  const run = async (fn: () => Promise<unknown>, done?: string) => {
    setBusy(true);
    setNote(null);
    try {
      await fn();
      if (done) setNote(done);
      setConfirming(false);
      setSelected(new Set());
      await load();
    } catch (err) {
      setNote(err instanceof Error ? err.message : "That didn't work.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section aria-label={undecided > 0 ? "People to tell" : "Rejection emails"} className="hw-disclosure">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        <MailX size={16} aria-hidden="true" />
        <span>
          <span className="hw-disclosure-title">{title}</span>
          {" "}{people.length} · {notTold} not told yet{drafts.length ? ` · ${drafts.length} draft${drafts.length === 1 ? "" : "s"} to review` : ""}
        </span>
        {open ? <ChevronUp size={16} aria-hidden="true" /> : <ChevronDown size={16} aria-hidden="true" />}
      </button>
      {open && (
        <div style={{ marginTop: "12px" }}>
          <p style={{ fontSize: "13px", color: "var(--color-text-secondary)", margin: "0 0 10px" }}>
            {undecided > 0 ? "Closing the role doesn't tell anyone." : "Marking someone not progressing doesn't tell them."} Choose who to tell; I draft a short, respectful email
            without your reasons. You review and approve every email before it is sent.
          </p>
          {untold.length > 0 && (
            <fieldset style={{ border: "none", padding: 0, margin: "0 0 12px" }}>
              <legend style={{ fontSize: "13px", fontWeight: 500, marginBottom: "6px" }}>Not told yet</legend>
              {untold.map((p) => (
                <label key={p.application_id} style={{ display: "flex", gap: "8px", alignItems: "flex-start", fontSize: "13px", padding: "4px 0" }}>
                  <input
                    type="checkbox"
                    disabled={!p.email}
                    checked={selected.has(p.application_id)}
                    onChange={(e) =>
                      setSelected((s) => {
                        const next = new Set(s);
                        if (e.target.checked) next.add(p.application_id);
                        else next.delete(p.application_id);
                        return next;
                      })
                    }
                  />
                  <span>
                    <strong>{p.candidate_name || p.email || "Unnamed candidate"}</strong>{" "}
                    <span style={{ color: "var(--color-text-tertiary)" }}>{p.email || "no email address, can't be told from Recruiter AI"}</span>
                    <br />
                    <span style={{ color: "var(--color-text-secondary)" }}>{p.role_closed ? "No decision was made before the role closed" : `Your reason (internal): ${p.reason}`}</span>
                  </span>
                </label>
              ))}
              <div style={{ display: "flex", gap: "8px", marginTop: "6px", flexWrap: "wrap" }}>
                <button
                  type="button"
                  style={btn(false)}
                  onClick={() => setSelected(new Set(untold.filter((p) => p.email).map((p) => p.application_id)))}
                >
                  Select all with an email
                </button>
                <button
                  type="button"
                  style={btn(true)}
                  disabled={busy || selected.size === 0}
                  onClick={() => run(() => api.draftRejections(hiringGoalId, [...selected]), "Drafted. Review them below.")}
                >
                  Draft {selected.size || ""} {undecided > 0 ? "" : "rejection "}email{selected.size === 1 ? "" : "s"}
                </button>
              </div>
            </fieldset>
          )}

          {approvable.length > 1 && !confirming && (
            <button type="button" style={{ ...btn(true), marginBottom: "10px" }} disabled={busy} onClick={() => setConfirming(true)}>
              Review and approve all {approvable.length}
            </button>
          )}
          {confirming && (
            <div role="group" aria-label="Approve these emails" style={{ ...card, borderColor: "var(--color-border-strong)" }}>
              <div style={{ fontSize: "14px", fontWeight: 500, marginBottom: "6px" }}>
                You are approving {approvable.length} emails, exactly as drafted below:
              </div>
              <ol style={{ margin: "0 0 8px", paddingLeft: "20px", fontSize: "13px" }}>
                {approvable.map((m) => (
                  <li key={m.id}>
                    <strong>{m.candidate_name || "Unnamed candidate"}</strong> &lt;{m.recipient_email}&gt;: “{m.subject}”
                  </li>
                ))}
              </ol>
              <div style={{ fontSize: "12px", color: "var(--color-text-secondary)", marginBottom: "8px" }}>
                Sent emails can&apos;t be recalled. If any message changed since you opened this list, nothing is approved.
              </div>
              {editing.length > 0 && (
                <p role="status" style={{ fontSize: "13px", color: "var(--color-warning)", margin: "0 0 8px" }}>{`Save your changes to ${joinNames(editing)}'s email${editing.length === 1 ? "" : "s"} first.`}</p>
              )}
              <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
                <button
                  type="button"
                  style={btn(true)}
                  disabled={busy || editing.length > 0}
                  onClick={() => {
                    setSending(new Set(approvable.map((m) => m.id)));
                    void run(
                      () =>
                        api.approveMessages(
                          approvable.map((m) => ({ message_id: m.id, recipient_email: m.recipient_email ?? "", content_hash: m.content_hash })),
                        ),
                      `Approved ${approvable.length}. Sending now.`,
                    );
                  }}
                >
                  Send these {approvable.length} emails
                </button>
                <button type="button" style={btn(false)} onClick={() => setConfirming(false)}>Not yet</button>
              </div>
            </div>
          )}

          {people.filter((p) => p.message).map((p) => (
            p.message!.delivery_state === "draft" || p.message!.can_retry || p.message!.can_confirm_delivery ? (
              <MessageCard key={`${p.message!.id}:${p.message!.content_hash}:${p.message!.delivery_state}`} message={p.message!} onChanged={load} onDirty={onDirty} />
            ) : (
              <div key={p.application_id} style={{ fontSize: "13px", padding: "4px 0" }}>
                <strong>{p.candidate_name || p.email || p.message!.recipient_email}</strong>: <span style={{ color: DELIVERY_COPY[p.message!.delivery_state].tone }}>{DELIVERY_COPY[p.message!.delivery_state].label}</span>
              </div>
            )
          ))}
          {note && <div role="status" style={{ fontSize: "13px", color: "var(--color-text-secondary)", marginTop: "8px" }}>{outcome ?? note}</div>}
        </div>
      )}
    </section>
  );
}

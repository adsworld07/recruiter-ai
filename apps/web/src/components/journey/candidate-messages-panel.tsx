"use client";

/**
 * Emails to this candidate (D26): rejection, interview invitations and
 * cancellations, and messages the recruiter writes. Every one is a draft until
 * the recruiter approves its exact text and recipient.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import * as api from "@/lib/api";
import { MessageCard, TRANSIENT, btn } from "./message-card";

export const MESSAGE_REFRESH_MS = 5000;

export function useCandidateMessages(applicationId: string) {
  const [messages, setMessages] = useState<api.CandidateMessageOut[]>([]);
  const [loaded, setLoaded] = useState(false);
  const load = useCallback(async () => {
    try {
      setMessages(await api.listMessages(applicationId));
    } catch {
      setMessages([]);
    } finally {
      setLoaded(true);
    }
  }, [applicationId]);
  useEffect(() => {
    void load();
  }, [load]);
  const transient = messages.some((m) => TRANSIENT.includes(m.delivery_state));
  useEffect(() => {
    if (!transient) return;
    const timer = setInterval(() => void load(), MESSAGE_REFRESH_MS);
    return () => clearInterval(timer);
  }, [transient, load]);
  return { messages, loaded, reload: load };
}

export function CandidateMessagesPanel({ applicationId, hasEmail, onCount, refreshKey = 0, write = 0 }: {
  applicationId: string;
  hasEmail: boolean;
  /** How many emails are listed here, for the section's count. */
  onCount?: (n: number) => void;
  /** Changes when something elsewhere changed these emails (e.g. a corrected address). */
  refreshKey?: number;
  /** Goes up each time "Write an email" is chosen in the bar's menu: the email opens at once. */
  write?: number;
}) {
  const { messages, loaded, reload } = useCandidateMessages(applicationId);
  const firstKey = useRef(refreshKey);
  useEffect(() => {
    if (refreshKey !== firstKey.current) void reload();
  }, [refreshKey, reload]);
  // Whether the recruiter's current decision is "not progressing" (the only
  // case a rejection email can be drafted for).
  const [isNotProgressing, setIsNotProgressing] = useState(false);
  useEffect(() => {
    api
      .listDecisions(applicationId)
      .then((ds) => {
        const current = ds.find((d) => d.is_current);
        setIsNotProgressing(Boolean(current && current.by === "recruiter" && current.action === "reject"));
      })
      .catch(() => setIsNotProgressing(false));
  }, [applicationId, messages.length, refreshKey]);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [showCancelled, setShowCancelled] = useState(false);

  const liveRejection = messages.find((m) => m.kind === "rejection" && m.delivery_state !== "cancelled");
  const visible = messages.filter((m) => showCancelled || m.delivery_state !== "cancelled");
  const cancelledCount = messages.length - messages.filter((m) => m.delivery_state !== "cancelled").length;

  const listed = messages.length - cancelledCount;
  useEffect(() => onCount?.(listed), [listed, onCount]);

  const start = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setNote(null);
    try {
      await fn();
      await reload();
    } catch (err) {
      setNote(err instanceof Error ? err.message : "That didn't work.");
    } finally {
      setBusy(false);
    }
  };

  // One email of the recruiter's own at a time: an unsent one is carried on, not joined by a second.
  const own = messages.find((m) => m.kind === "general" && m.delivery_state === "draft");
  const box = useRef<HTMLElement>(null);
  const writeEmail = async () => {
    if (!own) await start(() => api.draftMessage(applicationId));
    setTimeout(() => {
      const field = box.current?.querySelector<HTMLTextAreaElement>('[aria-label="Email to candidate"] textarea');
      field?.focus({ preventScroll: true });
      field?.scrollIntoView?.({ block: "center" });
    }, 50);
  };
  const asked = useRef(write);
  useEffect(() => {
    if (write === asked.current || !loaded) return;
    asked.current = write;
    if (hasEmail) void writeEmail();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only a new request opens it
  }, [write, loaded]);

  return (
    <section aria-label="Emails to this candidate" ref={box} style={{ marginBottom: "24px" }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "8px", flexWrap: "wrap", marginBottom: "10px" }}>
        <h3 style={{ fontSize: "16px", fontWeight: 500, margin: 0 }}>Emails to this candidate</h3>
        <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
          {isNotProgressing && !liveRejection && (
            <button type="button" style={btn(false)} disabled={busy || !hasEmail} onClick={() => start(() => api.draftRejection(applicationId))}>
              Draft rejection email
            </button>
          )}
          <button type="button" style={btn(false)} disabled={busy || !hasEmail} onClick={() => void writeEmail()}>
            Write an email
          </button>
        </div>
      </div>
      <p style={{ fontSize: "13px", color: "var(--color-text-secondary)", margin: "0 0 12px" }}>
        {hasEmail
          ? "Nothing is sent until you approve the exact message and recipient. Drafts can be edited or discarded."
          : "There is no email address for this candidate, so nothing can be sent from Recruiter AI."}
      </p>
      {loaded && visible.length === 0 && (
        <div style={{ fontSize: "13px", color: "var(--color-text-tertiary)", padding: "12px 0" }}>
          No emails to this candidate yet.
          {isNotProgressing ? " You marked them as not progressing; they have not been told." : ""}
        </div>
      )}
      {visible.map((m) => (
        <MessageCard key={`${m.id}:${m.content_hash}:${m.delivery_state}`} message={m} onChanged={reload} />
      ))}
      {cancelledCount > 0 && (
        <button
          type="button"
          onClick={() => setShowCancelled((v) => !v)}
          style={{ background: "none", border: "none", color: "var(--color-link)", textDecoration: "underline", fontSize: "13px", cursor: "pointer", padding: 0 }}
        >
          {showCancelled ? "Hide" : "Show"} {cancelledCount} cancelled
        </button>
      )}
      {note && (
        <div role="status" style={{ fontSize: "13px", color: "var(--color-danger)", marginTop: "8px" }}>
          {note}
        </div>
      )}
    </section>
  );
}

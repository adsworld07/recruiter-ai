"use client";

/** "We have your application" (B-08). One text, approved once for this role, sent
 * to everyone who applies on its job page. Only the first name is filled in. */

import { useEffect, useState } from "react";
import * as api from "@/lib/api";
import { LiveEmailPreview } from "@/components/email-preview";
import { btn, inputStyle, when } from "@/components/journey/message-card";
import { Modal } from "@/components/ui/modal";

export function AcknowledgementDialog({ hiringGoalId, onClose }: { hiringGoalId: string; onClose: () => void }) {
  const [saved, setSaved] = useState<api.Acknowledgement | null>(null);
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    api.getAcknowledgement(hiringGoalId).then(
      (a) => { if (live) { setSaved(a); setSubject(a.subject); setBody(a.body); } },
      (err) => live && setError(err instanceof Error ? err.message : "Couldn't load this."),
    );
    return () => { live = false; };
  }, [hiringGoalId]);

  const save = async (enabled: boolean) => {
    setBusy(true);
    setError(null);
    try {
      await api.saveAcknowledgement(hiringGoalId, { enabled, subject: subject.trim(), body: body.trim() });
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't save. Try again.");
      setBusy(false);
    }
  };
  const changed = saved && (subject !== saved.subject || body !== saved.body);

  return (
    <Modal title="Reply to everyone who applies" onClose={onClose}>
      <p style={{ fontSize: "14px", color: "var(--color-text-secondary)", margin: "0 0 12px" }}>
        {saved?.enabled
          ? `On. Approved by ${saved.approved_by ?? "your team"}${saved.approved_at ? ` (${when(saved.approved_at)})` : ""}.`
          : "Off. Approve these words once and each person who applies on the job page gets them."}
      </p>
      {saved?.enabled && saved.names_role === false && (
        <p style={{ fontSize: "13px", color: "var(--color-warning)" }}>This email doesn&apos;t mention the role&apos;s current title. Check it still fits.</p>
      )}
      {!saved && !error && <p role="status" style={{ fontSize: "13px" }}>Loading…</p>}
      {saved && (
        <form onSubmit={(e) => { e.preventDefault(); void save(true); }}>
          <label style={{ fontSize: "13px", color: "var(--color-text-secondary)" }}>Subject
            <input value={subject} maxLength={200} onChange={(e) => setSubject(e.target.value)} style={{ ...inputStyle, margin: "3px 0 10px" }} />
          </label>
          <label style={{ fontSize: "13px", color: "var(--color-text-secondary)" }}>Message
            <textarea value={body} rows={9} maxLength={5000} onChange={(e) => setBody(e.target.value)} style={{ ...inputStyle, marginTop: "3px" }} />
          </label>
          <div style={{ fontSize: "12px", fontWeight: 500, color: "var(--color-text-tertiary)", margin: "12px 0 4px" }}>What someone called Asha would read</div>
          <LiveEmailPreview draft={{ kind: "acknowledgement", subject, body: body.replaceAll("[first name]", "Asha") }}>
            <div style={{ fontSize: "13px", whiteSpace: "pre-wrap", background: "var(--color-surface-sunken)", padding: "10px 12px", borderRadius: "var(--radius-md)" }}>
              {body.replaceAll("[first name]", "Asha")}
            </div>
          </LiveEmailPreview>
          {error && <p role="alert" style={{ fontSize: "13px", color: "var(--color-danger)" }}>{error}</p>}
          <div style={{ display: "flex", justifyContent: "flex-end", gap: "8px", marginTop: "16px", flexWrap: "wrap" }}>
            {saved.enabled && <button type="button" style={btn(false, true)} disabled={busy} onClick={() => void save(false)}>Stop sending</button>}
            <button type="submit" style={btn(true)} disabled={busy || !subject.trim() || !body.trim() || (saved.enabled && !changed)}>
              {saved.enabled ? "Approve the new words" : "Approve and send to everyone who applies"}
            </button>
          </div>
        </form>
      )}
      {!saved && error && <p role="alert" style={{ fontSize: "13px", color: "var(--color-danger)" }}>{error}</p>}
    </Modal>
  );
}

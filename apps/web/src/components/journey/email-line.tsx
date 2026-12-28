"use client";

import { useEffect, useRef, useState } from "react";
import * as api from "@/lib/api";
import { btn } from "./message-card";

export const EDIT_EMAIL_EVENT = "recruiter-ai:edit-candidate-email";

/**
 * The candidate's email, with a way to correct it (after a bounce or a typo)
 * or add one the resume didn't have. Saving sends nothing: anything not yet
 * sent goes back to a draft that needs approval for the new address.
 * When their file named nobody (a scan), their name is typed here too.
 */
export function EmailLine({
  applicationId, email, phone, missing, nameMissing = false, onSaved,
}: {
  applicationId: string; email: string | null | undefined; phone?: string | null; missing: string; nameMissing?: boolean;
  onSaved: (note: string) => void | Promise<void>;
}) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);

  const open = () => { setText(email ?? ""); setError(null); setEditing(true); };
  useEffect(() => {
    window.addEventListener(EDIT_EMAIL_EVENT, open);
    return () => window.removeEventListener(EDIT_EMAIL_EVENT, open);
  });
  useEffect(() => { if (editing) input.current?.focus(); }, [editing]);

  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      if (nameMissing && name.trim()) await api.setCandidateName(applicationId, name.trim());
      if (!text.trim()) {
        setEditing(false);
        await onSaved("Saved.");
        return;
      }
      const res = await api.correctCandidateEmail(applicationId, text.trim());
      setEditing(false);
      const n = res.redrafted;
      // "No change" to an address this page didn't show yet means an earlier try got through.
      const same = !res.changed && res.email.toLowerCase() === (email ?? "").toLowerCase();
      await onSaved(same ? "That's the address already on record." : n
        ? `Saved. ${n} unsent ${n === 1 ? "email is" : "emails are"} back as a draft to ${res.email}, waiting for your approval.`
        : `Saved. I'll use ${res.email} from now on.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "That wasn't saved. Try again.");
    } finally {
      setBusy(false);
    }
  };

  const addBoth = email ? "Add name" : "Add name and email";
  const field: React.CSSProperties = {
    display: "block", marginTop: "2px", width: "260px", maxWidth: "100%", padding: "6px 8px", fontSize: "13px",
    border: "1px solid var(--color-border)", borderRadius: "var(--radius-md)", background: "var(--color-surface)",
  };

  if (editing) {
    return (
      <form
        aria-label="Candidate email" onSubmit={(e) => { e.preventDefault(); void save(); }}
        style={{ display: "flex", gap: "8px", flexWrap: "wrap", alignItems: "flex-end", marginTop: "6px" }}
      >
        {nameMissing && (
          <label style={{ fontSize: "13px", color: "var(--color-text-secondary)" }}>
            Name
            <input
              ref={input} value={name} disabled={busy} maxLength={200} autoComplete="off" onChange={(e) => setName(e.target.value)}
              style={field}
            />
          </label>
        )}
        <label style={{ fontSize: "13px", color: "var(--color-text-secondary)" }}>
          Email
          <input
            ref={nameMissing ? undefined : input} type="email" required={!nameMissing} value={text} disabled={busy} maxLength={254}
            onChange={(e) => setText(e.target.value)} placeholder="name@example.com"
            style={field}
          />
        </label>
        <button type="submit" style={btn(true)} disabled={busy || !(text.trim() || (nameMissing && name.trim()))}>{busy ? "Saving…" : "Save"}</button>
        <button type="button" style={btn(false)} disabled={busy} onClick={() => setEditing(false)}>Back</button>
        <p style={{ width: "100%", margin: 0, fontSize: "13px", color: "var(--color-text-secondary)" }}>
          Nothing is sent when you save. Anything not yet sent comes back to you to approve for the new address.
        </p>
        {error && <div role="alert" style={{ width: "100%", fontSize: "13px", color: "var(--color-danger)" }}>{error}</div>}
      </form>
    );
  }
  return (
    <div className="cw-email" style={{ marginTop: "4px" }}>
      {email || missing}
      {" "}
      <button
        type="button" onClick={open} aria-label={nameMissing ? addBoth : email ? "Change email" : "Add email"}
        style={{ background: "none", border: "none", padding: 0, fontSize: "13px", color: "var(--color-link)", textDecoration: "underline", cursor: "pointer" }}
      >
        {nameMissing ? addBoth : email ? "Change" : "Add email"}
      </button>
      {phone && <> · <a href={`tel:${phone}`} style={{ color: "inherit" }}>{phone}</a></>}
    </div>
  );
}

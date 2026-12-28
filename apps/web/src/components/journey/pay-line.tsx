"use client";

/** Current pay, expected pay and notice period, as stated. The recruiter can correct them. Never part of the match. */

import { useState } from "react";
import * as api from "@/lib/api";
import { btn, inputStyle } from "./message-card";

export const PAY_FIELDS: { key: api.PayField; label: string; hint: string }[] = [
  { key: "current_ctc", label: "Current pay", hint: "26 LPA or £62,000" },
  { key: "expected_ctc", label: "Expected pay", hint: "34 LPA or £70,000" },
  { key: "notice_period", label: "Notice period", hint: "60 days" },
];

export function PayLine({ applicationId, pay, onSaved }: { applicationId: string; pay?: api.Pay | null; onSaved: () => void | Promise<void> }) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const held = (key: api.PayField) => pay?.[key]?.text ?? "";

  const save = async () => {
    const changed = Object.fromEntries(
      PAY_FIELDS.filter((f) => text[f.key] !== undefined && text[f.key].trim() !== held(f.key)).map((f) => [f.key, text[f.key].trim()]),
    );
    setBusy(true);
    setError(null);
    try {
      if (Object.keys(changed).length) {
        await api.setPay(applicationId, changed);
        await onSaved();
      }
      setEditing(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "That wasn't saved. Try again.");
    } finally {
      setBusy(false);
    }
  };

  if (editing) {
    return (
      <form
        aria-label="Pay and notice period" onSubmit={(e) => { e.preventDefault(); void save(); }}
        style={{ display: "flex", gap: "8px", flexWrap: "wrap", alignItems: "flex-end", marginTop: "8px" }}
      >
        {PAY_FIELDS.map((f) => (
          <label key={f.key} style={{ fontSize: "13px", color: "var(--color-text-secondary)" }}>
            {f.label}
            <input
              value={text[f.key] ?? held(f.key)} maxLength={80} placeholder={`e.g. ${f.hint}`} disabled={busy}
              onChange={(e) => setText((t) => ({ ...t, [f.key]: e.target.value }))} style={{ ...inputStyle, width: "190px", display: "block", marginTop: "2px" }}
            />
          </label>
        ))}
        <button type="submit" style={btn(true)} disabled={busy}>Save</button>
        <button type="button" style={btn(false)} disabled={busy} onClick={() => setEditing(false)}>Back</button>
        {error && <div role="alert" style={{ width: "100%", fontSize: "13px", color: "var(--color-danger)" }}>{error}</div>}
      </form>
    );
  }
  return (
    <div data-testid="pay-line" style={{ display: "flex", gap: "4px 16px", flexWrap: "wrap", marginTop: "6px", fontSize: "13px", color: "var(--color-text-secondary)" }}>
      {pay?.mentioned && (
        <span title={`${pay.mentioned.source_label}: “${pay.mentioned.quote ?? pay.mentioned.text}”`}>
          Pay: <strong style={{ color: "var(--color-text-primary)", fontWeight: 500 }}>{pay.mentioned.text}</strong>
          {" "}(the resume doesn&apos;t say if this is current or expected)
        </span>
      )}
      {PAY_FIELDS.filter((f) => !pay?.mentioned || f.key === "notice_period").map((f) => {
        const v = pay?.[f.key];
        return (
          <span key={f.key} title={v ? (v.quote ? `${v.source_label}: “${v.quote}”` : v.source_label) : undefined}>
            {f.label}:{" "}
            {v ? <strong style={{ color: "var(--color-text-primary)", fontWeight: 500 }}>{v.text}</strong>
              : <span style={{ color: "var(--color-text-tertiary)" }}>not stated</span>}
          </span>
        );
      })}
      <button
        type="button" aria-label="Edit pay and notice period" onClick={() => { setText({}); setError(null); setEditing(true); }}
        style={{ background: "none", border: "none", padding: 0, fontSize: "13px", color: "var(--color-link)", textDecoration: "underline", cursor: "pointer" }}
      >
        Edit
      </button>
    </div>
  );
}

/** The list's one cell: "£62,000 → £70,000" over "60 days". `unread`: nobody has read the
 * resume yet, so "Not stated" would not be true. */
export function PayCell({ pay, inline = false, unread = false }: { pay?: api.Pay | null; inline?: boolean; unread?: boolean }) {
  const now = pay?.current_ctc?.text;
  const wants = pay?.expected_ctc?.text;
  const notice = pay?.notice_period?.text;
  const says = pay?.mentioned?.text;
  if (!now && !wants && !notice && !says && unread) return null;
  if (!now && !wants && !notice && !says) return <span style={{ color: "var(--color-text-tertiary)" }}>Not stated</span>;
  // On a phone card: the same words on one line that wraps where it must.
  if (inline) {
    const parts = [says && `Says ${says}`, now && `Now ${now}`, wants && `Wants ${wants}`, notice && `Notice: ${notice}`].filter(Boolean);
    return <span>{parts.join(" · ")}</span>;
  }
  return (
    <div style={{ fontSize: "13px", lineHeight: 1.45, whiteSpace: "normal", overflowWrap: "anywhere" }}>
      {says && <div>Says {says}</div>}
      {(now || wants) && <div>{now ? `Now ${now}` : ""}{now && wants ? " · " : ""}{wants ? `Wants ${wants}` : ""}</div>}
      {notice && <div style={{ color: "var(--color-text-secondary)" }}>Notice: {notice}</div>}
    </div>
  );
}

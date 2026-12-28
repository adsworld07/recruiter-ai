"use client";

/**
 * A person's data rights (G-15; D5: India, DPDP Act), for workspace admins.
 * Export downloads everything held about the person; erasure is permanent,
 * stops any unsent email first, and needs the admin to type ERASE.
 */
import { useEffect, useRef, useState } from "react";
import * as api from "@/lib/api";
import { ActionMenu } from "@/components/ui/action-menu";

async function call(path: string, init?: RequestInit): Promise<Response> {
  return fetch(`/api${path}`, {
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    ...init,
  });
}

export function DataRightsPanel({
  candidateId,
  personLabel,
  onErased,
}: {
  candidateId: string;
  personLabel: string;
  onErased?: () => void;
}) {
  const [isAdmin, setIsAdmin] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [typed, setTyped] = useState("");
  const [reference, setReference] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const confirmRef = useRef<HTMLDivElement>(null);

  // It opens low in the side column, with its buttons out of sight.
  useEffect(() => {
    if (confirming) confirmRef.current?.scrollIntoView?.({ block: "center" });
  }, [confirming]);

  useEffect(() => {
    let live = true;
    // Never let this panel break the candidate view: any failure hides it.
    Promise.resolve()
      .then(() => api.me())
      .then((m) => live && setIsAdmin(m?.role === "admin"))
      .catch(() => live && setIsAdmin(false));
    return () => {
      live = false;
    };
  }, []);

  if (!isAdmin) return null;

  const download = async () => {
    setBusy(true);
    setMessage(null);
    try {
      const res = await call(`/v1/candidates/${candidateId}/export`);
      if (!res.ok) throw new Error(`Export failed (${res.status})`);
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `candidate-${candidateId}.json`;
      a.click();
      URL.revokeObjectURL(url);
      setMessage("Downloaded. Send it to the person through a channel you have verified is theirs.");
    } catch (err) {
      setMessage(err instanceof Error ? err.message : "Export failed");
    } finally {
      setBusy(false);
    }
  };

  const erase = async () => {
    setBusy(true);
    setMessage(null);
    try {
      const res = await call(`/v1/candidates/${candidateId}/erase`, {
        method: "POST",
        body: JSON.stringify({ confirm: true, request_reference: reference.trim() || null }),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body?.error?.message || body?.detail || `Erasure failed (${res.status})`);
      setConfirming(false);
      setMessage(
        `Erased. ${body.emails_stopped ? `${body.emails_stopped} unsent email(s) stopped. ` : ""}` +
          "Their resume, answers and identity are gone; the record that a decision was made remains.",
      );
      onErased?.();
    } catch (err) {
      setMessage(err instanceof Error ? err.message : "Erasure failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section aria-label="Data requests" className="rail-section">
      <div className="rail-section-title">Data requests</div>
      <div className="rail-data-row">
        <p className="rail-section-text">For when {personLabel} asks for their data or its deletion.</p>
        {/* On demand: both actions behind one menu, Erase set apart as final. */}
        <ActionMenu
          label="Data requests"
          title="Data requests"
          triggerClassName="btn btn-secondary btn-sm"
          triggerContent={<span>Data requests</span>}
          items={[
            { label: "Download their data", onSelect: () => { if (!busy) void download(); } },
            { label: "Erase their data", danger: true, onSelect: () => { if (busy) return; setConfirming(true); setTyped(""); } },
          ]}
        />
      </div>

      {confirming && (
        <div ref={confirmRef} role="alertdialog" aria-label="Confirm erasure" className="rail-confirm">
          <p>
            This permanently deletes {personLabel}&apos;s resume, answers, quotes and identity in every role, and
            stops any email not yet sent. It cannot be undone.
          </p>
          <label htmlFor="erase-reference">Request reference (optional, e.g. the email asking for deletion)</label>
          <input id="erase-reference" className="form-input" value={reference} onChange={(e) => setReference(e.target.value)} />
          <label htmlFor="erase-confirm">Type ERASE to confirm</label>
          <input id="erase-confirm" className="form-input" value={typed} onChange={(e) => setTyped(e.target.value)} />
          <div style={{ display: "flex", gap: "8px" }}>
            <button type="button" disabled={busy || typed !== "ERASE"} onClick={erase} className="btn btn-danger-solid btn-sm">
              Erase permanently
            </button>
            <button type="button" disabled={busy} onClick={() => setConfirming(false)} className="btn btn-secondary btn-sm">
              Cancel
            </button>
          </div>
        </div>
      )}

      {message && (
        <p role="status" style={{ marginTop: "10px", color: "var(--color-text-secondary)" }}>
          {message}
        </p>
      )}
    </section>
  );
}

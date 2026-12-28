"use client";

/**
 * Give a candidate a resume the Twin can read: someone added without one, a
 * scan with no text, or a self-reported profile to replace. The new file is
 * read through the same pipeline; nothing is sent to the candidate.
 */

import { useId, useRef, useState } from "react";
import { Upload, Loader2 } from "lucide-react";
import * as api from "@/lib/api";

export function ResumeUploadButton({
  applicationId,
  label = "Upload resume",
  onUploaded,
  prominent = false,
}: {
  applicationId: string;
  label?: string;
  onUploaded: () => void;
  prominent?: boolean;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const inputId = useId();

  const upload = async (file: File | undefined) => {
    if (!file) return;
    setBusy(true);
    setMessage(null);
    try {
      const { already_here } = await api.uploadResume(applicationId, file);
      setMessage({ ok: true, text: already_here ? "This is the same file as before, so nothing changed." : "Uploaded. I'm reading it now." });
      onUploaded();
    } catch (err) {
      setMessage({ ok: false, text: err instanceof Error ? err.message : "The upload failed." });
    } finally {
      setBusy(false);
      if (inputRef.current) inputRef.current.value = "";
    }
  };

  return (
    <span style={{ display: "inline-flex", flexDirection: "column", alignItems: prominent ? "center" : "flex-end", gap: "6px" }}>
      <label
        htmlFor={inputId}
        style={{
          display: "inline-flex",
          alignItems: "center",
          gap: "6px",
          padding: prominent ? "8px 16px" : "6px 14px",
          fontSize: "13px",
          fontWeight: 500,
          borderRadius: "var(--radius-md)",
          background: prominent ? "var(--color-accent)" : "var(--color-surface)",
          color: prominent ? "var(--color-accent-foreground)" : "var(--color-text-primary)",
          border: `1px solid ${prominent ? "var(--color-accent)" : "var(--color-border)"}`,
          cursor: busy ? "wait" : "pointer",
        }}
      >
        {busy ? <Loader2 size={14} className="animate-spin" aria-hidden /> : <Upload size={14} aria-hidden />}
        <span>{busy ? "Uploading…" : label}</span>
      </label>
      <input
        id={inputId}
        ref={inputRef}
        type="file"
        accept=".pdf,.docx"
        disabled={busy}
        style={{ position: "absolute", width: 1, height: 1, opacity: 0 }}
        onChange={(e) => void upload(e.target.files?.[0])}
      />
      {message && (
        <span role={message.ok ? "status" : "alert"} style={{ fontSize: "13px", color: message.ok ? "var(--color-success)" : "var(--color-danger)" }}>
          {message.text}
        </span>
      )}
    </span>
  );
}

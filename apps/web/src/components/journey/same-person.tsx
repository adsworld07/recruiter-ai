"use client";

import Link from "next/link";
import { useState } from "react";
import * as api from "@/lib/api";
import { btn } from "./message-card";

/**
 * This person seems to be here twice. Nothing is ever merged: the recruiter opens
 * the other entry, or closes this one, which tells nobody.
 */
export function SamePerson({ applicationId, entries, decided, onChanged }: {
  applicationId: string;
  entries: api.SamePersonEntry[];
  /** The recruiter's standing decision on this entry. */
  decided: string | null;
  onChanged: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const other = entries[0];
  if (!other) return null;
  const closable = other.same_role && other.going_on && (decided === null || decided === "hold");

  const close = async () => {
    setBusy(true);
    setError(null);
    try {
      await api.recordDecision(applicationId, { action: "reject", reason: "Same person as their other entry on this role, which I kept.", missed: [] });
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "That wasn't saved. Try again.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div role="note" style={{ marginTop: "6px", fontSize: "14px", display: "flex", gap: "4px 12px", flexWrap: "wrap", alignItems: "center" }}>
      <span>
        Probably the same person as {other.name ?? "another entry"}: {other.standing} on {other.same_role ? "this role" : other.role_title}, with
        the same {other.matched_on === "email" ? "email address" : "name and phone number"}.
        {entries.length > 1 ? ` ${entries.length - 1} more like this.` : ""}
      </span>
      <Link href={`/goals/${other.hiring_goal_id}?tab=candidates&candidate=${other.application_id}`} className="text-link">Open the other entry</Link>
      {closable && (
        <button type="button" style={btn(false)} disabled={busy} onClick={() => void close()} title="Marks this entry not progressing. Nothing is sent.">
          Close this entry
        </button>
      )}
      {error && <span role="alert" style={{ color: "var(--color-danger)" }}>{error}</span>}
    </div>
  );
}

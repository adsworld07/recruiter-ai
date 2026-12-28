"use client";

/**
 * Closing a role (B-02, F-17): how did it end, and who is left hanging?
 *
 * Closing decides nothing about anyone and contacts nobody. Rejection emails can
 * be drafted from here, but each is still approved by the recruiter.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import * as api from "@/lib/api";
import { announceMessagesChanged, announceRolesChanged } from "@/lib/messages-events";
import { useDialogFocus } from "@/lib/use-dialog-focus";
import { Button } from "@/components/ui/button";

interface Props {
  hiringGoalId: string;
  isOpen: boolean;
  onCancel: () => void;
  onClosed: (goal: api.HiringGoalOut) => void;
  onOpenCandidate: (applicationId: string) => void;
}

export function CloseRoleDialog(props: Props) {
  return props.isOpen ? <OpenDialog {...props} /> : null;
}

const option: React.CSSProperties = { display: "flex", gap: "8px", alignItems: "center", fontSize: "14px", padding: "6px 0" };

function OpenDialog({ hiringGoalId, onCancel, onClosed, onOpenCandidate }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  useDialogFocus(ref, true, onCancel);
  const [check, setCheck] = useState<api.CloseCheck | null>(null);
  const [picked, setPicked] = useState<"filled" | "stopped" | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [drafted, setDrafted] = useState(0);
  const [tellThem, setTellThem] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setCheck(await api.getCloseCheck(hiringGoalId));
      setError(null);
    } catch (err) {
      setCheck(null);
      setError(err instanceof Error ? err.message : "Couldn't check this role. Try again.");
    }
  }, [hiringGoalId]);
  useEffect(() => {
    void load();
  }, [load]);

  const hired = check?.hired ?? [];
  const ends = check?.loose_ends ?? [];
  const outcome = picked ?? (hired.length > 0 ? "filled" : "stopped");
  // An email already drafted, or that didn't send, is waiting under "Not progressing": drafting again would do nothing.
  const written = new Set(ends.find((e) => e.kind === "message_open")?.people.map((p) => p.application_id));
  const toDraft = (ends.find((e) => e.kind === "not_told")?.people ?? []).filter((p) => !written.has(p.application_id));
  const undecided = ends.find((e) => e.kind === "undecided")?.people.length ?? 0;
  const ready = check !== null && !busy && (outcome === "filled" ? hired.length > 0 : reason.trim().length >= 3);

  const close = async () => {
    setBusy(true);
    setError(null);
    try {
      onClosed(await api.closeHiringGoal(hiringGoalId, {
        outcome, reason: reason.trim(), acknowledge_loose_ends: ends.length > 0,
        ...(undecided > 0 ? { draft_role_closed_emails: tellThem } : {}),
      }));
      announceRolesChanged();
    } catch (err) {
      // Someone's situation may have changed since the list was shown.
      await load();
      setError(err instanceof Error ? err.message : "Couldn't close the role. Try again.");
    } finally {
      setBusy(false);
    }
  };

  const draft = async (people: api.NamedPerson[]) => {
    setBusy(true);
    setError(null);
    try {
      await api.draftRejections(hiringGoalId, people.map((p) => p.application_id));
      announceMessagesChanged();
      setDrafted(people.length);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't draft the emails. Try again.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="close-role-title"
      onClick={onCancel}
      style={{ position: "fixed", inset: 0, background: "var(--scrim)", display: "flex", alignItems: "center", justifyContent: "center", zIndex: 1000, padding: "16px" }}
    >
      <div
        ref={ref}
        onClick={(e) => e.stopPropagation()}
        style={{ background: "var(--color-surface)", borderRadius: "var(--radius-lg, 8px)", padding: "24px", maxWidth: "520px", width: "100%", maxHeight: "calc(100dvh - 32px)", overflowY: "auto", boxShadow: "var(--shadow-lg)" }}
      >
        <h2 id="close-role-title" style={{ fontSize: "20px", fontWeight: 500, margin: "0 0 4px" }}>Close this role</h2>
        <p style={{ fontSize: "14px", color: "var(--color-text-secondary)", margin: "0 0 16px" }}>
          The job page stops taking applications. Everyone&apos;s record is kept, and nobody is emailed.
        </p>

        <fieldset disabled={!check || busy} style={{ border: "none", padding: 0, margin: 0 }}>
          <legend style={{ fontSize: "14px", fontWeight: 500, marginBottom: "4px" }}>How did it end?</legend>
          <label style={option}>
            <input type="radio" name="close-outcome" checked={outcome === "filled"} disabled={hired.length === 0} onChange={() => setPicked("filled")} />
            <span>Filled{hired.length > 0 ? ` by ${hired.map((h) => h.name).join(", ")}` : ""}</span>
          </label>
          {check && hired.length === 0 && (
            <p style={{ margin: "0 0 4px 24px", fontSize: "13px", color: "var(--color-text-tertiary)" }}>
              Hired someone? Open them and mark them as hired first.
            </p>
          )}
          <label style={option}>
            <input type="radio" name="close-outcome" checked={outcome === "stopped"} onChange={() => setPicked("stopped")} />
            <span>Stopped without filling it</span>
          </label>
          {outcome === "stopped" && (
            <label style={{ display: "block", fontSize: "13px", color: "var(--color-text-secondary)", margin: "4px 0 0 24px" }}>
              Why did it stop? (only your team sees this)
              <input
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                maxLength={2000}
                placeholder="e.g. Budget moved to next year"
                className="form-control"
                style={{ width: "100%", marginTop: "4px" }}
              />
            </label>
          )}
        </fieldset>

        {ends.length > 0 && (
          <section aria-label="Left open" style={{ marginTop: "16px", padding: "12px 14px", borderRadius: "var(--radius-lg)", border: "1px solid var(--color-warning-border)", background: "var(--color-warning-subtle)" }}>
            <div style={{ fontSize: "14px", fontWeight: 500, marginBottom: "6px" }}>Still open on this role</div>
            {ends.map((end) => (
              <div key={end.kind} style={{ fontSize: "13px", padding: "6px 0" }}>
                <div>{end.label}</div>
                <div style={{ display: "flex", gap: "4px 10px", flexWrap: "wrap", marginTop: "2px" }}>
                  {end.people.slice(0, 8).map((p) => (
                    <button
                      key={p.application_id}
                      type="button"
                      onClick={() => onOpenCandidate(p.application_id)}
                      style={{ background: "none", border: "none", padding: "2px 0", color: "var(--color-link)", textDecoration: "underline", cursor: "pointer", fontSize: "13px" }}
                    >
                      {p.name}
                    </button>
                  ))}
                  {end.people.length > 8 && <span>and {end.people.length - 8} more</span>}
                </div>
                {end.kind === "undecided" && (
                  <label style={{ ...option, alignItems: "flex-start", fontSize: "13px" }}>
                    <input type="checkbox" checked={tellThem} disabled={busy} onChange={(e) => setTellThem(e.target.checked)} />
                    <span>
                      When I close, draft {undecided === 1 ? "an email telling them" : "emails telling them"}{" "}
                      {outcome === "filled" ? "the position is filled" : "the role has closed"}. I approve each one before it is sent.
                    </span>
                  </label>
                )}
                {end.kind === "not_told" && drafted < toDraft.length && (
                  <Button type="button" variant="ghost" disabled={busy} onClick={() => void draft(toDraft)} style={{ marginTop: "6px" }}>
                    Draft their rejection email{toDraft.length === 1 ? "" : "s"}
                  </Button>
                )}
              </div>
            ))}
          </section>
        )}

        {drafted > 0 && (
          <p role="status" style={{ fontSize: "13px", margin: "12px 0 0" }}>
            {drafted === 1 ? "1 email is" : `${drafted} emails are`} drafted and waiting for your approval, under Candidates → Not
            progressing. Nothing has been sent.
          </p>
        )}
        {error && <p role="alert" style={{ fontSize: "13px", color: "var(--color-danger)", margin: "12px 0 0" }}>{error}</p>}

        <div style={{ display: "flex", justifyContent: "flex-end", gap: "12px", marginTop: "20px" }}>
          <Button variant="ghost" onClick={onCancel} disabled={busy}>Keep it open</Button>
          <Button variant="danger" onClick={() => void close()} disabled={!ready}>
            {busy ? "Working…" : ends.length > 0 ? "Close anyway" : "Close role"}
          </Button>
        </div>
      </div>
    </div>
  );
}

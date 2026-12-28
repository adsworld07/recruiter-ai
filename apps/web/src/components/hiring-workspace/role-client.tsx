"use client";

/** Who the role is for, when the workspace hires for someone else, and whether
 * candidates read that name or "our client". */

import { useState } from "react";
import * as api from "@/lib/api";
import { btn, inputStyle } from "@/components/journey/message-card";
import { Modal } from "@/components/ui/modal";

interface Props { goal: api.HiringGoalOut; onChanged: (goal: api.HiringGoalOut) => void }

/** The words that open the client's settings: "Add client", or who it is and whether candidates see the name. */
export const clientLabel = (goal: api.HiringGoalOut) =>
  !goal.client_name ? "Add client" : `Client: ${goal.client_name}${goal.client_named ? "" : ", not named to candidates"}`;

export function RoleClient({ goal, onChanged }: Props) {
  const [open, setOpen] = useState(false);
  const label = clientLabel(goal);
  return (
    <>
      <button type="button" style={{ ...btn(false), fontSize: "13px" }} onClick={() => setOpen(true)}>{label}</button>
      {open && <ClientDialog goal={goal} onClose={() => setOpen(false)} onChanged={(g) => { setOpen(false); onChanged(g); }} />}
    </>
  );
}

export function ClientDialog({ goal, onChanged, onClose }: Props & { onClose: () => void }) {
  const [name, setName] = useState(goal.client_name ?? "");
  const [named, setNamed] = useState(goal.client_named ?? false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const client = name.trim();

  const save = async (value: string | null, show: boolean) => {
    setBusy(true);
    setError(null);
    try {
      onChanged(await api.setRoleClient(goal.id, value, show));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't save the client. Try again.");
      setBusy(false);
    }
  };
  const choice: React.CSSProperties = { display: "flex", gap: "8px", alignItems: "flex-start", fontSize: "14px", padding: "5px 0" };

  return (
    <Modal title="Who is this role for?" onClose={onClose} width={480}>
      <form onSubmit={(e) => { e.preventDefault(); void save(client, named); }}>
        <label style={{ fontSize: "13px", color: "var(--color-text-secondary)" }}>Client
          <input data-autofocus value={name} maxLength={120} onChange={(e) => setName(e.target.value)} placeholder="e.g. PayNest" style={{ ...inputStyle, margin: "3px 0 12px" }} />
        </label>
        <fieldset disabled={!client} style={{ border: "none", padding: 0, margin: 0 }}>
          <legend style={{ fontSize: "13px", fontWeight: 500 }}>What candidates read</legend>
          <label style={choice}>
            <input type="radio" name="client-named" checked={!named} onChange={() => setNamed(false)} />
            <span>Write “our client”. The name stays inside your workspace.</span>
          </label>
          <label style={choice}>
            <input type="radio" name="client-named" checked={named} onChange={() => setNamed(true)} />
            <span>Name the client</span>
          </label>
        </fieldset>
        {/* Always there: a line that appears while typing would push Save away from the click. */}
        <p style={{ fontSize: "13px", background: "var(--color-surface-sunken)", borderRadius: "var(--radius-md)", padding: "10px 12px", margin: "10px 0 0" }}>
          <strong>{`${goal.public_job?.public_title || goal.title} at ${named && client ? client : "our client"}`}</strong>
        </p>
        <p style={{ fontSize: "13px", color: "var(--color-text-tertiary)", margin: "8px 0 0" }}>
          Used on the job page, in the texts you share and in new emails. Emails you already drafted or approved keep their words.
          {named ? " The job description keeps its words too." : " The job description says “our client” too."} Emails still come from your company.
        </p>
        {error && <p role="alert" style={{ fontSize: "13px", color: "var(--color-danger)" }}>{error}</p>}
        <div style={{ display: "flex", justifyContent: "flex-end", gap: "8px", marginTop: "16px", flexWrap: "wrap" }}>
          {goal.client_name && <button type="button" style={btn(false)} disabled={busy} onClick={() => void save(null, false)}>Remove client</button>}
          <button type="submit" style={btn(true)} disabled={busy || !client}>Save</button>
        </div>
      </form>
    </Modal>
  );
}

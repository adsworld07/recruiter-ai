"use client";

/** Who runs this role and gets its emails (B-14). Not asked in a workspace of one. */

import { useEffect, useState } from "react";
import * as api from "@/lib/api";

export function RoleOwner({ goal, onChanged }: { goal: api.HiringGoalOut; onChanged: (goal: api.HiringGoalOut) => void }) {
  const [members, setMembers] = useState<api.OrganizationMemberOut[]>([]);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    api.getOrganization().then((o) => live && setMembers(o.members), () => undefined);
    return () => { live = false; };
  }, []);
  if (members.length < 2) return null;
  const owner = goal.owner ?? null;
  const gone = owner && !members.some((m) => m.user_id === owner.user_id);
  return (
    <label style={{ fontSize: "13px", color: "var(--color-text-secondary)", display: "inline-flex", alignItems: "center", gap: "6px" }}>
      Owner
      <select
        aria-label="Role owner" className="hw-select-input" value={owner?.user_id ?? ""} title="Emails about this role go to its owner"
        onChange={async (e) => {
          setError(null);
          try { onChanged(await api.setRoleOwner(goal.id, e.target.value || null)); } catch (err) { setError(err instanceof Error ? err.message : "Couldn't change the owner."); }
        }}
      >
        <option value="">Everyone</option>
        {gone && <option value={owner.user_id}>{owner.name} (left the workspace)</option>}
        {members.map((m) => <option key={m.user_id} value={m.user_id}>{m.name || m.email}</option>)}
      </select>
      {error && <span role="alert" style={{ color: "var(--color-danger)" }}>{error}</span>}
    </label>
  );
}

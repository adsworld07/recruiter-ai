"use client";

import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input, Select } from "@/components/ui/input";
import { useToast } from "@/components/ui/toast";
import { copyText } from "@/lib/clipboard";
import { ACTION_LABELS, platform, relativeDays, shortDate, type PlatformRole, type SignupInvite } from "@/lib/platform-api";
import { Loadable, Panel } from "./bits";
import { useLoad } from "./use-load";
import styles from "./admin.module.css";

function SignupCodes() {
  const { showToast } = useToast();
  const list = useLoad(() => platform.invites());
  const [email, setEmail] = useState("");
  const [note, setNote] = useState("");
  const [fresh, setFresh] = useState<SignupInvite | null>(null);
  const [busy, setBusy] = useState(false);
  const stateVariant = { active: "info", used: "success", revoked: "default", expired: "warning" } as const;

  return (
    <Panel title="Sign-up codes" hint="A single-use code lets one new customer create a workspace, even while sign-up is closed. Valid 30 days.">
      <form
        className={styles.form}
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          try {
            setFresh(await platform.createInvite({ email: email.trim() || null, note: note.trim() || null }));
            setEmail(""); setNote("");
            list.reload();
          } catch (err) {
            showToast(err instanceof Error ? err.message : "Could not create a code", "error");
          } finally {
            setBusy(false);
          }
        }}
      >
        <label className={styles.field}>Only for this email (optional)
          <Input type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="ceo@partner.example" />
        </label>
        <label className={styles.field}>Note (optional)
          <Input value={note} onChange={(e) => setNote(e.target.value)} placeholder="For: Acme" maxLength={500} />
        </label>
        <div><Button type="submit" disabled={busy}>Create code</Button></div>
      </form>
      {fresh?.code && (
        <div style={{ marginTop: 14 }}>
          <p className={styles.panelHint} style={{ marginBottom: 6 }}>
            Copy it now: it is shown once. They enter it on the sign-up page ({fresh.signup_url}).
          </p>
          <div className={styles.secret}>
            <span>{fresh.code}</span>
            <Button size="small" variant="ghost" onClick={async () => showToast((await copyText(fresh.code!)) ? "Copied" : "Copy it manually", "info")}>Copy</Button>
          </div>
        </div>
      )}
      <Loadable loading={list.loading} error={list.error} retry={list.reload}>
        {(list.data || []).length > 0 && (
          <div className={styles.tableWrap} style={{ marginTop: 16 }}>
            <table className={styles.table}>
              <thead><tr><th>State</th><th>For</th><th>Note</th><th>Created</th><th>Used by</th><th /></tr></thead>
              <tbody>
                {(list.data || []).map((i) => (
                  <tr key={i.id}>
                    <td><Badge variant={stateVariant[i.state]}>{i.state}</Badge></td>
                    <td>{i.email || <span className={styles.muted}>Anyone</span>}</td>
                    <td>{i.note || "—"}</td>
                    <td className={styles.muted}>{shortDate(i.created_at)}</td>
                    <td>{i.used_by_organization_name || "—"}</td>
                    <td>
                      {i.state === "active" && (
                        <Button size="small" variant="ghost" onClick={async () => { await platform.revokeInvite(i.id); list.reload(); }}>Revoke</Button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Loadable>
    </Panel>
  );
}

function StaffPanel({ isOwner, selfId }: { isOwner: boolean; selfId: string }) {
  const { showToast } = useToast();
  const s = useLoad(() => platform.staff());
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<PlatformRole>("operator");
  return (
    <Panel title="Recruiter AI staff" hint="Owners run accounts, money and staff. Operators watch operations and answer reports; they never see money.">
      {isOwner && (
        <form
          className={styles.form}
          style={{ marginBottom: 14 }}
          onSubmit={async (e) => {
            e.preventDefault();
            try {
              await platform.grantStaff(email.trim(), role);
              showToast("Access granted. They see Admin after signing in again.", "success");
              setEmail("");
              s.reload();
            } catch (err) {
              showToast(err instanceof Error ? err.message : "Could not grant access", "error");
            }
          }}
        >
          <label className={styles.field}>Their Recruiter AI account email
            <Input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
          </label>
          <label className={styles.field}>Role
            <Select value={role} onChange={(e) => setRole(e.target.value as PlatformRole)}>
              <option value="operator">Operator</option><option value="owner">Owner</option>
            </Select>
          </label>
          <div><Button type="submit">Grant access</Button></div>
        </form>
      )}
      <Loadable loading={s.loading} error={s.error} retry={s.reload}>
        <table className={styles.table}>
          <thead><tr><th>Person</th><th>Role</th><th /></tr></thead>
          <tbody>
            {(s.data || []).map((p) => (
              <tr key={p.user_id}>
                <td>{p.name || p.email} <span className={styles.muted}>{p.name ? p.email : ""}</span></td>
                <td>{p.platform_role === "owner" ? "Owner" : "Operator"}</td>
                <td>
                  {isOwner && p.user_id !== selfId && (
                    <Button size="small" variant="ghost" onClick={async () => {
                      try { await platform.revokeStaff(p.user_id); s.reload(); } catch (err) { showToast(err instanceof Error ? err.message : "Could not remove", "error"); }
                    }}>Remove</Button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Loadable>
    </Panel>
  );
}

export function AuditTable({ events }: { events: import("@/lib/platform-api").AuditEvent[] }) {
  if (events.length === 0) return <p className={styles.muted}>Nothing yet.</p>;
  return (
    <div className={styles.tableWrap}>
      <table className={styles.table}>
        <thead><tr><th>When</th><th>Who</th><th>What</th><th>Workspace / person</th><th>Why</th></tr></thead>
        <tbody>
          {events.map((ev) => (
            <tr key={ev.id}>
              <td className={styles.muted} title={new Date(ev.created_at).toLocaleString("en-GB")}>{relativeDays(ev.created_at)}</td>
              <td>{ev.actor_email}</td>
              <td>{ACTION_LABELS[ev.action] || ev.action}</td>
              <td>{[ev.organization_name, ev.target_email].filter(Boolean).join(" · ") || "—"}</td>
              <td>{ev.reason || "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function AccessSection({ isOwner, selfId }: { isOwner: boolean; selfId: string }) {
  const a = useLoad(() => platform.audit());
  return (
    <div className={styles.section}>
      {isOwner && <SignupCodes />}
      <StaffPanel isOwner={isOwner} selfId={selfId} />
      <Panel title="Audit log" hint="Every change made from this dashboard or the command line">
        <Loadable loading={a.loading} error={a.error} retry={a.reload}>
          <AuditTable events={a.data || []} />
        </Loadable>
      </Panel>
    </div>
  );
}

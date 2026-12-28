"use client";

import { copyText } from "@/lib/clipboard";
import { useEffect, useState } from "react";
import * as api from "@/lib/api";
import { useToast } from "@/components/ui/toast";
import { useAuth } from "@/lib/auth-context";
import styles from "./settings.module.css";
import { Copy, Loader2, UserPlus, Trash2, KeyRound } from "lucide-react";

export default function OrganizationSection() {
  const { showToast } = useToast();
  const { user } = useAuth();

  const [org, setOrg] = useState<api.OrganizationOut | null>(null);
  const [name, setName] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // G-16 team management (admins only)
  const [invitations, setInvitations] = useState<api.TeamInvitation[]>([]);
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState<api.TeamRole>("recruiter");
  const [inviting, setInviting] = useState(false);
  // A link the admin shares themselves: an invitation or a password reset.
  const [newLink, setNewLink] = useState<{ email: string; url: string; kind: "invite" | "reset" } | null>(null);
  const isAdmin = org?.current_user_role === "admin";

  useEffect(() => {
    let mounted = true;
    async function load() {
      try {
        setLoading(true);
        setError(null);
        const data = await api.getOrganization();
        if (mounted) {
          setOrg(data);
          setName(data.name || "");
        }
        if (mounted && data.current_user_role === "admin") {
          setInvitations(await api.listInvitations());
        }
      } catch (err: unknown) {
        if (mounted) {
          const msg = err instanceof Error ? err.message : "Failed to load workspace settings";
          setError(msg);
        }
      } finally {
        if (mounted) setLoading(false);
      }
    }
    load();
    return () => {
      mounted = false;
    };
  }, []);

  const handleCopyId = async () => {
    if (!org) return;
    if (!(await copyText(org.id))) {
      showToast("Could not copy. Select the ID and copy it manually.", "error");
      return;
    }
    setCopied(true);
    showToast("Workspace ID copied to clipboard", "info");
    setTimeout(() => setCopied(false), 2000);
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleanName = name.trim();
    if (!cleanName) {
      setError("Workspace name cannot be empty");
      return;
    }

    try {
      setSaving(true);
      setError(null);
      const updated = await api.updateOrganization({ name: cleanName });
      setOrg(updated);
      setName(updated.name);
      showToast("Workspace name updated successfully", "success");
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : "Failed to update workspace name";
      setError(msg);
      showToast(msg, "error");
    } finally {
      setSaving(false);
    }
  };

  const isChanged = org && name.trim() !== org.name;

  const reloadTeam = async () => {
    const data = await api.getOrganization();
    setOrg(data);
    if (data.current_user_role === "admin") setInvitations(await api.listInvitations());
  };

  const teamAction = async (action: () => Promise<unknown>, success: string) => {
    try {
      setError(null);
      await action();
      await reloadTeam();
      showToast(success, "success");
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : "That change could not be made";
      setError(msg);
      showToast(msg, "error");
    }
  };

  const handleInvite = async (e: React.FormEvent) => {
    e.preventDefault();
    const email = inviteEmail.trim();
    if (!email) return;
    try {
      setInviting(true);
      setError(null);
      const created = await api.createInvitation({ email, role: inviteRole });
      if (created.invite_url) setNewLink({ email: created.email, url: created.invite_url, kind: "invite" });
      setInviteEmail("");
      setInvitations(await api.listInvitations());
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : "Could not create the invitation";
      setError(msg);
      showToast(msg, "error");
    } finally {
      setInviting(false);
    }
  };

  if (loading) {
    return (
      <div className={styles.panel} style={{ textAlign: "center", padding: "48px" }}>
        <Loader2 size={24} className={styles.navIcon} style={{ animation: "spin 1s linear infinite" }} />
        <p style={{ marginTop: "12px", color: "var(--color-text-secondary)" }}>Loading workspace details...</p>
      </div>
    );
  }

  return (
    <div>
      <div className={styles.panel}>
        <div className={styles.panelHeader}>
          <h2 className={styles.panelTitle}>Workspace</h2>
          <p className={styles.panelDescription}>
            {org
              ? `Created ${new Date(org.created_at).toLocaleDateString(undefined, { dateStyle: "medium" })} · ${org.members.length} ${org.members.length === 1 ? "member" : "members"}`
              : "Your company's name and team."}
            {org && (
              <>
                {" · "}
                <button type="button" onClick={handleCopyId} className={styles.inlineLink} title={org.id}>
                  {copied ? "Workspace ID copied" : "Copy workspace ID"}
                </button>
              </>
            )}
          </p>
        </div>

        {error && (
          <div className={`${styles.alert} ${styles.alertError}`} role="alert">
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={handleSave}>
          <div className={styles.formGroup}>
            <label htmlFor="org-name" className={styles.label}>
              Company name
              <span className={styles.labelHint}>Shown on job pages and in emails to candidates</span>
            </label>
            <input
              id="org-name"
              type="text"
              className={styles.input}
              value={name}
              onChange={(e) => {
                setName(e.target.value);
                if (error) setError(null);
              }}
              placeholder="Organization / Company name"
              disabled={saving || !isAdmin}
              maxLength={200}
              required
            />
          </div>

          {/* Appears only once something has changed. */}
          {(isChanged || saving) && (
            <div className={styles.formActions}>
              <button
                type="button"
                className={styles.buttonGhost}
                onClick={() => {
                  if (org) setName(org.name);
                  setError(null);
                }}
                disabled={!isChanged || saving}
              >
                Reset
              </button>
              <button
                type="submit"
                className={styles.buttonPrimary}
                disabled={!isChanged || saving || !name.trim()}
              >
                {saving ? (
                  <>
                    <Loader2 size={16} style={{ animation: "spin 1s linear infinite" }} />
                    Saving…
                  </>
                ) : (
                  <>
                    Save
                  </>
                )}
              </button>
            </div>
          )}
        </form>
      </div>

      {/* Team Directory Panel */}
      <div className={styles.panel}>
        <div className={styles.panelHeader}>
          <h3 className={styles.panelTitle}>Team</h3>
          <p className={styles.panelDescription}>
            Everyone on the team sees the same roles and candidates. Admins also manage the team and
            workspace settings.
          </p>
        </div>

        {isAdmin && (
          <form onSubmit={handleInvite} style={{ display: "flex", gap: "8px", flexWrap: "wrap", marginBottom: "16px" }}>
            <input
              aria-label="Teammate email"
              type="email"
              className={styles.input}
              style={{ flex: "1 1 220px" }}
              placeholder="teammate@company.example"
              value={inviteEmail}
              onChange={(e) => setInviteEmail(e.target.value)}
              required
            />
            <select
              aria-label="Role"
              className={styles.input}
              style={{ flex: "0 0 140px" }}
              value={inviteRole}
              onChange={(e) => setInviteRole(e.target.value as api.TeamRole)}
            >
              <option value="recruiter">Recruiter</option>
              <option value="admin">Admin</option>
            </select>
            <button type="submit" className={styles.buttonPrimary} disabled={inviting || !inviteEmail.trim()}>
              <UserPlus size={16} /> {inviting ? "Creating link…" : "Invite"}
            </button>
          </form>
        )}

        {newLink && (
          <div className={`${styles.alert}`} role="status" style={{ display: "block", marginBottom: "16px" }}>
            <p style={{ margin: 0, fontWeight: 500 }}>
              {newLink.kind === "invite" ? "Invitation link" : "Password reset link"} for {newLink.email}
            </p>
            <p style={{ margin: "4px 0 8px", fontSize: "13px", color: "var(--color-text-secondary)" }}>
              Send this link to them yourself. It works once, expires in{" "}
              {newLink.kind === "invite" ? "7 days" : "24 hours"}, and is not shown again.
              {newLink.kind === "reset" && " Setting the password signs them out everywhere."}
            </p>
            <div style={{ display: "flex", gap: "8px", alignItems: "center" }}>
              <code style={{ fontSize: "12px", wordBreak: "break-all", flex: 1 }}>{newLink.url}</code>
              <button
                type="button"
                className={styles.buttonGhost}
                onClick={async () => {
                  showToast(
                    (await copyText(newLink.url))
                      ? "Link copied"
                      : "Could not copy. Select the link and copy it manually.",
                    "info",
                  );
                }}
              >
                <Copy size={14} /> Copy
              </button>
            </div>
          </div>
        )}

        {org && org.members.length > 0 ? (
          <div className={styles.tableContainer} tabIndex={0} role="group" aria-label="Team members">
            <table className={styles.table}>
              <thead>
                <tr>
                  <th>Member</th>
                  <th>Email</th>
                  <th>Role</th>
                  <th>Joined</th>
                  {isAdmin && <th><span className="sr-only">Actions</span></th>}
                </tr>
              </thead>
              <tbody>
                {org.members.map((member) => {
                  // Your own row: no role switch or removal (your password is under Security).
                  const isYou = !!user && member.user_id === user.user_id;
                  const roleLabel = member.role === "admin" ? "Admin" : "Recruiter";
                  return (
                  <tr key={member.user_id}>
                    <td style={{ fontWeight: 500 }}>
                      {member.name || member.email}
                      {isYou && <span style={{ fontWeight: 400, color: "var(--color-text-tertiary)" }}> (you)</span>}
                    </td>
                    <td style={{ color: "var(--color-text-secondary)" }}>
                      {member.email}
                    </td>
                    <td>
                      {isAdmin && !isYou ? (
                        <select
                          aria-label={`Role for ${member.email}`}
                          className={styles.input}
                          style={{ padding: "2px 6px", height: "28px", fontSize: "13px" }}
                          value={member.role}
                          onChange={(e) =>
                            teamAction(
                              () => api.changeMemberRole(member.user_id, e.target.value as api.TeamRole),
                              "Role updated"
                            )
                          }
                        >
                          <option value="recruiter">Recruiter</option>
                          <option value="admin">Admin</option>
                        </select>
                      ) : (
                        <span style={{ color: "var(--color-text-secondary)" }}>{roleLabel}</span>
                      )}
                    </td>
                    <td style={{ color: "var(--color-text-secondary)", fontSize: "13px" }}>
                      {new Date(member.joined_at).toLocaleDateString(undefined, { dateStyle: "medium" })}
                    </td>
                    {isAdmin && (isYou ? <td /> : (
                      <td style={{ whiteSpace: "nowrap" }}>
                        <button
                          type="button"
                          className={styles.buttonGhost}
                          aria-label={`Create a password reset link for ${member.email}`}
                          title="Password reset link"
                          onClick={async () => {
                            try {
                              setError(null);
                              const res = await api.issuePasswordReset(member.user_id);
                              setNewLink({ email: member.email, url: res.reset_url, kind: "reset" });
                            } catch (err: unknown) {
                              const msg = err instanceof Error ? err.message : "Could not create a reset link";
                              setError(msg);
                              showToast(msg, "error");
                            }
                          }}
                        >
                          <KeyRound size={14} />
                        </button>
                        <button
                          type="button"
                          className={styles.buttonGhost}
                          aria-label={`Remove ${member.email}`}
                          onClick={() => {
                            if (window.confirm(`Remove ${member.email} from this workspace? Their access ends immediately.`)) {
                              teamAction(() => api.removeMember(member.user_id), "Member removed");
                            }
                          }}
                        >
                          <Trash2 size={14} />
                        </button>
                      </td>
                    ))}
                  </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <p style={{ color: "var(--color-text-secondary)", fontSize: "14px" }}>No team members listed.</p>
        )}

        {isAdmin && invitations.length > 0 && (
          <div style={{ marginTop: "16px" }}>
            <h4 className={styles.panelTitle}>Pending invitations</h4>
            <ul style={{ listStyle: "none", padding: 0, margin: "8px 0 0" }}>
              {invitations.map((inv) => (
                <li key={inv.id} style={{ display: "flex", alignItems: "center", gap: "8px", padding: "6px 0" }}>
                  <span style={{ flex: 1, minWidth: 0, overflowWrap: "anywhere" }}>
                    {inv.email} · {inv.role}
                    <span style={{ color: "var(--color-text-secondary)", fontSize: "13px" }}>
                      {" "}
                      · {inv.expired ? "expired" : `expires ${new Date(inv.expires_at).toLocaleDateString(undefined, { dateStyle: "medium" })}`}
                    </span>
                  </span>
                  <button
                    type="button"
                    className={styles.buttonGhost}
                    onClick={() => teamAction(() => api.revokeInvitation(inv.id), "Invitation revoked")}
                  >
                    Revoke
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </div>
  );
}

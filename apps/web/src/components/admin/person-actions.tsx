"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { useToast } from "@/components/ui/toast";
import { copyText } from "@/lib/clipboard";
import { platform } from "@/lib/platform-api";
import { ReasonDialog } from "./reason-dialog";
import styles from "./admin.module.css";

type Action = "suspend" | "reactivate" | "reset" | "admin";

/** Owner controls on one account: pause, reactivate, reset link, and (in a workspace) make admin. */
export function PersonActions({
  person,
  organizationId,
  selfId,
  onChanged,
}: {
  person: { user_id: string; email: string; suspended_at: string | null; platform_role: string | null; role?: string | null };
  organizationId?: string;
  selfId: string;
  onChanged: () => void;
}) {
  const { showToast } = useToast();
  const [action, setAction] = useState<Action | null>(null);
  const [link, setLink] = useState<string | null>(null);
  const isSelf = person.user_id === selfId;

  const copy: Record<Action, { title: string; description: string; label: string; danger?: boolean }> = {
    suspend: {
      title: `Pause ${person.email}?`,
      description: "They are signed out everywhere now and cannot sign in until you reactivate them. Nothing is deleted.",
      label: "Pause account",
      danger: true,
    },
    reactivate: { title: `Reactivate ${person.email}?`, description: "They can sign in again straight away.", label: "Reactivate" },
    reset: {
      title: `Reset link for ${person.email}`,
      description: "A single-use link to set a new password, valid 24 hours. You send it to them yourself; it signs them out everywhere when used.",
      label: "Create link",
    },
    admin: {
      title: `Make ${person.email} an admin?`,
      description: "For a workspace that lost its only admin. Do this on the customer's written request and put its reference below.",
      label: "Make admin",
    },
  };

  const run = async (reason: string) => {
    if (!action) return;
    try {
      if (action === "suspend") await platform.suspendPerson(person.user_id, reason);
      if (action === "reactivate") await platform.reactivatePerson(person.user_id, reason);
      if (action === "admin" && organizationId) await platform.makeAdmin(organizationId, person.user_id, reason);
      if (action === "reset") setLink((await platform.resetLink(person.user_id, reason)).url);
      if (action !== "reset") showToast("Done", "success");
      setAction(null);
      onChanged();
    } catch (err) {
      showToast(err instanceof Error ? err.message : "Could not do that", "error");
    }
  };

  return (
    <>
      <div className={styles.actions}>
        {!isSelf && !person.suspended_at && person.platform_role !== "owner" && (
          <Button size="small" variant="ghost" onClick={() => setAction("suspend")}>Pause</Button>
        )}
        {person.suspended_at && <Button size="small" variant="ghost" onClick={() => setAction("reactivate")}>Reactivate</Button>}
        <Button size="small" variant="ghost" onClick={() => setAction("reset")}>Reset link</Button>
        {organizationId && person.role && person.role !== "admin" && (
          <Button size="small" variant="ghost" onClick={() => setAction("admin")}>Make admin</Button>
        )}
      </div>
      {link && (
        <div className={styles.secret} style={{ marginTop: 8, fontSize: "var(--size-xs)" }}>
          <span>{link}</span>
          <span className={styles.actions}>
            <Button size="small" variant="ghost" onClick={async () => showToast((await copyText(link)) ? "Copied" : "Copy it manually", "info")}>Copy</Button>
            <Button size="small" variant="ghost" onClick={() => setLink(null)}>Hide</Button>
          </span>
        </div>
      )}
      <ReasonDialog
        open={!!action}
        title={action ? copy[action].title : ""}
        description={action ? copy[action].description : ""}
        confirmLabel={action ? copy[action].label : ""}
        danger={action ? copy[action].danger : false}
        onCancel={() => setAction(null)}
        onConfirm={run}
      />
    </>
  );
}

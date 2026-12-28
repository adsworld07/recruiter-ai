"use client";

/**
 * D31: connect the workspace's own Greenhouse (Harvest V3, OAuth client
 * credentials). Recruiter AI checks the credentials before saving them, keeps them
 * encrypted, and never shows them again. Read-only: nothing is written back.
 */

import { useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import * as sapi from "@/lib/sourcing-api";
import { useToast } from "@/components/ui/toast";
import styles from "./settings.module.css";
import { BrandLabel } from "@/components/ui/brand-logo";

export function GreenhousePanel() {
  const { showToast } = useToast();
  const [status, setStatus] = useState<sapi.GreenhouseStatus | null>(null);
  const [clientId, setClientId] = useState("");
  const [secret, setSecret] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    sapi.getGreenhouse().then(setStatus).catch(() => setStatus(null));
  }, []);

  const connect = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      setStatus(await sapi.connectGreenhouse(clientId.trim(), secret.trim()));
      setClientId("");
      setSecret("");
      showToast("Greenhouse connected", "success");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Greenhouse could not be connected.");
    } finally {
      setBusy(false);
    }
  };

  const disconnect = async () => {
    setBusy(true);
    try {
      setStatus(await sapi.disconnectGreenhouse());
      showToast("Greenhouse disconnected", "info");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className={styles.panel}>
      <div className={styles.panelHeader}>
        <h2 className={styles.panelTitle}>
          <BrandLabel brand="greenhouse" size={20} />
        </h2>
        <p className={styles.panelDescription}>
          Bring a Greenhouse job&apos;s active candidates, with their resumes, into a Recruiter AI role. Recruiter AI only reads:
          it never changes anything in Greenhouse and contacts no one.
        </p>
      </div>
      {!status ? (
        <Loader2 size={18} style={{ animation: "spin 1s linear infinite" }} aria-label="Loading" />
      ) : status.connected ? (
        <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
          <p style={{ margin: 0, fontSize: "13px" }}>
            <span className={`${styles.badge} ${styles.badgeSuccess}`}>Connected</span> Client ID ending{" "}
            <code>{status.client_id_hint}</code>
            {status.last_used_at ? ` · last used ${new Date(status.last_used_at).toLocaleDateString(undefined, { day: "numeric", month: "short" })}` : ""}
          </p>
          {status.last_error && (
            <div className={`${styles.alert} ${styles.alertError}`} role="alert">
              <span>Last attempt: {status.last_error}</span>
            </div>
          )}
          <p style={{ margin: 0, fontSize: "13px", color: "var(--color-text-secondary)" }}>
            To import: open a role → Add candidates → Greenhouse.
          </p>
          {status.can_manage && (
            <div>
              <button type="button" className={styles.buttonGhost} disabled={busy} onClick={disconnect}>
                Disconnect
              </button>
            </div>
          )}
        </div>
      ) : status.can_manage ? (
        <form onSubmit={connect} style={{ display: "flex", flexDirection: "column", gap: "8px", maxWidth: "460px" }}>
          <ol style={{ margin: "0 0 4px", paddingLeft: "18px", fontSize: "13px", color: "var(--color-text-secondary)", lineHeight: 1.5 }}>
            <li>In Greenhouse, a Site Admin opens Configure → Dev Center → API Credentials.</li>
            <li>Create new API credentials and choose <strong>Harvest V3 (OAuth)</strong>.</li>
            <li>Allow listing jobs, applications, candidates and attachments.</li>
            <li>Paste the Client ID and Client Secret here.</li>
          </ol>
          <label style={{ fontSize: "13px", fontWeight: 500 }}>
            Client ID
            <input className={styles.input} value={clientId} onChange={(e) => setClientId(e.target.value)} autoComplete="off" required />
          </label>
          <label style={{ fontSize: "13px", fontWeight: 500 }}>
            Client Secret
            <input className={styles.input} type="password" value={secret} onChange={(e) => setSecret(e.target.value)} autoComplete="off" required />
          </label>
          {error && (
            <div className={`${styles.alert} ${styles.alertError}`} role="alert">
              <span>{error}</span>
            </div>
          )}
          <div>
            <button type="submit" className={styles.buttonGhost} disabled={busy || !clientId.trim() || !secret.trim()}>
              {busy ? "Checking…" : "Connect Greenhouse"}
            </button>
          </div>
        </form>
      ) : (
        <p style={{ margin: 0, fontSize: "13px", color: "var(--color-text-tertiary)" }}>
          Not connected. A workspace admin can connect it here.
        </p>
      )}
    </div>
  );
}

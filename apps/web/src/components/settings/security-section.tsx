"use client";

import { useEffect, useState } from "react";
import * as api from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { useToast } from "@/components/ui/toast";
import styles from "./settings.module.css";
import { LogOut, Loader2, AlertCircle } from "lucide-react";
import { useRouter } from "next/navigation";

export default function SecuritySection() {
  const { logout } = useAuth();
  const { showToast } = useToast();
  const router = useRouter();

  const [sessionInfo, setSessionInfo] = useState<api.SessionInfoOut | null>(null);
  const [sessionLoading, setSessionLoading] = useState(true);

  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [savingPassword, setSavingPassword] = useState(false);
  const [passwordError, setPasswordError] = useState<string | null>(null);

  useEffect(() => {
    let mounted = true;
    async function loadSession() {
      try {
        setSessionLoading(true);
        const data = await api.getSessionInfo();
        if (mounted) setSessionInfo(data);
      } catch {
        // Handled silently
      } finally {
        if (mounted) setSessionLoading(false);
      }
    }
    loadSession();
    return () => {
      mounted = false;
    };
  }, []);

  const handlePasswordSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setPasswordError(null);

    if (!currentPassword) {
      setPasswordError("Please enter your current password");
      return;
    }

    if (newPassword.length < 8) {
      setPasswordError("New password must be at least 8 characters long");
      return;
    }

    if (newPassword !== confirmPassword) {
      setPasswordError("New password and confirmation do not match");
      return;
    }

    if (currentPassword === newPassword) {
      setPasswordError("New password cannot be the same as your current password");
      return;
    }

    try {
      setSavingPassword(true);
      const res = await api.changePassword({
        current_password: currentPassword,
        new_password: newPassword,
      });
      showToast(res.message || "Password updated successfully", "success");
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : "Failed to update password";
      setPasswordError(msg);
      showToast(msg, "error");
    } finally {
      setSavingPassword(false);
    }
  };

  const handleLogout = async () => {
    try {
      await logout();
      router.push("/login");
    } catch {
      router.push("/login");
    }
  };

  return (
    <div>
      {/* Change Password Panel */}
      <div className={styles.panel}>
        <div className={styles.panelHeader}>
          <h2 className={styles.panelTitle}>Password</h2>
          <p className={styles.panelDescription}>
            Changing it signs you out on every other device.
          </p>
        </div>

        {passwordError && (
          <div className={`${styles.alert} ${styles.alertError}`} role="alert">
            <AlertCircle size={16} style={{ flexShrink: 0, marginTop: "2px" }} />
            <span>{passwordError}</span>
          </div>
        )}

        <form onSubmit={handlePasswordSubmit}>
          <div className={styles.formGroup}>
            <label htmlFor="current-password" className={styles.label}>
              Current password
            </label>
            <input
              id="current-password"
              type="password"
              className={styles.input}
              value={currentPassword}
              onChange={(e) => {
                setCurrentPassword(e.target.value);
                if (passwordError) setPasswordError(null);
              }}
                            disabled={savingPassword}
              required
            />
          </div>

          <div className={styles.formGroup}>
            <label htmlFor="new-password" className={styles.label}>
              New password
              <span className={styles.labelHint}>At least 8 characters</span>
            </label>
            <input
              id="new-password"
              type="password"
              className={styles.input}
              value={newPassword}
              onChange={(e) => {
                setNewPassword(e.target.value);
                if (passwordError) setPasswordError(null);
              }}
                            disabled={savingPassword}
              minLength={8}
              required
            />
          </div>

          <div className={styles.formGroup}>
            <label htmlFor="confirm-password" className={styles.label}>
              Confirm new password
            </label>
            <input
              id="confirm-password"
              type="password"
              className={styles.input}
              value={confirmPassword}
              onChange={(e) => {
                setConfirmPassword(e.target.value);
                if (passwordError) setPasswordError(null);
              }}
                            disabled={savingPassword}
              minLength={8}
              required
            />
          </div>

          <div className={styles.formActions}>
            <button
              type="submit"
              className={styles.buttonPrimary}
              disabled={savingPassword || !currentPassword || !newPassword || !confirmPassword}
            >
              {savingPassword ? (
                <>
                  <Loader2 size={16} style={{ animation: "spin 1s linear infinite" }} />
                  Updating…
                </>
              ) : (
                "Update password"
              )}
            </button>
          </div>
        </form>
      </div>

      {/* This browser's session */}
      <div className={styles.panel}>
        <div className={styles.sessionRow}>
          <div>
            <h2 className={styles.panelTitle}>This browser</h2>
            <p className={styles.panelDescription}>
              {sessionLoading
                ? "Checking your session…"
                : sessionInfo
                ? `You're signed in until ${new Date(sessionInfo.expires_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}.`
                : "You're signed in."}
            </p>
          </div>
          <button type="button" onClick={handleLogout} className={styles.buttonGhost}>
            <LogOut size={15} aria-hidden="true" />
            Sign out
          </button>
        </div>
      </div>
    </div>
  );
}

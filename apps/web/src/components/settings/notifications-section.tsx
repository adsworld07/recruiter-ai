"use client";

import { useEffect, useState } from "react";
import * as api from "@/lib/api";
import { useToast } from "@/components/ui/toast";
import styles from "./settings.module.css";
import { Loader2 } from "lucide-react";

/** The summary goes out at 03:30 UTC on Mondays (worker.py); said in the reader's own time, wherever they are. */
const SUMMARY_TIME = new Date(Date.UTC(2027, 0, 4, 3, 30)).toLocaleString(undefined, { weekday: "long", hour: "2-digit", minute: "2-digit" });

export default function NotificationsSection() {
  const { showToast } = useToast();

  const [prefs, setPrefs] = useState<api.NotificationPreferences>({
    email_candidate_applied: true,
    email_promising_candidate: true,
    email_attention_required: true,
    email_weekly_summary: false,
  });
  const [initialPrefs, setInitialPrefs] = useState<api.NotificationPreferences | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let mounted = true;
    async function load() {
      try {
        setLoading(true);
        setError(null);
        const data = await api.getNotificationPreferences();
        if (mounted) {
          setPrefs(data);
          setInitialPrefs(data);
        }
      } catch (err: unknown) {
        if (mounted) {
          const msg = err instanceof Error ? err.message : "Failed to load notification preferences";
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

  const handleToggle = (key: keyof api.NotificationPreferences) => {
    setPrefs((prev) => ({
      ...prev,
      [key]: !prev[key],
    }));
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      setSaving(true);
      setError(null);
      const updated = await api.updateNotificationPreferences(prefs);
      setPrefs(updated);
      setInitialPrefs(updated);
      showToast("Notification preferences updated successfully", "success");
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : "Failed to update notification preferences";
      setError(msg);
      showToast(msg, "error");
    } finally {
      setSaving(false);
    }
  };

  const isChanged =
    initialPrefs &&
    (prefs.email_candidate_applied !== initialPrefs.email_candidate_applied ||
      prefs.email_promising_candidate !== initialPrefs.email_promising_candidate ||
      prefs.email_attention_required !== initialPrefs.email_attention_required ||
      prefs.email_weekly_summary !== initialPrefs.email_weekly_summary);

  if (loading) {
    return (
      <div className={styles.panel} style={{ textAlign: "center", padding: "48px" }}>
        <Loader2 size={24} className={styles.navIcon} style={{ animation: "spin 1s linear infinite" }} />
        <p style={{ marginTop: "12px", color: "var(--color-text-secondary)" }}>Loading notification settings...</p>
      </div>
    );
  }

  return (
    <div className={styles.panel}>
      <div className={styles.panelHeader}>
        <h2 className={styles.panelTitle}>Email</h2>
        <p className={styles.panelDescription}>
          Emails about your workspace, sent to you only. New activity arrives in one email at most once an hour, and only when something happened.
        </p>
      </div>

      {error && (
        <div className={`${styles.alert} ${styles.alertError}`} role="alert">
          <span>{error}</span>
        </div>
      )}

      <form onSubmit={handleSave}>
        <div>
          {/* Item 1 */}
          <div className={styles.toggleItem}>
            <div className={styles.toggleContent}>
              <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                <span className={styles.toggleLabel}>New applications</span>
              </div>
              <p className={styles.toggleDescription}>
                People who applied through a role&apos;s public job page.
              </p>
            </div>
            <button
              type="button"
              role="switch"
              aria-checked={prefs.email_candidate_applied}
              className={`${styles.toggleSwitch} ${prefs.email_candidate_applied ? styles.toggleSwitchActive : ""}`}
              onClick={() => handleToggle("email_candidate_applied")}
              disabled={saving}
              aria-label="New candidate applications"
            >
              <div className={styles.toggleKnob} />
            </button>
          </div>

          {/* Item 2 */}
          <div className={styles.toggleItem}>
            <div className={styles.toggleContent}>
              <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                <span className={styles.toggleLabel}>Strong matches</span>
              </div>
              <p className={styles.toggleDescription}>
                People I read as a strong match: every must-have is shown in their resume. You still decide.
              </p>
            </div>
            <button
              type="button"
              role="switch"
              aria-checked={prefs.email_promising_candidate}
              className={`${styles.toggleSwitch} ${prefs.email_promising_candidate ? styles.toggleSwitchActive : ""}`}
              onClick={() => handleToggle("email_promising_candidate")}
              disabled={saving}
              aria-label="High-promise candidate matches"
            >
              <div className={styles.toggleKnob} />
            </button>
          </div>

          {/* Item 3 */}
          <div className={styles.toggleItem}>
            <div className={styles.toggleContent}>
              <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                <span className={styles.toggleLabel}>Things that need you</span>
              </div>
              <p className={styles.toggleDescription}>
                A client&apos;s answer, a candidate who can&apos;t make the times you offered, a screening question to approve, or a resume I couldn&apos;t read.
              </p>
            </div>
            <button
              type="button"
              role="switch"
              aria-checked={prefs.email_attention_required}
              className={`${styles.toggleSwitch} ${prefs.email_attention_required ? styles.toggleSwitchActive : ""}`}
              onClick={() => handleToggle("email_attention_required")}
              disabled={saving}
              aria-label="Twin attention required"
            >
              <div className={styles.toggleKnob} />
            </button>
          </div>

          {/* Item 4 */}
          <div className={styles.toggleItem}>
            <div className={styles.toggleContent}>
              <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                <span className={styles.toggleLabel}>Weekly summary</span>
              </div>
              <p className={styles.toggleDescription}>
                Every {SUMMARY_TIME}, your time: each role&apos;s new applications, recommendations, decisions your team made, and what&apos;s waiting for you.
              </p>
            </div>
            <button
              type="button"
              role="switch"
              aria-checked={prefs.email_weekly_summary}
              className={`${styles.toggleSwitch} ${prefs.email_weekly_summary ? styles.toggleSwitchActive : ""}`}
              onClick={() => handleToggle("email_weekly_summary")}
              disabled={saving}
              aria-label="Weekly pipeline digest"
            >
              <div className={styles.toggleKnob} />
            </button>
          </div>
        </div>

        {/* Appears only once something has changed. */}
        {(isChanged || saving) && (
          <div className={styles.formActions}>
            <button
              type="button"
              className={styles.buttonGhost}
              onClick={() => {
                if (initialPrefs) setPrefs(initialPrefs);
                setError(null);
              }}
              disabled={!isChanged || saving}
            >
              Reset
            </button>
            <button
              type="submit"
              className={styles.buttonPrimary}
              disabled={!isChanged || saving}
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
  );
}

"use client";

import { useEffect, useState } from "react";
import * as api from "@/lib/api";
import { forgetUiPreferences } from "@/lib/ui-preferences";
import { useToast } from "@/components/ui/toast";
import styles from "./settings.module.css";
import { Loader2 } from "lucide-react";

export default function PreferencesSection() {
  const { showToast } = useToast();

  const [prefs, setPrefs] = useState<api.UiPreferences>({
    theme: "system",
    default_landing_page: "/hiring",
    candidate_display_mode: "comfortable",
    evidence_auto_expand: true,
  });
  const [initialPrefs, setInitialPrefs] = useState<api.UiPreferences | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let mounted = true;
    async function load() {
      try {
        setLoading(true);
        setError(null);
        const data = await api.getUiPreferences();
        if (mounted) {
          setPrefs(data);
          setInitialPrefs(data);
        }
      } catch (err: unknown) {
        if (mounted) {
          const msg = err instanceof Error ? err.message : "Failed to load preferences";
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

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      setSaving(true);
      setError(null);
      const updated = await api.updateUiPreferences(prefs);
      forgetUiPreferences();
      setPrefs(updated);
      setInitialPrefs(updated);
      showToast("Workspace preferences saved successfully", "success");
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : "Failed to save preferences";
      setError(msg);
      showToast(msg, "error");
    } finally {
      setSaving(false);
    }
  };

  const isChanged =
    initialPrefs &&
    (prefs.theme !== initialPrefs.theme ||
      prefs.default_landing_page !== initialPrefs.default_landing_page ||
      prefs.candidate_display_mode !== initialPrefs.candidate_display_mode ||
      prefs.evidence_auto_expand !== initialPrefs.evidence_auto_expand);

  if (loading) {
    return (
      <div className={styles.panel} style={{ textAlign: "center", padding: "48px" }}>
        <Loader2 size={24} className={styles.navIcon} style={{ animation: "spin 1s linear infinite" }} />
        <p style={{ marginTop: "12px", color: "var(--color-text-secondary)" }}>Loading application preferences...</p>
      </div>
    );
  }

  return (
    <div className={styles.panel}>
      <div className={styles.panelHeader}>
        <h2 className={styles.panelTitle}>Preferences</h2>
        <p className={styles.panelDescription}>
          How Recruiter AI opens and looks for you. Nobody else sees a change.
        </p>
      </div>

      {error && (
        <div className={`${styles.alert} ${styles.alertError}`} role="alert">
          <span>{error}</span>
        </div>
      )}

      <form onSubmit={handleSave}>
        <div className={styles.formGroup}>
          <label htmlFor="pref-landing" className={styles.label}>
            Start page
            <span className={styles.labelHint}>Opens after you sign in</span>
          </label>
          <select
            id="pref-landing"
            className={styles.select}
            value={prefs.default_landing_page}
            onChange={(e) =>
              setPrefs((prev) => ({
                ...prev,
                default_landing_page: e.target.value as "/" | "/hiring" | "/candidates",
              }))
            }
            disabled={saving}
          >
            <option value="/">Home: what needs you (recommended)</option>
            <option value="/hiring">Roles</option>
            <option value="/candidates">People</option>
          </select>
        </div>

        <div className={styles.formGroup}>
          <label htmlFor="pref-density" className={styles.label}>
            Candidate list
            <span className={styles.labelHint}>Compact fits more people on the screen</span>
          </label>
          <select
            id="pref-density"
            className={styles.select}
            value={prefs.candidate_display_mode}
            onChange={(e) => setPrefs((prev) => ({ ...prev, candidate_display_mode: e.target.value as "comfortable" | "compact" }))}
            disabled={saving}
          >
            <option value="comfortable">Comfortable</option>
            <option value="compact">Compact</option>
          </select>
        </div>

        <div className={styles.formGroup}>
          <label className={styles.label} style={{ justifyContent: "flex-start", gap: "10px", cursor: "pointer" }}>
            <input
              type="checkbox"
              checked={prefs.evidence_auto_expand}
              onChange={(e) => setPrefs((prev) => ({ ...prev, evidence_auto_expand: e.target.checked }))}
              disabled={saving}
            />
            Show evidence without clicking when I open a candidate
          </label>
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

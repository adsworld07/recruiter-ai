"use client";

import { useEffect, useState } from "react";
import * as api from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { useToast } from "@/components/ui/toast";
import styles from "./settings.module.css";
import { Loader2 } from "lucide-react";

export default function ProfileSection() {
  const { refresh } = useAuth();
  const { showToast } = useToast();

  const [profile, setProfile] = useState<api.ProfileOut | null>(null);
  const [name, setName] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let mounted = true;
    async function load() {
      try {
        setLoading(true);
        setError(null);
        const data = await api.getProfile();
        if (mounted) {
          setProfile(data);
          setName(data.name || "");
        }
      } catch (err: unknown) {
        if (mounted) {
          const msg = err instanceof Error ? err.message : "Failed to load profile";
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
    const cleanName = name.trim();
    if (!cleanName) {
      setError("Full name cannot be empty");
      return;
    }

    try {
      setSaving(true);
      setError(null);
      const updated = await api.updateProfile({ name: cleanName });
      setProfile(updated);
      setName(updated.name || "");
      await refresh();
      showToast("Profile information updated successfully", "success");
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : "Failed to update profile";
      setError(msg);
      showToast(msg, "error");
    } finally {
      setSaving(false);
    }
  };

  const isChanged = profile && name.trim() !== (profile.name || "");

  if (loading) {
    return (
      <div className={styles.panel} style={{ textAlign: "center", padding: "48px" }}>
        <Loader2 size={24} className={styles.navIcon} style={{ animation: "spin 1s linear infinite" }} />
        <p style={{ marginTop: "12px", color: "var(--color-text-secondary)" }}>Loading profile...</p>
      </div>
    );
  }

  return (
    <div className={styles.panel}>
      <div className={styles.panelHeader}>
        <h2 className={styles.panelTitle}>Profile</h2>
        <p className={styles.panelDescription}>
          {profile
            ? `${profile.role === "admin" ? "Admin" : "Recruiter"} · joined ${new Date(profile.created_at).toLocaleDateString(undefined, { dateStyle: "medium" })}`
            : "Your name and sign-in email."}
        </p>
      </div>

      {error && (
        <div className={`${styles.alert} ${styles.alertError}`} role="alert">
          <span>{error}</span>
        </div>
      )}

      <form onSubmit={handleSave}>
        <div className={styles.formGroup}>
          <label htmlFor="profile-name" className={styles.label}>
            Name
            <span className={styles.labelHint}>Shown to your team on decisions and notes</span>
          </label>
          <input
            id="profile-name"
            type="text"
            className={styles.input}
            value={name}
            onChange={(e) => {
              setName(e.target.value);
              if (error) setError(null);
            }}
            placeholder="Your full name"
            disabled={saving}
            maxLength={100}
            required
          />
        </div>

        <div className={styles.formGroup}>
          <label htmlFor="profile-email" className={styles.label}>
            Email
            <span className={styles.labelHint}>Used to sign in; it can&apos;t be changed here</span>
          </label>
          <div className={styles.inputRow}>
            <input
              id="profile-email"
              type="email"
              className={styles.input}
              value={profile?.email || ""}
              disabled
              readOnly
            />
          </div>
        </div>

        {/* Appears only once something has changed. */}
        {(isChanged || saving) && (
          <div className={styles.formActions}>
            <button
              type="button"
              className={styles.buttonGhost}
              onClick={() => {
                if (profile) setName(profile.name || "");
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
  );
}

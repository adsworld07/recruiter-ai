"use client";

/**
 * S3 (D21): publish the workspace's open roles to its LinkedIn company page
 * through a job feed. Recruiter AI serves the feed; registering it with LinkedIn is
 * done in LinkedIn by the company (LinkedIn approves job feeds per company).
 */

import { useEffect, useId, useState } from "react";
import { Copy, RefreshCw } from "lucide-react";
import { BrandLabel } from "@/components/ui/brand-logo";
import * as api from "@/lib/api";
import { copyText } from "@/lib/clipboard";
import { useToast } from "@/components/ui/toast";
import styles from "./settings.module.css";

export function JobFeedPanel({ isAdmin }: { isAdmin: boolean }) {
  const { showToast } = useToast();
  const [feed, setFeed] = useState<api.JobFeedOut | null>(null);
  const [companyId, setCompanyId] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const inputId = useId();

  useEffect(() => {
    let mounted = true;
    api
      .getJobFeed()
      .then((f) => {
        if (!mounted) return;
        setFeed(f);
        setCompanyId(f.linkedin_company_id ?? "");
      })
      .catch((err: unknown) => mounted && setError(err instanceof Error ? err.message : "Could not load the job feed."));
    return () => {
      mounted = false;
    };
  }, []);

  const save = async (data: { enabled: boolean; rotate?: boolean }) => {
    setBusy(true);
    setError(null);
    try {
      const f = await api.updateJobFeed({ ...data, linkedin_company_id: companyId.trim() || null });
      setFeed(f);
      showToast(data.enabled ? (data.rotate ? "New feed URL created. The old one stopped working." : "Job feed saved") : "Job feed turned off", "success");
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not save the job feed.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className={styles.panel}>
      <div className={styles.panelHeader}>
        <h2 className={styles.panelTitle}>Job feeds</h2>
        <p className={styles.panelDescription}>
          List your open roles on LinkedIn, Indeed and similar sites. People still apply on your Recruiter AI job page, so
          your screening rules apply. LinkedIn approves feeds per company: send them the LinkedIn URL. Google for Jobs
          needs nothing; it reads your job pages directly.
        </p>
      </div>
      {error && (
        <div className={`${styles.alert} ${styles.alertError}`} role="alert">
          <span>{error}</span>
        </div>
      )}
      {feed && (
        <div style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
          <p style={{ margin: 0, fontSize: "13px", color: "var(--color-text-secondary)" }}>
            {feed.enabled ? "On" : "Off"} · {feed.published_jobs} open {feed.published_jobs === 1 ? "role" : "roles"} would be
            listed.
          </p>
          <label htmlFor={inputId} className={styles.label}>
            <BrandLabel brand="linkedin">LinkedIn company page ID</BrandLabel>
            <span className={styles.labelHint}>Optional · numbers only</span>
          </label>
          <input
            id={inputId}
            className={styles.input}
            inputMode="numeric"
            pattern="\d*"
            value={companyId}
            onChange={(e) => setCompanyId(e.target.value.replace(/\D/g, ""))}
            disabled={!isAdmin || busy}
            style={{ maxWidth: "260px" }}
          />
          {feed.enabled && feed.feed_url && (
            <>
              {[
                { label: "LinkedIn", brand: "linkedin" as const, url: feed.feed_url },
                // D31: the same jobs in Indeed's format, also accepted by Jooble, Adzuna and Careerjet.
                { label: "Indeed and other job sites", brand: "indeed" as const, url: feed.feed_url.replace(/\.xml$/, "/indeed.xml") },
              ].map((f) => (
                <div key={f.label}>
                  <div style={{ fontSize: "13px", fontWeight: 500, marginBottom: "2px" }}>
                    <BrandLabel brand={f.brand}>{f.label}</BrandLabel>
                  </div>
                  <div style={{ display: "flex", gap: "8px", alignItems: "center", flexWrap: "wrap" }}>
                    <code style={{ fontSize: "12px", wordBreak: "break-all", flex: "1 1 300px" }}>{f.url}</code>
                    <button
                      type="button"
                      className={styles.buttonGhost}
                      onClick={async () =>
                        showToast((await copyText(f.url)) ? "Feed URL copied" : "Could not copy. Select it and copy it manually.", "info")
                      }
                    >
                      <Copy size={14} /> Copy
                    </button>
                  </div>
                </div>
              ))}
            </>
          )}
          {isAdmin ? (
            <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
              <button type="button" className={styles.buttonGhost} disabled={busy} onClick={() => save({ enabled: true })}>
                {feed.enabled ? "Save" : "Turn on"}
              </button>
              {feed.enabled && (
                <>
                  <button type="button" className={styles.buttonGhost} disabled={busy} onClick={() => save({ enabled: true, rotate: true })}>
                    <RefreshCw size={14} /> New URL
                  </button>
                  <button type="button" className={styles.buttonGhost} disabled={busy} onClick={() => save({ enabled: false })}>
                    Turn off
                  </button>
                </>
              )}
            </div>
          ) : (
            <p style={{ margin: 0, fontSize: "13px", color: "var(--color-text-tertiary)" }}>Only a workspace admin can change this.</p>
          )}
        </div>
      )}
    </div>
  );
}

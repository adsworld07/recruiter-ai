"use client";

import { useEffect, useState } from "react";
import * as api from "@/lib/api";
import styles from "./settings.module.css";
import { Link2, FileText, ArrowUpRight } from "lucide-react";
import Link from "next/link";
import { useAuth } from "@/lib/auth-context";
import { JobFeedPanel } from "./job-feed-panel";
import { GreenhousePanel } from "./greenhouse-panel";
import { ExtensionPanel } from "./extension-panel";

export default function IntegrationsSection() {
  const { user } = useAuth();
  const [catalog, setCatalog] = useState<api.IntegrationsCatalogOut | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let mounted = true;
    async function load() {
      try {
        setLoading(true);
        setError(null);
        const data = await api.getIntegrationsCatalog();
        if (mounted) {
          setCatalog(data);
        }
      } catch (err: unknown) {
        if (mounted) {
          const msg = err instanceof Error ? err.message : "Failed to load integrations";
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

  const otherAts = (catalog?.ats_providers ?? []).map((p) => p.name);

  return (
    <div>
      <JobFeedPanel isAdmin={user?.role === "admin"} />
      <GreenhousePanel />
      <ExtensionPanel />

      <div className={styles.panel}>
        <div className={styles.panelHeader}>
          <h2 className={styles.panelTitle}>Always on</h2>
          <p className={styles.panelDescription}>Two ways candidates reach the assistant that need no setup.</p>
        </div>

        {error && (
          <div className={`${styles.alert} ${styles.alertError}`} role="alert">
            <span>{error}</span>
          </div>
        )}

        <ul className={styles.plainList}>
          <li>
            <Link2 size={16} aria-hidden="true" />
            <div>
              <strong>Job pages</strong>
              <span>Every published role gets a page people can apply on, with your screening questions.</span>
            </div>
            <Link href="/hiring" className={styles.plainListLink}>
              Your roles <ArrowUpRight size={13} aria-hidden="true" />
            </Link>
          </li>
          <li>
            <FileText size={16} aria-hidden="true" />
            <div>
              <strong>Resume upload</strong>
              <span>Drop PDF or DOCX resumes into a role, any number at once. The assistant reads each one.</span>
            </div>
            <Link href="/candidates" className={styles.plainListLink}>
              Candidates <ArrowUpRight size={13} aria-hidden="true" />
            </Link>
          </li>
        </ul>
      </div>

      <div className={styles.panel}>
        <div className={styles.panelHeader}>
          <h2 className={styles.panelTitle}>Other applicant tracking systems</h2>
          <p className={styles.panelDescription}>
            {loading
              ? "Loading…"
              : `${otherAts.length ? `${otherAts.join(", ")} ${otherAts.length === 1 ? "isn't" : "aren't"} connected directly yet. ` : ""}Export candidates from your ATS as a spreadsheet and import it into a role: Recruiter AI recognises the columns.`}
          </p>
        </div>
      </div>
    </div>
  );
}

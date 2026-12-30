"use client";

/** What the assistant does unasked (B-15), who may forward resumes (B-16) and how long
 * people are kept. Admins change these; everyone can read them. */

import { useEffect, useState } from "react";
import * as api from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { useToast } from "@/components/ui/toast";
import styles from "./settings.module.css";

const PERIODS = [6, 12, 18, 24, 36, 60];
const said = (err: unknown) => (err instanceof Error ? err.message : "That didn't work. Try again.");

export default function AssistantSection() {
  const { showToast } = useToast();
  const isAdmin = useAuth().user?.role === "admin";
  const [agreements, setAgreements] = useState<api.WorkingAgreement[] | null>(null);
  const [months, setMonths] = useState<number | null>(null);
  const [chosen, setChosen] = useState<number | null>(null);
  const [due, setDue] = useState<number | null>(null);
  const [senders, setSenders] = useState("");
  const [saved, setSaved] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    void Promise.all([api.getWorkingAgreements(), api.getRetention(), api.getInboundSenders()]).then(
      ([a, r, s]) => {
        if (!live) return;
        setAgreements(a);
        setMonths(r.months);
        setChosen(r.months);
        setSenders(s.senders.join("\n"));
        setSaved(s.senders.join("\n"));
      },
      (err) => live && setError(said(err)),
    );
    return () => { live = false; };
  }, []);

  useEffect(() => {
    setDue(null);
    if (chosen === null || chosen === months) return;
    let live = true;
    api.previewRetention(chosen).then((p) => live && setDue(p.people), (err) => live && setError(said(err)));
    return () => { live = false; };
  }, [chosen, months]);

  const run = async (fn: () => Promise<void>, done?: string) => {
    setBusy(true);
    setError(null);
    try { await fn(); if (done) showToast(done, "success"); } catch (err) { setError(said(err)); } finally { setBusy(false); }
  };

  if (!agreements) {
    return <div className={styles.panel}>{error ? <p role="alert">{error}</p> : <p role="status">Loading…</p>}</div>;
  }
  return (
    <div>
      {!isAdmin && <p className={styles.panelDescription} style={{ marginBottom: "16px" }}>Only an admin can change these.</p>}
      {error && <div className={`${styles.alert} ${styles.alertError}`} role="alert"><span>{error}</span></div>}

      <div className={styles.panel}>
        <div className={styles.panelHeader}>
          <h2 className={styles.panelTitle}>What the assistant does without asking</h2>
          <p className={styles.panelDescription}>Routine work only. Anything a candidate would receive waits for your approval, always.</p>
        </div>
        {agreements.map((a) => (
          <label key={a.key} style={{ display: "flex", gap: "10px", alignItems: "flex-start", padding: "8px 0", fontSize: "14px", cursor: isAdmin ? "pointer" : "default" }}>
            <input type="checkbox" checked={a.on} disabled={!isAdmin || busy} style={{ marginTop: "3px" }}
              onChange={(e) => { const on = e.target.checked; void run(async () => setAgreements(await api.setWorkingAgreement(a.key, on))); }} />
            {a.sentence}
          </label>
        ))}
      </div>

      <div className={styles.panel}>
        <div className={styles.panelHeader}>
          <h2 className={styles.panelTitle}>Forwarded resumes</h2>
          <p className={styles.panelDescription}>Your team can always forward resumes to a role&apos;s address. Add anyone outside it here, such as an agency.</p>
        </div>
        <div className={styles.formGroup}>
          <label className={styles.label} htmlFor="assistant-senders">Who else may forward resumes<span className={styles.labelHint}>One email address per line</span></label>
          <textarea id="assistant-senders" aria-label="Who else may forward resumes" className={styles.input} rows={4} value={senders} disabled={!isAdmin} onChange={(e) => setSenders(e.target.value)} />
        </div>
        {isAdmin && senders !== saved && (
          <button type="button" className={styles.buttonPrimary} disabled={busy} onClick={() => void run(async () => {
            const out = await api.saveInboundSenders(senders.split("\n").map((s) => s.trim()).filter(Boolean));
            setSenders(out.senders.join("\n"));
            setSaved(out.senders.join("\n"));
          }, "Senders saved")}>Save senders</button>
        )}
      </div>

      <div className={styles.panel}>
        <div className={styles.panelHeader}>
          <h2 className={styles.panelTitle}>How long to keep people</h2>
          <p className={styles.panelDescription}>
            Deletes a person&apos;s details and files once nothing is open for them and nothing has happened for this long. Anyone hired or still being considered is kept.
          </p>
        </div>
        <div className={styles.formGroup}>
          <label className={styles.label} htmlFor="assistant-retention">Keep candidate data for</label>
          <select id="assistant-retention" className={styles.select} value={chosen ?? ""} disabled={!isAdmin || busy} onChange={(e) => setChosen(e.target.value ? Number(e.target.value) : null)}>
            <option value="">Until someone deletes it</option>
            {[...new Set([...PERIODS, ...(chosen ? [chosen] : [])])].sort((a, b) => a - b).map((m) => <option key={m} value={m}>{m} months</option>)}
          </select>
        </div>
        {chosen !== months && (chosen === null || due !== null) && (
          <>
            <p style={{ fontSize: "14px" }}>
              {chosen === null ? "Nobody will be deleted automatically."
                : due === 0 ? "Nobody is past that yet. From now on, people are deleted when they reach it."
                : `${due} ${due === 1 ? "person is" : "people are"} past that already. They will be deleted tonight, and this can't be undone.`}
            </p>
            <button type="button" className={due ? styles.buttonDanger : styles.buttonPrimary} disabled={busy} onClick={() => void run(async () => {
              const out = await api.saveRetention(chosen);
              setMonths(out.months);
              setChosen(out.months);
            }, "Saved")}>{due ? "Save and delete them" : "Save"}</button>
          </>
        )}
      </div>
    </div>
  );
}

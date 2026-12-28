"use client";

/**
 * D31: bring candidates in from the workspace's Greenhouse. Pick a Greenhouse
 * job, see its active candidates (who is already here is marked), choose, import.
 * Resumes on file are read like any upload; people without one are read from
 * their profile. Nobody is contacted and nothing changes in Greenhouse.
 */

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import * as sapi from "@/lib/sourcing-api";
import { BrandLabel } from "@/components/ui/brand-logo";

export function GreenhouseImportPanel({
  hiringGoalId,
  onImported,
  onDone,
}: {
  hiringGoalId: string;
  onImported: () => Promise<void> | void;
  onDone: () => void;
}) {
  const [status, setStatus] = useState<sapi.GreenhouseStatus | null>(null);
  const [jobs, setJobs] = useState<sapi.GreenhouseJob[] | null>(null);
  const [jobId, setJobId] = useState<number | null>(null);
  const [people, setPeople] = useState<sapi.GreenhouseCandidate[] | null>(null);
  const [chosen, setChosen] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<sapi.GreenhouseImportOut | null>(null);
  const [max, setMax] = useState(200);

  useEffect(() => {
    sapi
      .getGreenhouse()
      .then(async (s) => {
        setStatus(s);
        if (s.connected) setJobs(await sapi.listGreenhouseJobs());
      })
      .catch((err) => setError(err instanceof Error ? err.message : "Greenhouse could not be reached."));
  }, []);

  const pickJob = async (id: number) => {
    setJobId(id);
    setPeople(null);
    setError(null);
    setBusy(true);
    try {
      const p = await sapi.previewGreenhouse(hiringGoalId, id);
      setPeople(p.candidates);
      setMax(p.max_import);
      setChosen(new Set(p.candidates.filter((c) => !c.already_on_role).slice(0, p.max_import).map((c) => c.application_id)));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Greenhouse could not be reached.");
    } finally {
      setBusy(false);
    }
  };

  const fresh = useMemo(() => (people ?? []).filter((p) => !p.already_on_role), [people]);

  const runImport = async () => {
    if (jobId === null) return;
    setBusy(true);
    setError(null);
    try {
      setResult(await sapi.importGreenhouse(hiringGoalId, jobId, [...chosen]));
      await onImported();
    } catch (err) {
      setError(err instanceof Error ? err.message : "The import failed. Nothing was added.");
    } finally {
      setBusy(false);
    }
  };

  if (result) {
    return (
      <div role="status" style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
        <p style={{ margin: 0, fontWeight: 500 }}>
          Added {result.imported} {result.imported === 1 ? "person" : "people"} from Greenhouse. I'm reading them now.
        </p>
        <p style={{ margin: 0, fontSize: "13px", color: "var(--color-text-secondary)" }}>
          {result.with_resume} with a resume
          {result.from_profile > 0 && ` · ${result.from_profile} from their Greenhouse profile`}
          {result.needs_resume > 0 && ` · ${result.needs_resume} with too little to read: each is a "Needs you" item asking for a resume`}
          {result.already_on_role > 0 && ` · ${result.already_on_role} already on this role, left as they were`}
        </p>
        {result.errors.length > 0 && (
          <ul style={{ margin: 0, paddingLeft: "18px", fontSize: "13px" }}>
            {result.errors.map((e, i) => (
              <li key={i}>
                {e.name ? `${e.name}: ` : ""}
                {e.reason}
              </li>
            ))}
          </ul>
        )}
        <div className="hw-modal-footer" style={{ padding: 0, border: "none" }}>
          <button type="button" className="hw-btn-primary" onClick={onDone}>
            Done
          </button>
        </div>
      </div>
    );
  }

  if (status && !status.connected) {
    return (
      <div style={{ fontSize: "14px", display: "flex", flexDirection: "column", gap: "8px" }}>
        <p style={{ margin: 0 }}>Greenhouse isn&apos;t connected yet.</p>
        <p style={{ margin: 0, fontSize: "13px", color: "var(--color-text-secondary)" }}>
          {status.can_manage
            ? "Connect it once in Settings, then import candidates into any role."
            : "Ask a workspace admin to connect it in Settings → Integrations. Until then, a Greenhouse export works under Spreadsheet."}
        </p>
        {status.can_manage && (
          <div>
            <Link className="hw-btn-primary" href="/settings?tab=integrations" style={{ textDecoration: "none" }}>
              <BrandLabel brand="greenhouse">Connect Greenhouse</BrandLabel>
            </Link>
          </div>
        )}
      </div>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
      {!status && !error && <p style={{ margin: 0, fontSize: "13px" }}>Checking Greenhouse…</p>}
      {jobs && (
        <label style={{ display: "flex", flexDirection: "column", gap: "4px", fontSize: "13px", fontWeight: 500 }}>
          <BrandLabel brand="greenhouse">Greenhouse job</BrandLabel>
          <select
            className="form-input"
            value={jobId ?? ""}
            onChange={(e) => e.target.value && void pickJob(Number(e.target.value))}
          >
            <option value="">{jobs.length ? "Choose a job" : "No open jobs in Greenhouse"}</option>
            {jobs.map((j) => (
              <option key={j.id} value={j.id}>
                {j.name}
              </option>
            ))}
          </select>
        </label>
      )}
      {busy && !people && jobId !== null && <p style={{ margin: 0, fontSize: "13px" }}>Reading the job&apos;s candidates…</p>}
      {error && (
        <p role="alert" style={{ margin: 0, fontSize: "13px", color: "var(--color-danger)" }}>
          {error}
        </p>
      )}
      {people && (
        <>
          <p style={{ margin: 0, fontSize: "13px", color: "var(--color-text-secondary)" }}>
            {people.length} active {people.length === 1 ? "candidate" : "candidates"}
            {people.length > fresh.length && `, ${people.length - fresh.length} already on this role`}. Nobody is contacted.
          </p>
          {fresh.length > 0 && (
            <div style={{ display: "flex", gap: "8px", fontSize: "12px" }}>
              <button type="button" className="hw-btn-secondary" onClick={() => setChosen(new Set(fresh.slice(0, max).map((p) => p.application_id)))}>
                Choose all new
              </button>
              <button type="button" className="hw-btn-secondary" onClick={() => setChosen(new Set())}>
                Clear
              </button>
            </div>
          )}
          <ul style={{ listStyle: "none", margin: 0, padding: 0, maxHeight: "320px", overflowY: "auto", border: "1px solid var(--color-border-subtle)", borderRadius: "var(--radius-md)" }}>
            {people.map((p) => (
              <li key={p.application_id} style={{ borderTop: "1px solid var(--color-border-subtle)", padding: "6px 10px" }}>
                <label style={{ display: "flex", gap: "8px", alignItems: "flex-start", fontSize: "13px", cursor: p.already_on_role ? "default" : "pointer" }}>
                  <input
                    type="checkbox"
                    disabled={p.already_on_role}
                    checked={chosen.has(p.application_id)}
                    onChange={(e) =>
                      setChosen((s) => {
                        const next = new Set(s);
                        if (e.target.checked) next.add(p.application_id);
                        else next.delete(p.application_id);
                        return next;
                      })
                    }
                  />
                  <span>
                    <strong>{p.name || p.email}</strong>
                    {[p.title, p.company].filter(Boolean).length > 0 && ` · ${[p.title, p.company].filter(Boolean).join(", ")}`}
                    <span style={{ display: "block", fontSize: "12px", color: "var(--color-text-tertiary)" }}>
                      {p.stage ? `${p.stage} · ` : ""}
                      {p.already_on_role ? "Already on this role" : p.has_resume ? "Resume on file" : "No resume: read from the profile"}
                    </span>
                  </span>
                </label>
              </li>
            ))}
          </ul>
          <div className="hw-modal-footer" style={{ padding: 0, border: "none" }}>
            <button type="button" className="hw-btn-primary" onClick={runImport} disabled={busy || chosen.size === 0 || chosen.size > max}>
              {busy ? "Importing…" : `Import ${chosen.size} ${chosen.size === 1 ? "person" : "people"}`}
            </button>
          </div>
          {chosen.size > max && (
            <p style={{ margin: 0, fontSize: "12px", color: "var(--color-warning)" }}>Import up to {max} at a time.</p>
          )}
        </>
      )}
    </div>
  );
}

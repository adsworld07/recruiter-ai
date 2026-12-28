"use client";

/** A role's rounds (B-07): what each one covers and who runs it. Scheduling then
 * offers the next round, filled in. Nobody is booked or emailed from here. */

import { useEffect, useState } from "react";
import * as api from "@/lib/api";
import { btn, inputStyle } from "@/components/journey/message-card";
import { Modal } from "@/components/ui/modal";

const MAX_ROUNDS = 4;
const DURATIONS = [15, 30, 45, 60, 75, 90, 120];
const label: React.CSSProperties = { display: "block", fontSize: "13px", color: "var(--color-text-secondary)" };
const field: React.CSSProperties = { ...inputStyle, marginTop: "3px" };

type Round = api.PlanStep & { key: string; outside: boolean };
let nextKey = 0;
const toRound = (s: api.PlanStep): Round => ({ ...s, key: String(nextKey++), outside: !s.interviewer_user_id && Boolean(s.interviewer_name) });
const blank = (): Round => toRound({ id: null, name: "", duration_minutes: 45, interviewer_user_id: null, interviewer_name: null, interviewer_email: null, covers: [] });

export function InterviewPlanDialog({ hiringGoalId, onClose }: { hiringGoalId: string; onClose: () => void }) {
  const [plan, setPlan] = useState<api.InterviewPlanOut | null>(null);
  const [members, setMembers] = useState<api.OrganizationMemberOut[]>([]);
  const [rounds, setRounds] = useState<Round[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    void Promise.all([api.getInterviewPlan(hiringGoalId), api.getOrganization().catch(() => null)]).then(
      ([p, org]) => {
        if (!live) return;
        setPlan(p);
        setMembers(org?.members ?? []);
        setRounds((p.steps.length ? p.steps : p.suggested).map(toRound));
      },
      (err) => live && setError(err instanceof Error ? err.message : "Couldn't load the plan."),
    );
    return () => { live = false; };
  }, [hiringGoalId]);

  const change = (key: string, patch: Partial<Round>) => setRounds((all) => all.map((r) => (r.key === key ? { ...r, ...patch } : r)));
  const uncovered = (plan?.requirements ?? []).filter((q) => q.importance === "must_have" && !rounds.some((r) => r.covers.includes(q.stable_id)));
  const save = async (steps: Round[]) => {
    setBusy(true);
    setError(null);
    try {
      await api.saveInterviewPlan(hiringGoalId, steps.map(({ key: _k, outside: _o, ...s }) => ({ ...s, name: s.name.trim() })));
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't save the plan. Try again.");
      setBusy(false);
    }
  };

  return (
    <Modal title="Interview plan" onClose={onClose} width={680}>
      <p style={{ fontSize: "14px", color: "var(--color-text-secondary)", margin: "0 0 14px" }}>
        {plan && plan.steps.length === 0
          ? "These rounds are suggested from what this role needs. Change anything, then save."
          : "When you schedule someone, their next round is filled in for you."}
      </p>
      {!plan && !error && <p role="status" style={{ fontSize: "13px" }}>Loading…</p>}
      {plan && (
        <form onSubmit={(e) => { e.preventDefault(); void save(rounds); }}>
          {rounds.map((r, i) => {
            const n = i + 1;
            return (
              <fieldset key={r.key} style={{ border: "1px solid var(--color-border-subtle)", borderRadius: "var(--radius-lg)", padding: "12px 14px", margin: "0 0 12px" }}>
                <legend style={{ fontSize: "13px", fontWeight: 500, padding: "0 4px" }}>Round {n}</legend>
                <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))", gap: "10px" }}>
                  <label style={label}>Name
                    <input aria-label={`Round ${n} name`} value={r.name} maxLength={80} onChange={(e) => change(r.key, { name: e.target.value })} style={field} />
                  </label>
                  <label style={label}>Length
                    <select aria-label={`Round ${n} length`} value={r.duration_minutes} onChange={(e) => change(r.key, { duration_minutes: Number(e.target.value) })} style={field}>
                      {[...new Set([...DURATIONS, r.duration_minutes])].sort((a, b) => a - b).map((m) => <option key={m} value={m}>{m} minutes</option>)}
                    </select>
                  </label>
                  <label style={label}>Interviewer
                    <select
                      aria-label={`Round ${n} interviewer`} style={field}
                      value={r.outside ? "other" : r.interviewer_user_id ?? ""}
                      onChange={(e) => {
                        const m = members.find((x) => x.user_id === e.target.value);
                        change(r.key, { outside: e.target.value === "other", interviewer_user_id: m?.user_id ?? null, interviewer_name: m ? m.name || m.email : null, interviewer_email: null });
                      }}
                    >
                      <option value="">Decide when scheduling</option>
                      {members.map((m) => <option key={m.user_id} value={m.user_id}>{m.name || m.email}</option>)}
                      <option value="other">Someone else</option>
                    </select>
                  </label>
                  {r.outside && (
                    <>
                      <label style={label}>Their name
                        <input aria-label={`Round ${n} interviewer's name`} value={r.interviewer_name ?? ""} maxLength={120} onChange={(e) => change(r.key, { interviewer_name: e.target.value })} style={field} />
                      </label>
                      <label style={label}>Their email
                        <input aria-label={`Round ${n} interviewer's email`} type="email" value={r.interviewer_email ?? ""} onChange={(e) => change(r.key, { interviewer_email: e.target.value })} style={field} />
                      </label>
                    </>
                  )}
                </div>
                {plan.requirements.length > 0 && (
                  <div role="group" aria-label={`Round ${n} covers`} style={{ marginTop: "10px" }}>
                    <div style={{ ...label, marginBottom: "4px" }}>What it should find out</div>
                    <div style={{ display: "flex", flexWrap: "wrap", gap: "6px 16px" }}>
                      {plan.requirements.map((q) => (
                        <label key={q.stable_id} style={{ fontSize: "13px", display: "flex", gap: "6px", alignItems: "flex-start", cursor: "pointer" }}>
                          <input
                            type="checkbox" checked={r.covers.includes(q.stable_id)} style={{ marginTop: "3px" }}
                            onChange={(e) => change(r.key, { covers: e.target.checked ? [...r.covers, q.stable_id] : r.covers.filter((c) => c !== q.stable_id) })}
                          />
                          {q.name}
                        </label>
                      ))}
                    </div>
                  </div>
                )}
                <button type="button" aria-label={`Remove round ${n}`} style={{ ...btn(false, true), marginTop: "10px" }} onClick={() => setRounds((all) => all.filter((x) => x.key !== r.key))}>
                  Remove
                </button>
              </fieldset>
            );
          })}
          {rounds.length < MAX_ROUNDS && <button type="button" style={btn(false)} onClick={() => setRounds((all) => [...all, blank()])}>Add a round</button>}
          {rounds.length > 0 && uncovered.length > 0 && (
            <p style={{ fontSize: "13px", color: "var(--color-text-secondary)", margin: "12px 0 0" }}>No round covers {uncovered.map((q) => q.name).join(", ")}.</p>
          )}
          {error && <p role="alert" style={{ fontSize: "13px", color: "var(--color-danger)", margin: "12px 0 0" }}>{error}</p>}
          <div style={{ display: "flex", justifyContent: "flex-end", gap: "8px", marginTop: "16px" }}>
            <button type="button" style={btn(false)} onClick={onClose}>Cancel</button>
            <button type="submit" style={btn(true)} disabled={busy || rounds.some((r) => r.name.trim().length < 2)}>{busy ? "Saving…" : "Save plan"}</button>
          </div>
        </form>
      )}
      {!plan && error && <p role="alert" style={{ fontSize: "13px", color: "var(--color-danger)" }}>{error}</p>}
    </Modal>
  );
}

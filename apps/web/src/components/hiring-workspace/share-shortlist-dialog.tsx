"use client";

/** The hiring manager's link to one role's shortlist, and what they said (B-14).
 * Their answer is an opinion: the decision stays with the recruiter. */

import { useCallback, useEffect, useState } from "react";
import * as api from "@/lib/api";
import { EmailPreview } from "@/components/email-preview";
import { browserZone } from "@/components/journey/interviews-panel";
import { btn, inputStyle, when } from "@/components/journey/message-card";
import { ShortlistPerson } from "@/components/shortlist-person";
import { Modal } from "@/components/ui/modal";
import { joinNames } from "@/lib/join-names";

const SAID = { yes: "Yes", no: "No", question: "Question" } as const;

function standing(r: api.RoleReview): string {
  if (r.status === "closed") return "Link closed";
  if (r.last_opened_at) return `Opened ${when(r.last_opened_at)}`;
  if (r.email_state === "failed") return "The email wasn't sent. Send it again.";
  if (r.email_state === "uncertain") return "The email may not have arrived. Ask them, or send it again.";
  return "Hasn't opened it yet";
}

export function ShareShortlistDialog({ hiringGoalId, people, onClose, onOpenCandidate }: {
  hiringGoalId: string; people: { id: string; name: string }[]; onClose: () => void; onOpenCandidate: (applicationId: string) => void;
}) {
  const [links, setLinks] = useState<api.RoleReview[]>([]);
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [left, setLeft] = useState<string[]>([]); // unticked: someone shortlisted later starts ticked
  const [showPay, setShowPay] = useState(false);
  const [preview, setPreview] = useState<api.ShortlistPreview | null>(null);
  const [sentTo, setSentTo] = useState<api.RoleReview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(async () => {
    try { setLinks(await api.listRoleReviews(hiringGoalId)); } catch (err) { setError(err instanceof Error ? err.message : "Couldn't load earlier links."); }
  }, [hiringGoalId]);
  useEffect(() => { void load(); }, [load]);
  const run = async (fn: () => Promise<unknown>, after = load) => {
    setBusy(true);
    setError(null);
    try { await fn(); await after(); return true; } catch (err) {
      setError(err instanceof Error ? err.message : "That didn't work. Try again.");
      return false;
    } finally { setBusy(false); }
  };

  const chosen = people.filter((p) => !left.includes(p.id)).map((p) => p.id);
  const asked = { name: name.trim(), email: email.trim(), application_ids: chosen, show_pay: showPay, timezone: browserZone() };

  if (preview) {
    const early = preview.read_before_change ?? [];
    return (
      <Modal title={`What ${preview.reviewer} will get`} onClose={onClose} width={720} footer={<>
        {error && <p role="alert" style={{ margin: "0 0 8px", fontSize: "13px", color: "var(--color-danger)" }}>{error}</p>}
        <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
          <button
            type="button" style={{ ...btn(true), height: "auto", minHeight: "32px", whiteSpace: "normal", overflowWrap: "anywhere", textAlign: "left" }} disabled={busy}
            onClick={async () => {
              const ok = await run(async () => {
                const made = await api.shareShortlist(hiringGoalId, asked);
                setSentTo(made.email_state === "failed" || made.email_state === "uncertain" ? null : made);
              });
              if (ok) { setPreview(null); setName(""); setEmail(""); }
            }}
          >Email the link to {preview.email.to}</button>
          <button type="button" style={btn(false)} disabled={busy} onClick={() => { setError(null); setPreview(null); }}>Back</button>
        </div>
      </>}>
        {early.length > 0 && (
          <p role="status" style={{ fontSize: "14px", background: "var(--color-surface-sunken)", borderRadius: "var(--radius-md)", padding: "10px 12px", margin: "0 0 14px" }}>
            {`You changed what you look for after I read ${joinNames(early)}. Anything you added shows as not settled here. To fill it in, read them again first.`}
          </p>
        )}
        <section aria-label="The email" style={{ border: "1px solid var(--color-border-subtle)", borderRadius: "var(--radius-lg)", padding: "12px 16px", marginBottom: "14px", fontSize: "14px" }}>
          <div style={{ color: "var(--color-text-secondary)", marginBottom: "8px" }}>To {preview.email.to}</div>
          {preview.email.html ? (
            <EmailPreview html={preview.email.html} subject={preview.email.subject} maxHeight="45vh" />
          ) : (
            <>
              <div style={{ fontWeight: 500, margin: "2px 0 8px" }}>{preview.email.subject}</div>
              <div style={{ whiteSpace: "pre-wrap" }}>{preview.email.text}</div>
            </>
          )}
        </section>
        <section aria-label="The page" style={{ border: "1px solid var(--color-border-subtle)", borderRadius: "var(--radius-lg)", padding: "4px 16px" }}>
          {preview.people.map((p) => <article key={p.application_id} aria-label={p.name} style={{ padding: "12px 0" }}><ShortlistPerson person={p} /></article>)}
        </section>
      </Modal>
    );
  }

  return (
    <Modal title="Share the shortlist" onClose={onClose}>
      {sentTo && (
        <div>
          <p role="status" style={{ fontSize: "15px", margin: "0 0 4px" }}>Sent to {sentTo.name} at {sentTo.email}.</p>
          <p style={{ fontSize: "14px", color: "var(--color-text-secondary)", margin: "0 0 12px" }}>What they say will show here and under Needs you.</p>
          <div style={{ display: "flex", gap: "8px" }}>
            <button type="button" style={btn(true)} onClick={onClose}>Done</button>
            <button type="button" style={btn(false)} onClick={() => setSentTo(null)}>Send to someone else</button>
          </div>
        </div>
      )}
      {!sentTo && <><p style={{ fontSize: "14px", color: "var(--color-text-secondary)", margin: "0 0 12px" }}>
        A hiring manager gets a private link, no account needed. They see the evidence for each person you choose and can say yes, no or ask you something.
        They never see contact details, resume files or interview transcripts. The link works for 30 days.
      </p>
      <form onSubmit={(e) => { e.preventDefault(); void run(async () => setPreview(await api.previewShortlist(hiringGoalId, asked)), async () => undefined); }}>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(190px, 1fr))", gap: "10px" }}>
          <label style={{ fontSize: "13px", color: "var(--color-text-secondary)" }}>Their name
            <input data-autofocus value={name} maxLength={120} onChange={(e) => setName(e.target.value)} style={{ ...inputStyle, marginTop: "3px" }} />
          </label>
          <label style={{ fontSize: "13px", color: "var(--color-text-secondary)" }}>Their email
            <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} style={{ ...inputStyle, marginTop: "3px" }} />
          </label>
        </div>
        <fieldset style={{ border: "none", padding: 0, margin: "14px 0 0", fontSize: "14px" }}>
          <legend style={{ fontSize: "13px", color: "var(--color-text-secondary)", padding: 0, marginBottom: "4px" }}>Who to send</legend>
          {people.length === 0 && <div style={{ color: "var(--color-text-secondary)" }}>Nobody is shortlisted yet.</div>}
          {people.map((p) => (
            <label key={p.id} style={{ display: "flex", gap: "8px", alignItems: "center", padding: "3px 0" }}>
              <input type="checkbox" checked={!left.includes(p.id)} onChange={(e) => setLeft((v) => (e.target.checked ? v.filter((x) => x !== p.id) : [...v, p.id]))} />
              {p.name}
            </label>
          ))}
        </fieldset>
        <label style={{ display: "flex", gap: "8px", alignItems: "flex-start", marginTop: "10px", fontSize: "14px" }}>
          <input type="checkbox" checked={showPay} onChange={(e) => setShowPay(e.target.checked)} style={{ marginTop: "3px" }} />
          <span>Show pay and notice period
            <span style={{ display: "block", fontSize: "13px", color: "var(--color-text-secondary)" }}>For everybody on the page. Otherwise both are hidden, inside resume quotes too.</span>
          </span>
        </label>
        <button type="submit" style={{ ...btn(true), marginTop: "12px" }} disabled={busy || !name.trim() || !email.trim() || chosen.length === 0}>Preview</button>
      </form></>}
      {error && <p role="alert" style={{ fontSize: "13px", color: "var(--color-danger)" }}>{error}</p>}
      {links.map((r) => (
        <section key={r.id} aria-label={`${r.name}'s view`} style={{ borderTop: "1px solid var(--color-border-subtle)", marginTop: "16px", paddingTop: "12px" }}>
          <div style={{ display: "flex", justifyContent: "space-between", gap: "8px", alignItems: "baseline", flexWrap: "wrap" }}>
            <div>
              <div style={{ fontSize: "14px", fontWeight: 500 }}>{r.name}</div>
              <div style={{ fontSize: "13px", color: "var(--color-text-secondary)" }}>{r.email} · {standing(r)}</div>
            </div>
            {r.status === "open" && (
              <button type="button" aria-label={`Close ${r.name}'s link`} style={btn(false, true)} disabled={busy} onClick={() => void run(() => api.revokeRoleReview(r.id))}>Close link</button>
            )}
          </div>
          {r.responses.length > 0 && (
            <ul style={{ listStyle: "none", margin: "8px 0 0", padding: 0 }}>
              {r.responses.map((x) => (
                <li key={x.application_id} style={{ fontSize: "13px", padding: "6px 0" }}>
                  <button
                    type="button" onClick={() => onOpenCandidate(x.application_id)}
                    style={{ background: "none", border: "none", padding: 0, cursor: "pointer", font: "inherit", fontWeight: 500, color: "var(--color-link)", textDecoration: "underline" }}
                  >{x.candidate_name || "Unnamed candidate"}</button>
                  <span>: {SAID[x.verdict]}</span>
                  {x.note && <div style={{ color: "var(--color-text-secondary)" }}>{x.note}</div>}
                  {x.reply && <div style={{ color: "var(--color-text-secondary)" }}>You replied: {x.reply}</div>}
                </li>
              ))}
            </ul>
          )}
        </section>
      ))}
    </Modal>
  );
}

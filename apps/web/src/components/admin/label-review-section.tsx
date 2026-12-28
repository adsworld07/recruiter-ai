"use client";

/**
 * Recruiter review on /admin/benchmark (design 2026-12-21, approved 2026-12-22).
 *
 * Owners invite a recruiter to check five synthetic candidates of one role
 * (the five with the fewest completed blind reviews, or hand-picked); the link
 * is shown once. Staff read the invites, the results per role (counts follow
 * D78: under 5 reads "fewer than 5") and export the blind answers as a
 * ground_truth review sheet for `finalize`. Agreement with Claude verifies
 * nothing; only two recruiters' matching blind answers, or an adjudication, do.
 */

import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/input";
import { copyText } from "@/lib/clipboard";
import { formatCount, formatShare } from "@/lib/quality-api";
import { labelReviews, type Invite, type InviteStatus, type LabelReviewOverview, type RoleResults } from "@/lib/label-review-api";
import { Loadable, Panel, Tile } from "./bits";
import { ReasonDialog } from "./reason-dialog";
import { useLoad } from "./use-load";
import styles from "./admin.module.css";

export const INVITE_STATUS: Record<InviteStatus, string> = {
  not_opened: "Not opened",
  in_progress: "In progress",
  done: "Done",
  expired: "Expired",
  revoked: "Revoked",
};
const OUTCOME: Record<string, string> = { advance: "Label implies advance", investigate: "Label implies a closer look", not_relevant: "Label implies not a match" };

function day(iso: string | null) {
  return iso ? new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short" }) : "—";
}

function reviewerCell(i: Invite) {
  if (i.erased) return <span className={styles.muted}>Erased on request</span>;
  if (!i.reviewer) return <span className={styles.muted}>Not yet known</span>;
  return (
    <>
      {i.reviewer.name}<br />
      <span className={styles.muted}>{i.reviewer.email}{i.reviewer.years !== null ? ` · ${i.reviewer.years} yrs` : ""}</span>
    </>
  );
}

export function InvitePanel({ data, isOwner, onCreated }: { data: LabelReviewOverview; isOwner: boolean; onCreated: () => void }) {
  const [role, setRole] = useState(data.roles[0]?.role_code ?? "");
  const [byHand, setByHand] = useState(false);
  const [picked, setPicked] = useState<string[]>([]);
  const [made, setMade] = useState<{ url: string; candidates: string[]; how: string } | null>(null);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const r = data.roles.find((x) => x.role_code === role);
  const create = async () => {
    setBusy(true);
    setError(null);
    setCopied(false);
    try {
      const res = await labelReviews.create(role, byHand ? picked : undefined);
      setMade({ url: res.url, candidates: res.candidate_ids, how: res.how });
      setPicked([]);
      onCreated();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create the invite.");
    } finally {
      setBusy(false);
    }
  };
  return (
    <Panel title="Invite a recruiter" hint={`One role, ${data.invite_size} synthetic candidates, about 15 minutes. The link works for ${data.lifetime_days} days and needs no account. You send it yourself.`}>
      {!isOwner ? <p className={styles.panelHint}>Only a Recruiter AI owner can create an invite.</p> : (
        <div className={styles.form}>
          <label className={styles.field}>Role
            <Select value={role} onChange={(e) => { setRole(e.target.value); setPicked([]); }}>
              {data.roles.map((x) => <option key={x.role_code} value={x.role_code}>{x.role_code} · {x.title}</option>)}
            </Select>
          </label>
          <div className={styles.actions} role="group" aria-label="Which candidates">
            <Button size="small" variant={!byHand ? "primary" : "ghost"} aria-pressed={!byHand} onClick={() => setByHand(false)}>Fewest reviews first</Button>
            <Button size="small" variant={byHand ? "primary" : "ghost"} aria-pressed={byHand} onClick={() => setByHand(true)}>Choose by hand</Button>
          </div>
          <div className={styles.actions}>
            <Button size="small" onClick={() => void create()} disabled={busy || !role || (byHand && picked.length === 0)}>
              Create invite{byHand ? ` (${picked.length} chosen)` : ""}
            </Button>
          </div>
        </div>
      )}
      {isOwner && byHand && r && (
        <fieldset className={styles.pickList} aria-label="Candidates to review">
          {r.candidate_reviews.map((c) => (
            <label key={c.id} className={styles.pick}>
              <input type="checkbox" checked={picked.includes(c.id)} disabled={!picked.includes(c.id) && picked.length >= data.invite_size}
                onChange={(e) => setPicked(e.target.checked ? [...picked, c.id] : picked.filter((x) => x !== c.id))} />
              {c.id} <span className={styles.muted}>{c.completed} done{c.pending ? `, ${c.pending} waiting` : ""}</span>
            </label>
          ))}
        </fieldset>
      )}
      {error && <div className={styles.banner} role="alert">{error}</div>}
      {made && (
        <div className={styles.notice} role="status" style={{ marginTop: 12 }}>
          <strong>Copy this link now: it is shown once.</strong> Only a fingerprint of it is kept, so it can&apos;t be shown again.
          <div className={styles.linkRow}>
            <code className={styles.linkCode}>{made.url}</code>
            <Button size="small" variant="ghost" onClick={async () => setCopied(await copyText(made.url))}>{copied ? "Copied" : "Copy"}</Button>
          </div>
          <span className={styles.muted}>{made.how === "chosen" ? "Chosen by hand" : "Fewest reviews first"}: {made.candidates.join(", ")}</span>
        </div>
      )}
    </Panel>
  );
}

export function InvitesPanel({ invites, isOwner, onChanged }: { invites: Invite[]; isOwner: boolean; onChanged: () => void }) {
  const [erasing, setErasing] = useState<Invite | null>(null);
  const [withAnswers, setWithAnswers] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const act = async (fn: () => Promise<unknown>) => {
    setError(null);
    try {
      await fn();
      onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "That did not work.");
    }
  };
  return (
    <Panel title="Invites" hint="Reviewer details are Recruiter AI's own record: staff see them here, nobody else does. Answers leave this page only under the pseudonym.">
      {error && <div className={styles.banner} role="alert">{error}</div>}
      <div className={styles.tableWrap}>
        <table className={styles.table}>
          <thead><tr><th>Reviewer</th><th>Pseudonym</th><th>Role</th><th>Status</th><th className={styles.num}>People done</th><th>Created</th><th>Last activity</th><th>Expires</th>{isOwner && <th />}</tr></thead>
          <tbody>
            {invites.length === 0 && <tr><td colSpan={9} className={styles.muted}>No invites yet.</td></tr>}
            {invites.map((i) => (
              <tr key={i.id}>
                <td>{reviewerCell(i)}</td>
                <td>{i.pseudonym}</td>
                <td>{i.role_code}</td>
                <td>{INVITE_STATUS[i.status]}</td>
                <td className={styles.num}>{i.candidates_done} of {i.candidate_ids.length}</td>
                <td>{day(i.created_at)}</td>
                <td>{day(i.last_activity_at)}</td>
                <td>{day(i.expires_at)}</td>
                {isOwner && (
                  <td className={styles.actionsCell}>
                    {i.status !== "revoked" && i.status !== "done" && <Button size="small" variant="ghost" onClick={() => act(() => labelReviews.revoke(i.id))}>Revoke</Button>}
                    {i.status !== "revoked" && i.status !== "done" && <Button size="small" variant="ghost" onClick={() => act(() => labelReviews.extend(i.id))}>Extend 7 days</Button>}
                    {!i.erased && i.reviewer && <Button size="small" variant="ghost" onClick={() => { setWithAnswers(false); setErasing(i); }}>Erase details</Button>}
                    {!i.erased && i.reviewer && <Button size="small" variant="ghost" onClick={() => { setWithAnswers(true); setErasing(i); }}>Erase details and answers</Button>}
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <ReasonDialog
        open={erasing !== null}
        title="Erase this reviewer's details"
        description={`Their name, email, years and role types are deleted and the link stops working. ${withAnswers ? "Their answers are deleted too." : "Their answers stay, under the pseudonym only."}`}
        confirmLabel="Erase"
        danger
        onCancel={() => setErasing(null)}
        onConfirm={async (reason) => {
          const target = erasing;
          setErasing(null);
          if (target) await act(() => labelReviews.erase(target.id, reason, withAnswers));
        }}
      />
    </Panel>
  );
}

export function ResultsPanel({ results }: { results: RoleResults }) {
  const r = results;
  return (
    <div className={styles.section}>
      <div className={styles.notice} role="note">{r.note} Counts under 5 read &ldquo;fewer than 5&rdquo; (D78).</div>
      <div className={styles.tiles}>
        <Tile label="No blind review yet" value={formatCount(r.coverage.none)} note={`of ${r.candidates} candidates`} />
        <Tile label="One blind review" value={formatCount(r.coverage.one)} />
        <Tile label="Two or more" value={formatCount(r.coverage.two_or_more)} note="Ready for finalize" />
      </div>
      <div className={styles.tableWrap}>
        <table className={styles.table}>
          <thead><tr><th>Agreement, evidence state against evidence state</th><th>Measured</th></tr></thead>
          <tbody>
            <tr><td>Recruiter against recruiter (Reviewer A and B, job type and competencies)</td><td>{formatShare(r.recruiter_vs_recruiter)}</td></tr>
            <tr><td>Recruiter&apos;s blind answer against Claude&apos;s draft (competencies)</td><td>{formatShare(r.recruiter_vs_claude)}</td></tr>
            <tr><td>Said &ldquo;Agree&rdquo; after seeing Claude&apos;s draft</td><td>{formatShare(r.said_agree_after_reveal)}</td></tr>
          </tbody>
        </table>
      </div>
      <Panel title={`Disagreements with Claude's draft (${r.disagreements.length})`} hint="The blind answer differed from the draft, or the recruiter said Disagree. Read these to write adjudications.">
        {r.disagreements.length === 0 ? <span className={styles.muted}>None</span> : (
          <div className={styles.tableWrap}>
            <table className={styles.table}>
              <thead><tr><th>Candidate</th><th>Competency</th><th>Reviewer</th><th>Claude&apos;s draft</th><th>Recruiter, blind</th><th>Said</th><th>Why</th></tr></thead>
              <tbody>
                {r.disagreements.slice(0, 200).map((d) => (
                  <tr key={`${d.candidate_id}-${d.item}-${d.reviewer}`}>
                    <td>{d.candidate_id}</td>
                    <td>{d.item_name}</td>
                    <td>{d.reviewer}</td>
                    <td>{d.claude}{d.claude_evidence[0] && <div className={styles.muted}>&ldquo;{d.claude_evidence[0].slice(0, 120)}&rdquo;</div>}</td>
                    <td>{d.recruiter}{d.recruiter_evidence[0] && <div className={styles.muted}>&ldquo;{d.recruiter_evidence[0].slice(0, 120)}&rdquo;</div>}</td>
                    <td>{d.said === "agree" ? "Agree" : d.said === "disagree" ? "Disagree" : "—"}</td>
                    <td>{d.reason || <span className={styles.muted}>—</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Panel>
      <Panel title="Would you advance this person?" hint="Recruiters' answers, beside the outcome Claude's draft label implies.">
        {Object.keys(r.would_advance).length === 0 ? <span className={styles.muted}>No answers yet</span> : (
          <table className={styles.table}>
            <thead><tr><th /><th className={styles.num}>Yes</th><th className={styles.num}>Maybe</th><th className={styles.num}>No</th></tr></thead>
            <tbody>
              {Object.entries(r.would_advance).map(([k, v]) => (
                <tr key={k}><td>{OUTCOME[k] ?? k}</td><td className={styles.num}>{formatCount(v.yes)}</td><td className={styles.num}>{formatCount(v.maybe)}</td><td className={styles.num}>{formatCount(v.no)}</td></tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>
      {r.reviewers.length > 0 && (
        <Panel title="Who answered" hint="To leave someone out (for example, they have not hired for this role), delete their rows from the export before finalize.">
          <ul className={styles.plainList}>
            {r.reviewers.map((x) => <li key={x.reviewer}>{x.reviewer}: {x.years ?? "?"} years · {x.role_types.join(", ") || "role types not given"}</li>)}
          </ul>
        </Panel>
      )}
    </div>
  );
}

/** The recruiter review section of the benchmark page. */
export default function LabelReviewSection({ isOwner }: { isOwner: boolean }) {
  const o = useLoad(() => labelReviews.overview());
  const roles = o.data?.roles ?? [];
  const [role, setRole] = useState<string | null>(null);
  const withInvites = o.data?.invites.map((i) => i.role_code) ?? [];
  const active = role ?? withInvites[0] ?? roles[0]?.role_code ?? null;
  const res = useLoad(() => (active ? labelReviews.results(active) : Promise.resolve(null)), [active]);
  useEffect(() => { if (o.data) res.reload(); }, [o.data]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div className={styles.section} aria-label="Recruiter review">
      <h2 className={styles.title} style={{ fontSize: "var(--text-xl)" }}>Recruiter review</h2>
      <p className={styles.subtitle}>
        Real recruiters check the draft labels. They answer blind first; Claude&apos;s draft is shown only after their answer is saved.
      </p>
      <Loadable loading={o.loading} error={o.error} retry={o.reload}>
        {o.data && !o.data.available && <div className={styles.notice}>The benchmark dataset is not on this server, so no survey can be sent from here.</div>}
        {o.data && o.data.available && (
          <>
            <InvitePanel data={o.data} isOwner={isOwner} onCreated={o.reload} />
            <InvitesPanel invites={o.data.invites} isOwner={isOwner} onChanged={o.reload} />
            <Panel
              title="Results by role"
              hint="Export gives the blind answers as a review sheet: the first two recruiters to finish a candidate are Reviewer A and B; later ones are marked extra, for the adjudicator to read."
              actions={
                <div className={styles.actions}>
                  <Select aria-label="Role" value={active ?? ""} onChange={(e) => setRole(e.target.value)}>
                    {roles.map((x) => <option key={x.role_code} value={x.role_code}>{x.role_code} · {x.title}</option>)}
                  </Select>
                  {active && <a className={styles.chartToggle} href={labelReviews.exportHref(active)}>Export CSV</a>}
                </div>
              }
            >
              <Loadable loading={res.loading} error={res.error} retry={res.reload}>
                {res.data && <ResultsPanel results={res.data} />}
              </Loadable>
            </Panel>
          </>
        )}
      </Loadable>
    </div>
  );
}

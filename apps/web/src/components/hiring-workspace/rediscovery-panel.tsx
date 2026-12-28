"use client";

import { useEffect, useRef, useState } from "react";
import { useDialogFocus } from "@/lib/use-dialog-focus";
import { X } from "lucide-react";
import * as api from "@/lib/api";
import { LiveEmailPreview } from "@/components/email-preview";

/**
 * S1 / D19, amended by D35: people this workspace already holds, from other
 * searches. Shows why each person surfaced (verbatim resume quotes), never a
 * score. Adding holds them on this search as "Not yet applied": nothing is read
 * until they apply. The panel then drafts their invitations to apply and shows
 * every recipient and the exact text; nothing is sent until the recruiter
 * presses Send, which is the recorded approval (D1, D26).
 */

const SKIP_REASONS: Record<string, string> = {
  already_on_search: "already on this role",
  no_resume: "resume no longer available",
  not_available: "no longer available",
};

function Highlighted({ quote, term }: { quote: string; term: string }) {
  const escaped = term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const parts = quote.split(new RegExp(`(${escaped})`, "i"));
  return (
    <>
      {parts.map((part, i) =>
        part.toLowerCase() === term.toLowerCase() ? <mark key={i} className="hw-match-term">{part}</mark> : <span key={i}>{part}</span>,
      )}
    </>
  );
}

function monthYear(iso: string): string {
  return new Date(iso).toLocaleDateString(undefined, { month: "short", year: "numeric" });
}

export function RediscoveryPanel({
  hiringGoalId,
  onClose,
  onAdded,
  onOpenUpload,
}: {
  hiringGoalId: string;
  onClose: () => void;
  onAdded: () => Promise<void> | void;
  onOpenUpload: () => void;
}) {
  const [preview, setPreview] = useState<api.RediscoveryPreview | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [loading, setLoading] = useState(true);
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<api.RediscoveryAddResult | null>(null);
  const [drafts, setDrafts] = useState<api.CandidateMessageOut[] | null>(null);
  const [draftSkips, setDraftSkips] = useState<api.InvitationDraftSkip[]>([]);
  const [sending, setSending] = useState(false);
  const [sent, setSent] = useState<number | null>(null);

  useEffect(() => {
    let cancelled = false;
    api
      .previewRediscovery(hiringGoalId)
      .then((p) => !cancelled && setPreview(p))
      .catch((err) => !cancelled && setError(err?.message || "Could not search your workspace."))
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, [hiringGoalId]);

  const maxAdd = preview?.max_add ?? 25;

  const toggle = (id: string) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else if (next.size < maxAdd) next.add(id);
      return next;
    });
  };

  const draftFor = async (added: api.RediscoveryAddResult) => {
    if (added.added.length === 0) return;
    try {
      const res = await api.draftInvitations(hiringGoalId, added.added.map((a) => a.application_id));
      setDrafts(res.drafts);
      setDraftSkips(res.skipped);
    } catch (err: any) {
      setError(err?.message || "Couldn't prepare the invitations. They're added; try again, or invite them from their pages.");
    }
  };

  const handleAdd = async () => {
    if (!preview || selected.size === 0) return;
    setAdding(true);
    setError(null);
    try {
      const res = await api.addRediscovered(hiringGoalId, preview.run_id, Array.from(selected));
      setResult(res);
      await onAdded();
      await draftFor(res);
    } catch (err: any) {
      setError(err?.message || "Could not add these people.");
    } finally {
      setAdding(false);
    }
  };

  const handleSend = async () => {
    if (!drafts || drafts.length === 0) return;
    setSending(true);
    setError(null);
    try {
      // All or nothing: every recipient and the exact text shown here (D26).
      await api.approveMessages(
        drafts.map((d) => ({ message_id: d.id, recipient_email: d.recipient_email ?? "", content_hash: d.content_hash })),
      );
      setSent(drafts.length);
      await onAdded();
    } catch (err: any) {
      setError(err?.message || "The invitations weren't sent. Nothing went out; try again.");
    } finally {
      setSending(false);
    }
  };

  const dialogRef = useRef<HTMLDivElement>(null);
  useDialogFocus(dialogRef, true, onClose);

  const nameOf = (id: string) =>
    preview?.people.find((p) => p.candidate_id === id)?.name || "Someone";
  const nameOfApplication = (applicationId: string) => {
    const hit = result?.added.find((a) => a.application_id === applicationId);
    return hit ? nameOf(hit.candidate_id) : "Someone";
  };
  const needEmail = draftSkips.filter((s) => s.needs_email);
  const otherSkips = draftSkips.filter((s) => !s.needs_email);
  const sample = drafts?.[0] ?? null;
  const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

  const noMatches = !loading && !!preview && preview.people.length === 0;
  return (
    <div ref={dialogRef} className="hw-modal-backdrop" onClick={onClose} role="dialog" aria-modal="true" aria-label="People you already know">
      <div className="hw-modal-card" onClick={(e) => e.stopPropagation()} style={{ maxWidth: 720 }}>
        <div className="hw-modal-header">
          <h3 className="hw-modal-title">People you already know</h3>
          <button type="button" className="hw-drawer-close-btn" onClick={onClose} aria-label="Close">
            <X size={18} />
          </button>
        </div>

        <div className="hw-modal-body" style={{ maxHeight: "60vh", overflowY: "auto", fontSize: 13 }}>
          {loading && <p>Reading resumes already in your workspace…</p>}

          {error && (
            <div role="alert" style={{ padding: "10px 12px", background: "var(--color-danger-subtle)", color: "var(--color-danger)", borderRadius: "var(--radius-md)" }}>
              {error}
            </div>
          )}

          {result && sent !== null && (
            <div role="status">
              <p style={{ fontWeight: 500, color: "var(--color-text-primary)" }}>
                {plural(sent, "invitation", "invitations")} approved and on the way.
              </p>
              <p style={{ color: "var(--color-text-secondary)", marginTop: 4 }}>
                When someone applies, with the resume you have or a newer one, I read it against this role and
                the Twin carries on from there. Anyone who doesn&apos;t apply isn&apos;t contacted again about this role.
              </p>
              {needEmail.length > 0 && (
                <p style={{ color: "var(--color-text-tertiary)", marginTop: 8 }}>
                  Still to invite: {needEmail.map((s) => nameOfApplication(s.application_id)).join(", ")}. Add their
                  email on their page and send from there.
                </p>
              )}
            </div>
          )}

          {result && sent === null && (
            <div role="status" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              <p>
                Added {plural(result.added.length, "person", "people")} to this role as <strong>Not yet applied</strong>.
                They applied to a different role before, so Recruiter AI won&apos;t read or judge them for this one until they
                apply. Next, invite them.
              </p>
              {result.skipped.map((s) => (
                <p key={s.candidate_id} style={{ color: "var(--color-text-tertiary)" }}>
                  {nameOf(s.candidate_id)} was not added: {SKIP_REASONS[s.reason] ?? s.reason}.
                </p>
              ))}

              {drafts && drafts.length > 0 && sample && (
                <>
                  <div style={{ fontWeight: 500, color: "var(--color-text-primary)", marginTop: 4 }}>
                    {drafts.length === 1 ? "Invitation to send" : `Invitations to send (${drafts.length})`}
                  </div>
                  <ul aria-label="Recipients" style={{ listStyle: "none", padding: 0, margin: 0, display: "flex", flexDirection: "column", gap: 4 }}>
                    {drafts.map((d) => (
                      <li key={d.id} style={{ display: "flex", justifyContent: "space-between", gap: 12 }}>
                        <span>{d.candidate_name || nameOfApplication(d.application_id)}</span>
                        <span style={{ color: "var(--color-text-secondary)" }}>{d.recipient_email}</span>
                      </li>
                    ))}
                  </ul>
                  <div style={{ border: "1px solid var(--color-border-subtle)", borderRadius: "var(--radius-lg)", padding: 10 }}>
                    <div style={{ fontSize: 12, color: "var(--color-text-tertiary)" }}>
                      {drafts.length === 1 ? "The email" : "Each person gets this, with their own name"}
                      {sample.from_label ? ` · From ${sample.from_label}` : ""}
                    </div>
                    <div style={{ marginTop: 6 }}>
                      <LiveEmailPreview draft={{ kind: sample.kind, subject: sample.subject, body: sample.body, message_id: sample.id }}>
                        <div style={{ fontWeight: 500 }}>{sample.subject}</div>
                        <p style={{ whiteSpace: "pre-wrap", margin: "6px 0 0", color: "var(--color-text-secondary)" }}>{sample.body}</p>
                        {sample.fixed_block && (
                          <p style={{ margin: "6px 0 0", fontSize: 12, color: "var(--color-text-tertiary)" }}>{sample.fixed_block}</p>
                        )}
                      </LiveEmailPreview>
                    </div>
                    <p style={{ margin: "6px 0 0", fontSize: 12, color: "var(--color-text-tertiary)" }}>
                      Each person gets their own private link to view the role and apply. To change the wording for one person, open their page.
                    </p>
                  </div>
                </>
              )}
              {drafts && drafts.length === 0 && otherSkips.length === 0 && needEmail.length === 0 && result.added.length > 0 && (
                <p style={{ color: "var(--color-text-secondary)" }}>No invitations are ready to send.</p>
              )}
              {needEmail.length > 0 && (
                <p style={{ color: "var(--color-text-tertiary)" }}>
                  No email on file for {needEmail.map((s) => nameOfApplication(s.application_id)).join(", ")}. Add it on
                  their page to invite them.
                </p>
              )}
              {otherSkips.map((s) => (
                <p key={s.application_id} style={{ color: "var(--color-text-tertiary)" }}>
                  {nameOfApplication(s.application_id)} can&apos;t be invited yet: {s.reason}
                </p>
              ))}
              {!drafts && error && (
                <button type="button" className="hw-btn-secondary" onClick={() => { setError(null); void draftFor(result); }}>
                  Prepare invitations again
                </button>
              )}
            </div>
          )}

          {preview && !result && (
            <>
              {preview.people.length > 0 && (
                <p style={{ color: "var(--color-text-secondary)", marginBottom: 12 }}>
                  {preview.people.length} {preview.people.length === 1 ? "person" : "people"} from your other roles
                  {preview.people.length === 1 ? " matches" : " match"}, with the lines that matched. Adding them doesn&apos;t
                  contact anyone: next you&apos;ll see an invitation to apply for this role, and nothing is sent until you
                  approve it. I read their resume for this role once they apply.
                </p>
              )}
              {preview.people.length === 0 ? (
                <div>
                  <p style={{ fontWeight: 500, color: "var(--color-text-primary)" }}>
                    No one in your workspace matches this role yet.
                  </p>
                  <p style={{ color: "var(--color-text-secondary)", marginTop: 2 }}>
                    Add resumes, or share the job link and your Twin reads everyone who applies.
                  </p>
                  <button type="button" className="hw-btn-secondary" onClick={onOpenUpload} style={{ marginTop: 12 }}>
                    Add resumes
                  </button>
                </div>
              ) : (
                <ul style={{ listStyle: "none", padding: 0, margin: 0, display: "flex", flexDirection: "column", gap: 10 }}>
                  {preview.people.map((p) => {
                    const checked = selected.has(p.candidate_id);
                    const disabled = !checked && selected.size >= maxAdd;
                    return (
                      <li key={p.candidate_id} style={{ border: "1px solid var(--color-border-subtle)", borderRadius: "var(--radius-lg)", padding: 10 }}>
                        <label style={{ display: "flex", gap: 8, alignItems: "flex-start", cursor: "pointer" }}>
                          <input
                            type="checkbox"
                            checked={checked}
                            disabled={disabled}
                            onChange={() => toggle(p.candidate_id)}
                            aria-label={`Select ${p.name || "this person"}`}
                          />
                          <div style={{ flex: 1 }}>
                            <div style={{ fontWeight: 500 }}>{p.name || "Name not on file"}</div>
                            <div style={{ color: "var(--color-text-tertiary)", fontSize: 12 }}>
                              Resume from {monthYear(p.resume_date)}
                              {p.other_searches.length > 0 && (
                                <> · Also on: {p.other_searches.map((o) => o.title).join(", ")}</>
                              )}
                            </div>
                            {p.matches.map((m) => (
                              <div key={m.requirement_id} style={{ marginTop: 6 }}>
                                <div style={{ fontSize: 12, color: "var(--color-text-secondary)" }}>{m.requirement_name}</div>
                                <blockquote style={{ margin: "2px 0 0", paddingLeft: 8, borderLeft: "2px solid var(--color-border)", color: "var(--color-text-secondary)" }}>
                                  <Highlighted quote={m.quote} term={m.term} />
                                </blockquote>
                              </div>
                            ))}
                          </div>
                        </label>
                      </li>
                    );
                  })}
                </ul>
              )}

              {preview.unreadable_count > 0 && (
                <p style={{ color: "var(--color-text-tertiary)", marginTop: 12 }}>
                  {preview.unreadable_count} {preview.unreadable_count === 1 ? "person" : "people"} in your workspace{" "}
                  {preview.unreadable_count === 1 ? "has" : "have"} no readable resume on file, so{" "}
                  they couldn&apos;t be searched.
                </p>
              )}

              {preview.terms.length > 0 && (
                <details className="hw-more-fields" style={{ marginTop: 12 }}>
                  <summary>What your Twin searched for</summary>
                  <ul style={{ margin: "8px 0 0", paddingLeft: 18, color: "var(--color-text-secondary)" }}>
                    {preview.terms.map((t) => (
                      <li key={t.requirement_id}>
                        <strong style={{ fontWeight: 500, color: "var(--color-text-primary)" }}>{t.requirement_name}</strong>:{" "}
                        {t.terms.length ? t.terms.join(", ") : "nothing to search for"}
                      </li>
                    ))}
                  </ul>
                </details>
              )}
            </>
          )}
        </div>

        <div className="hw-modal-footer">
          <button type="button" className="hw-btn-secondary" onClick={onClose} disabled={adding || sending}>
            {sent !== null || (result && !(drafts && drafts.length > 0)) ? "Done" : result ? "Not now" : noMatches ? "Close" : "Cancel"}
          </button>
          {!result && !noMatches && (
            <button
              type="button"
              className="hw-btn-primary"
              onClick={handleAdd}
              disabled={adding || selected.size === 0}
            >
              {adding ? "Adding…" : `Add ${selected.size || ""} and invite`.replace("  ", " ")}
            </button>
          )}
          {result && sent === null && drafts && drafts.length > 0 && (
            <button type="button" className="hw-btn-primary" onClick={handleSend} disabled={sending}>
              {sending ? "Sending…" : `Send ${plural(drafts.length, "invitation", "invitations")}`}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

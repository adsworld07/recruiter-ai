"use client";

/**
 * D31: "Where this job is posted". Every free place a candidate can find the
 * job, each with one action, and where this search's candidates actually came
 * from. Nothing here posts on the recruiter's behalf: share buttons open the
 * site's own composer with a drafted post the recruiter can edit first, feeds
 * are read by the job sites, and LinkedIn Jobs / Naukri get ready-to-paste text
 * with a tracked apply link.
 */

import { useCallback, useEffect, useId, useRef, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { ChevronDown, ChevronUp, Megaphone } from "lucide-react";
import * as sapi from "@/lib/sourcing-api";
import { ApplicantReplyRow, ForwardResumesRow } from "./inbound-rows";
import { CopyButton, Row } from "./posting-row";
import { BrandLabel, BrandLogo } from "@/components/ui/brand-logo";
import { brandForSource } from "@/lib/brands";

// The site's own composer, opened with the (possibly edited) draft. LinkedIn's
// official share link takes only a URL and opens empty, so this uses its feed
// composer; the text is also copied first in case LinkedIn ever ignores it.
const shareUrl = {
  linkedin: (text: string) => `https://www.linkedin.com/feed/?shareActive=true&text=${encodeURIComponent(text)}`,
  whatsapp: (text: string) => `https://api.whatsapp.com/send?text=${encodeURIComponent(text)}`,
  email: (subject: string, body: string) =>
    `mailto:?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`,
};
const LINKEDIN_FREE_JOB = "https://www.linkedin.com/talent/post-a-job";

async function copyQuietly(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

function Draft({
  label,
  value,
  original,
  onChange,
  rows = 8,
}: {
  label: string;
  value: string;
  original: string;
  onChange: (v: string) => void;
  rows?: number;
}) {
  const id = useId();
  return (
    <div style={{ margin: "6px 0" }}>
      <span style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: "8px" }}>
        <label htmlFor={id} style={{ fontSize: "12px", fontWeight: 500 }}>
          {label}
        </label>
        {value !== original && (
          <button
            type="button"
            onClick={() => onChange(original)}
            style={{ background: "none", border: "none", padding: 0, fontSize: "12px", color: "var(--color-text-secondary)", cursor: "pointer", textDecoration: "underline" }}
          >
            Undo my edits
          </button>
        )}
      </span>
      <textarea
        id={id}
        value={value}
        rows={rows}
        onChange={(e) => onChange(e.target.value)}
        className="form-input"
        style={{ width: "100%", marginTop: "4px", fontSize: "13px", lineHeight: 1.5 }}
      />
    </div>
  );
}

const linkBtn: React.CSSProperties = { padding: "4px 10px", fontSize: "12px", textDecoration: "none" };

export function PostingPanel({ hiringGoalId, defaultOpen = false, people }: {
  hiringGoalId: string;
  defaultOpen?: boolean;
  /** How many people the list shows: when it changes, so has where they came from. */
  people?: number;
}) {
  const [data, setData] = useState<sapi.DistributionOut | null>(null);
  const [failed, setFailed] = useState(false);
  const [open, setOpen] = useState(defaultOpen);
  const [showNaukri, setShowNaukri] = useState(false);
  // Drafts the recruiter can edit before sending; the share buttons send what is here.
  const [drafts, setDrafts] = useState<sapi.ShareDrafts | null>(null);
  const [editing, setEditing] = useState<"linkedin" | "linkedin_job" | "messages" | null>(null);
  const [copiedFor, setCopiedFor] = useState<"linkedin" | null>(null);
  const sectionRef = useRef<HTMLElement>(null);
  // "Share this role" (search header) and "Share the job" (after publishing) land
  // here with ?share=: the panel opens and comes into view, then the flag is dropped.
  const share = useSearchParams()?.get("share") ?? null;

  const load = useCallback(async () => {
    try {
      const out = await sapi.getDistribution(hiringGoalId);
      setData(out);
      setDrafts((current) => current ?? out.drafts);
      setFailed(false);
    } catch {
      setFailed(true);
    }
  }, [hiringGoalId]);
  useEffect(() => {
    void load();
  }, [load, people]);
  const loaded = data !== null;
  useEffect(() => {
    if (!share || !loaded) return;
    setOpen(true);
    sectionRef.current?.scrollIntoView?.({ behavior: "smooth", block: "start" });
    const url = new URL(window.location.href);
    url.searchParams.delete("share");
    window.history.replaceState(window.history.state, "", url.toString());
  }, [share, loaded]);

  if (!data) {
    // Its place is kept while it loads, so the list below doesn't jump when it arrives.
    if (!failed) {
      return (
        <section aria-label="Where this job is posted" aria-busy="true" className="hw-disclosure">
          <span style={{ display: "flex", alignItems: "center", gap: "10px", lineHeight: "20px" }}>
            <Megaphone size={16} aria-hidden />
            <span><span className="hw-disclosure-title">Where this job is posted</span> Checking…</span>
          </span>
        </section>
      );
    }
    // Never vanish: a recruiter looking for the job link is told it did not load.
    return (
      <section aria-label="Where this job is posted" className="hw-disclosure">
        <span style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "8px", flexWrap: "wrap" }}>
          <span style={{ display: "flex", alignItems: "center", gap: "8px", fontSize: "13px" }}>
            <Megaphone size={16} aria-hidden />
            Where this job is posted couldn&apos;t load.
          </span>
          <button type="button" className="hw-btn-secondary" style={linkBtn} onClick={() => void load()}>
            Try again
          </button>
        </span>
      </section>
    );
  }
  const closed = data.status === "closed";
  // "Chrome extension · LinkedIn" (found there) and "Applied · LinkedIn" (applied
  // through the shared link) are different doors; say which in words.
  const shortLabel = (label: string) =>
    ({
      "Spreadsheet import": "from a spreadsheet",
      "Resume upload": "uploaded",
      "Added by hand": "added by hand",
      "Earlier candidates": "from earlier roles",
      Greenhouse: "from Greenhouse",
    })[label] ?? label.replace(/^Applied · (.+)$/, (_, via: string) => `applied via ${via === "Your job link" ? "your job link" : via}`).replace(/^Chrome extension · (.+)$/, "found on $1");
  const top = data.sources
    .slice(0, 3)
    .map((s) => `${s.count} ${shortLabel(s.label)}`)
    .join(", ");

  return (
    <section ref={sectionRef} aria-label="Where this job is posted" className="hw-disclosure" style={{ scrollMarginTop: "72px" }}>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
      >
        <Megaphone size={16} aria-hidden />
          <span>
            <span className="hw-disclosure-title">Where this job is posted</span>{" "}
            <span>
              {closed
                ? `Closed. The job page, feeds and Google listing no longer take applicants${data.total > 0 ? ` · ${data.total} came in: ${top}` : ""}.`
                : !data.published
                ? "Not live yet. Publish the job to share it on LinkedIn, Google for Jobs, Indeed and more."
                : data.total > 0
                  ? `${data.total} ${data.total === 1 ? "candidate" : "candidates"} so far: ${top}`
                  : "Live. Share it to start getting applicants."}
            </span>
          </span>
        {open ? <ChevronUp size={16} aria-hidden /> : <ChevronDown size={16} aria-hidden />}
      </button>

      {open && data.published && data.links && (
        <>
          <ul style={{ listStyle: "none", margin: "10px 0 0", padding: 0 }}>
            <Row name="Your job link" state="Anyone with the link can apply. Your Twin reads each application.">
              <a className="hw-btn-secondary" style={linkBtn} href={data.links.direct} target="_blank" rel="noreferrer">
                Open the page
              </a>
              <CopyButton text={data.links.direct} label="Copy link" />
            </Row>
            <Row
              name="LinkedIn post"
              brand="linkedin"
              state="A post written for you, with the apply link. Edit it before posting if you like."
            >
              {drafts ? (
                <a
                  className="hw-btn-secondary"
                  style={linkBtn}
                  href={shareUrl.linkedin(drafts.linkedin_post)}
                  target="_blank"
                  rel="noreferrer"
                  onClick={() => {
                    void copyQuietly(drafts.linkedin_post).then((ok) => setCopiedFor(ok ? "linkedin" : null));
                  }}
                >
                  Post on LinkedIn
                </a>
              ) : null}
              <button type="button" className="hw-btn-secondary" style={linkBtn} onClick={() => setEditing((e) => (e === "linkedin" ? null : "linkedin"))}>
                {editing === "linkedin" ? "Done editing" : "Edit post"}
              </button>
              <CopyButton text={data.links.linkedin} label="Copy tracked link" />
            </Row>
            {copiedFor === "linkedin" && (
              <li role="status" style={{ fontSize: "12px", color: "var(--color-text-secondary)", padding: "0 0 8px" }}>
                The post is also copied. If LinkedIn opens with an empty box, paste it there (Ctrl+V or ⌘V).
              </li>
            )}
            {editing === "linkedin" && drafts && data.drafts && (
              <li>
                <Draft
                  label="Your LinkedIn post"
                  value={drafts.linkedin_post}
                  original={data.drafts.linkedin_post}
                  onChange={(v) => setDrafts({ ...drafts, linkedin_post: v })}
                  rows={12}
                />
              </li>
            )}
            <Row
              name="LinkedIn Jobs"
              brand="linkedin"
              state={
                "Post a free job, and under how to receive applicants choose your website and paste the apply link." +
                (data.feeds.enabled
                  ? data.feeds.linkedin_company_id
                    ? " Your job feed lists every open job on your company page once LinkedIn approves it."
                    : " Add your LinkedIn company ID in Settings so your job feed reaches your page."
                  : " Or turn on your job feed to list every job at once.")
              }
            >
              <a className="hw-btn-secondary" style={linkBtn} href={LINKEDIN_FREE_JOB} target="_blank" rel="noreferrer">
                Post a free job
              </a>
              <button type="button" className="hw-btn-secondary" style={linkBtn} onClick={() => setEditing((e) => (e === "linkedin_job" ? null : "linkedin_job"))}>
                {editing === "linkedin_job" ? "Hide job text" : "Show job text"}
              </button>
              <CopyButton text={data.links.linkedin} label="Copy apply link" />
              {data.feeds.enabled && data.feeds.linkedin_feed_url ? (
                <CopyButton text={data.feeds.linkedin_feed_url} label="Copy feed URL" />
              ) : null}
              <Link className="hw-btn-secondary" style={linkBtn} href="/settings?tab=integrations">
                {data.feeds.enabled ? "Feed settings" : data.feeds.can_manage ? "Turn on feed" : "Ask an admin"}
              </Link>
            </Row>
            {editing === "linkedin_job" && drafts && (
              <li style={{ paddingBottom: "8px" }}>
                <span style={{ display: "flex", gap: "6px", alignItems: "center", fontSize: "12px", margin: "4px 0" }}>
                  <strong>Job title:</strong> {drafts.linkedin_job_title}
                  <CopyButton text={drafts.linkedin_job_title} label="Copy title" />
                </span>
                <textarea className="form-input" readOnly value={drafts.linkedin_job_description} rows={8} style={{ width: "100%", fontSize: "13px" }} aria-label="Job description for LinkedIn" />
                <CopyButton text={drafts.linkedin_job_description} label="Copy description" />
              </li>
            )}
            <Row
              name="Google for Jobs"
              brand="google_jobs"
              state="Automatic. Your job shows up in Google search within a few days."
            >
              {data.google && (
                <a className="hw-btn-secondary" style={linkBtn} href={data.google.rich_results_test_url} target="_blank" rel="noreferrer">
                  Check with Google
                </a>
              )}
            </Row>
            <Row
              name="Indeed and other job sites"
              brand="indeed"
              state={
                data.feeds.enabled
                  ? "Indeed finds the job page on its own. Give this feed to Indeed, Jooble, Adzuna or Careerjet to list every job."
                  : "Indeed finds the job page on its own. Turn on your job feed to list every job at once."
              }
            >
              {data.feeds.enabled && data.feeds.indeed_feed_url ? (
                <CopyButton text={data.feeds.indeed_feed_url} label="Copy feed URL" />
              ) : (
                <Link className="hw-btn-secondary" style={linkBtn} href="/settings?tab=integrations">
                  {data.feeds.can_manage ? "Turn on" : "Ask an admin"}
                </Link>
              )}
            </Row>
            <Row
              name="Naukri"
              brand="naukri"
              state="Paste this text into Naukri's job form. Its apply link brings applicants here."
            >
              <button type="button" className="hw-btn-secondary" style={linkBtn} onClick={() => setShowNaukri((s) => !s)}>
                {showNaukri ? "Hide text" : "Show text"}
              </button>
              {data.naukri_text && <CopyButton text={data.naukri_text} label="Copy text" />}
              <a className="hw-btn-secondary" style={linkBtn} href="https://recruit.naukri.com/" target="_blank" rel="noreferrer">
                Open Naukri
              </a>
            </Row>
            {showNaukri && data.naukri_text && (
              <li>
                <textarea className="form-input" readOnly value={data.naukri_text} rows={8} style={{ width: "100%", fontSize: "13px" }} aria-label="Text for Naukri" />
              </li>
            )}
            <Row
              name="WhatsApp, email, referrals"
              state="A message written for you. Each link records where applicants came from."
            >
              {drafts ? (
                <>
                  <a className="hw-btn-secondary" style={linkBtn} href={shareUrl.whatsapp(drafts.whatsapp)} target="_blank" rel="noreferrer">
                    <BrandLabel brand="whatsapp" />
                  </a>
                  <a className="hw-btn-secondary" style={linkBtn} href={shareUrl.email(drafts.email_subject, drafts.email_body)}>
                    Email
                  </a>
                  <button type="button" className="hw-btn-secondary" style={linkBtn} onClick={() => setEditing((e) => (e === "messages" ? null : "messages"))}>
                    {editing === "messages" ? "Done editing" : "Edit messages"}
                  </button>
                </>
              ) : null}
              <CopyButton text={data.links.referral} label="Copy referral link" />
            </Row>
            {editing === "messages" && drafts && data.drafts && (
              <li>
                <Draft
                  label="WhatsApp message"
                  value={drafts.whatsapp}
                  original={data.drafts.whatsapp}
                  onChange={(v) => setDrafts({ ...drafts, whatsapp: v })}
                />
                <label style={{ display: "block", fontSize: "12px", fontWeight: 500, margin: "6px 0" }}>
                  Email subject
                  <input
                    className="form-input"
                    value={drafts.email_subject}
                    onChange={(e) => setDrafts({ ...drafts, email_subject: e.target.value })}
                    style={{ display: "block", width: "100%", marginTop: "4px", fontSize: "13px", fontWeight: 400 }}
                  />
                </label>
                <Draft
                  label="Email message"
                  value={drafts.email_body}
                  original={data.drafts.email_body}
                  onChange={(v) => setDrafts({ ...drafts, email_body: v })}
                  rows={12}
                />
              </li>
            )}
            <ForwardResumesRow hiringGoalId={hiringGoalId} />
            <ApplicantReplyRow hiringGoalId={hiringGoalId} />
          </ul>
        </>
      )}

      {open && data.sources.length > 0 && (
        <div style={{ marginTop: "10px" }}>
          <div style={{ fontSize: "12px", fontWeight: 500, color: "var(--color-text-secondary)", marginBottom: "4px" }}>
            Where candidates came from
          </div>
          <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "flex", flexWrap: "wrap", gap: "6px" }}>
            {data.sources.map((s) => (
              <li key={s.key} style={{ fontSize: "13px", color: "var(--color-text-secondary)", background: "var(--color-surface-sunken)", borderRadius: "var(--radius-full)", padding: "2px 10px", display: "inline-flex", alignItems: "center", gap: "6px" }}>
                {brandForSource(s.key) && <BrandLogo brand={brandForSource(s.key)!} />}
                <span>
                  <strong style={{ fontWeight: 500, color: "var(--color-text-primary)" }}>{s.count}</strong> {shortLabel(s.label)}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

"use client";

/**
 * The recruiter label review survey (design 2026-12-21, approved 2026-12-22).
 *
 * One role, five synthetic candidates. For each: the job-type question, then
 * every competency of the role's rubric, answered BLIND with at least one
 * clicked resume line (except "too little to tell"). Saving locks the answer;
 * only then does Claude's draft for that item appear, from the very response
 * that stored it, with Agree or Disagree. Nothing here asks for Claude's
 * draft on its own, and a draft is never shown beside an item without the
 * recruiter's own saved answer. Then: would you advance this person?
 */

import { useEffect, useMemo, useState } from "react";
import {
  survey as api,
  type Advance,
  type Choice,
  type JobType,
  type Survey,
  type SurveyCandidate,
  type SurveyItem,
} from "@/lib/label-review-api";
import { PublicFooter, PublicHeader } from "@/components/public-frame";
import { PublicLinkGone } from "@/components/public-link-gone";
import styles from "./survey.module.css";

const JOB_TYPES: { value: JobType; label: string }[] = [
  { value: "same", label: "Same kind" },
  { value: "related", label: "Related" },
  { value: "mixed", label: "Mixed" },
  { value: "different", label: "Different" },
  { value: "cant_tell", label: "Can't tell" },
];
const CHOICES: { value: "shown" | "partly" | "not_shown" | "says_otherwise"; label: string }[] = [
  { value: "shown", label: "Shown" },
  { value: "partly", label: "Partly shown" },
  { value: "not_shown", label: "Not shown" },
  { value: "says_otherwise", label: "Says otherwise" },
];
const NOT_SHOWN: { value: Choice; label: string }[] = [
  { value: "not_shown_absent", label: "The history is detailed, and this is missing from it" },
  { value: "not_shown_unknown", label: "There is too little here to tell" },
];
const ADVANCE: { value: Advance; label: string }[] = [
  { value: "yes", label: "Yes" },
  { value: "maybe", label: "Maybe" },
  { value: "no", label: "No" },
];
export const ROLE_TYPES = [
  "Software engineering", "Data and AI", "Product management", "Design", "Marketing and growth",
  "Sales and business development", "Operations", "Startup generalists",
];
const CONSENT =
  "Your answers help Recruiter AI check its test data. Your name and email are kept by Recruiter AI and never shown to other reviewers. You can ask us to delete them.";
const REASON_MAX = 500;

/** The question this person is on: the first one not answered, or answered but not yet agreed or disagreed with. */
export function currentItem(c: SurveyCandidate): SurveyItem | null {
  return c.items.find((i) => i.answer === null || (i.kind === "competency" && i.verdict === null)) ?? null;
}

function levelWord(level: SurveyItem["level"]) {
  return level === "must_have" ? "Must-have" : level === "preferred" ? "Nice-to-have" : "Job type";
}

function errorText(err: unknown) {
  return err instanceof Error ? err.message : "That did not save. Please try again.";
}

function AboutYouForm({ token, onDone }: { token: string; onDone: () => void }) {
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [years, setYears] = useState("");
  const [types, setTypes] = useState<string[]>([]);
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ready = name.trim() && email.trim() && years.trim() !== "" && types.length > 0 && consent;
  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      await api.about(token, { name: name.trim(), email: email.trim(), years: Number(years), role_types: types, consent });
      onDone();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };
  return (
    <form className={styles.about} aria-label="About you" onSubmit={(e) => { e.preventDefault(); if (ready) void submit(); }}>
      <h2 className={styles.h2}>About you</h2>
      <label className={styles.field}>Your name
        <input className="form-input" value={name} maxLength={120} onChange={(e) => setName(e.target.value)} autoComplete="name" />
      </label>
      <label className={styles.field}>Your email
        <input className="form-input" type="email" value={email} maxLength={320} onChange={(e) => setEmail(e.target.value)} autoComplete="email" />
      </label>
      <label className={styles.field}>Years in recruiting
        <input className="form-input" type="number" min={0} max={60} value={years} onChange={(e) => setYears(e.target.value)} style={{ maxWidth: 120 }} />
      </label>
      <fieldset className={styles.fieldset}>
        <legend>The kinds of roles you hire for</legend>
        <div className={styles.options}>
          {ROLE_TYPES.map((t) => (
            <label key={t} className={styles.check}>
              <input type="checkbox" checked={types.includes(t)} onChange={(e) => setTypes(e.target.checked ? [...types, t] : types.filter((x) => x !== t))} />
              {t}
            </label>
          ))}
        </div>
      </fieldset>
      <label className={styles.check}>
        <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
        <span>{CONSENT}</span>
      </label>
      {error && <div role="alert" className={styles.error}>{error}</div>}
      <div><button type="submit" className="btn btn-primary" disabled={!ready || busy}>Start</button></div>
    </form>
  );
}

function Resume({ c, cited, citing, onToggle }: { c: SurveyCandidate; cited: Set<number>; citing: boolean; onToggle: (n: number) => void }) {
  return (
    <section className={styles.resume} aria-label={`Resume of ${c.id}`}>
      <p className={styles.resumeHint}>{citing ? "Click the lines your answer rests on." : "The full resume. You'll cite lines for each competency."}</p>
      <div className={styles.lines}>
        {c.lines.map((l) =>
          l.text.trim() === "" ? (
            <div key={l.n} className={styles.blank} aria-hidden="true" />
          ) : (
            <button
              key={l.n} type="button" className={styles.line} aria-pressed={cited.has(l.n)} disabled={!citing}
              onClick={() => onToggle(l.n)}
            >
              {l.text}
            </button>
          ),
        )}
      </div>
    </section>
  );
}

function Answered({ item }: { item: SurveyItem }) {
  return (
    <li className={styles.answered}>
      <span className={styles.level}>{levelWord(item.level)}</span>
      <span className={styles.itemName}>{item.name}</span>
      <span>You said: <strong>{item.answer?.words}</strong></span>
      {item.claude && item.verdict && (
        <span className={styles.muted}>
          Claude&apos;s draft: {item.claude.words}. You {item.verdict.verdict === "agree" ? "agreed" : "disagreed"}.
        </span>
      )}
    </li>
  );
}

function Reveal({ token, candidate, item, onSaved }: { token: string; candidate: string; item: SurveyItem; onSaved: (i: SurveyItem) => void }) {
  const [verdict, setVerdict] = useState<"agree" | "disagree" | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Defence in depth: a draft is never shown beside an item without the recruiter's own saved answer.
  if (!item.answer || !item.claude) return null;
  const save = async () => {
    if (!verdict) return;
    setBusy(true);
    setError(null);
    try {
      onSaved(await api.verdict(token, { candidate_id: candidate, item: item.key, verdict, reason: reason.trim() }));
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className={styles.reveal} role="region" aria-label="Claude's draft">
      <p className={styles.locked}>Your answer is saved: <strong>{item.answer.words}</strong>. It can&apos;t be changed now.</p>
      <p>Claude&apos;s draft said: <strong>{item.claude.words}</strong></p>
      {item.claude.evidence.length > 0 && (
        <ul className={styles.quotes}>{item.claude.evidence.map((q) => <li key={q}>&ldquo;{q}&rdquo;</li>)}</ul>
      )}
      <div className={styles.row} role="group" aria-label="Do you agree with Claude's draft?">
        <button type="button" className={verdict === "agree" ? "btn btn-primary" : "btn btn-secondary"} aria-pressed={verdict === "agree"} onClick={() => setVerdict("agree")}>Agree</button>
        <button type="button" className={verdict === "disagree" ? "btn btn-primary" : "btn btn-secondary"} aria-pressed={verdict === "disagree"} onClick={() => setVerdict("disagree")}>Disagree</button>
      </div>
      <label className={styles.field}>Why (optional)
        <textarea className="form-input" rows={2} maxLength={REASON_MAX} value={reason} onChange={(e) => setReason(e.target.value)} />
      </label>
      {error && <div role="alert" className={styles.error}>{error}</div>}
      <div><button type="button" className="btn btn-primary" disabled={!verdict || busy} onClick={() => void save()}>Next question</button></div>
    </div>
  );
}

function Question({
  token, candidate, item, cited, clearCited, onSaved,
}: { token: string; candidate: SurveyCandidate; item: SurveyItem; cited: number[]; clearCited: () => void; onSaved: (i: SurveyItem) => void }) {
  const [jobType, setJobType] = useState<JobType | null>(null);
  const [choice, setChoice] = useState<(typeof CHOICES)[number]["value"] | null>(null);
  const [notShown, setNotShown] = useState<Choice | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const final: Choice | null = choice === "not_shown" ? notShown : (choice as Choice | null);
  const needsLines = item.kind === "competency" && final !== null && final !== "not_shown_unknown";
  const ready = item.kind === "function" ? jobType !== null : final !== null && (!needsLines || cited.length > 0);
  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      const body = item.kind === "function"
        ? { candidate_id: candidate.id, item: item.key, job_type: jobType! }
        : { candidate_id: candidate.id, item: item.key, choice: final!, lines: needsLines ? cited : [] };
      onSaved(await api.answer(token, body));
      clearCited();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };
  const radio = <T extends string>(name: string, value: T, label: string, current: T | null, set: (v: T) => void) => (
    <label key={value} className={styles.radio}>
      <input type="radio" name={name} checked={current === value} onChange={() => set(value)} />
      {label}
    </label>
  );
  // Shown as it is saved: the line's exact words, without the bullet in front.
  const quotes = cited.map((n) => candidate.lines.find((l) => l.n === n)?.text.trim().replace(/^[-*•]\s+/, "")).filter(Boolean) as string[];
  return (
    <div className={styles.question} role="region" aria-label={item.name}>
      <span className={styles.level}>{levelWord(item.level)}</span>
      {item.kind === "function" ? (
        <>
          <h3 className={styles.h3}>Is this person&apos;s background the right kind of job for this role?</h3>
          <p className={styles.muted}>{item.name}</p>
          <div className={styles.options} role="radiogroup" aria-label="Job type">
            {JOB_TYPES.map((o) => radio(`job-${candidate.id}`, o.value, o.label, jobType, setJobType))}
          </div>
        </>
      ) : (
        <>
          <h3 className={styles.h3}>Does the resume show {item.name}?</h3>
          <p className={styles.muted}>{item.description}</p>
          <div className={styles.options} role="radiogroup" aria-label={`Does the resume show ${item.name}?`}>
            {CHOICES.map((o) => radio(`c-${candidate.id}-${item.key}`, o.value, o.label, choice, (v) => { setChoice(v); if (v !== "not_shown") setNotShown(null); }))}
          </div>
          {choice === "not_shown" && (
            <div className={styles.options} role="radiogroup" aria-label="Why is it not shown?">
              {NOT_SHOWN.map((o) => radio(`n-${candidate.id}-${item.key}`, o.value, o.label, notShown, setNotShown))}
            </div>
          )}
          {needsLines && (
            <div className={styles.cited} aria-live="polite">
              {quotes.length === 0 ? <span className={styles.warn}>Click at least one resume line your answer rests on.</span> : (
                <>Cited: {quotes.map((q) => <span key={q} className={styles.quote}>&ldquo;{q}&rdquo;</span>)}</>
              )}
            </div>
          )}
        </>
      )}
      {error && <div role="alert" className={styles.error}>{error}</div>}
      <div className={styles.row}>
        <button type="button" className="btn btn-primary" disabled={!ready || busy} onClick={() => void save()}>Save answer</button>
        <span className={styles.muted}>Once saved, an answer can&apos;t be changed.</span>
      </div>
    </div>
  );
}

function Overall({ token, candidate, last, onSaved }: { token: string; candidate: SurveyCandidate; last: boolean; onSaved: (advance: Advance, reason: string, done: boolean) => void }) {
  const [advance, setAdvance] = useState<Advance | null>(candidate.overall?.advance ?? null);
  const [reason, setReason] = useState(candidate.overall?.reason ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const save = async () => {
    if (!advance) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.overall(token, { candidate_id: candidate.id, advance, reason: reason.trim() });
      onSaved(advance, reason.trim(), res.review_done);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className={styles.question} role="region" aria-label="Overall">
      <h3 className={styles.h3}>Would you advance this person to a first interview?</h3>
      <div className={styles.options} role="radiogroup" aria-label="Would you advance this person?">
        {ADVANCE.map((o) => (
          <label key={o.value} className={styles.radio}>
            <input type="radio" name={`adv-${candidate.id}`} checked={advance === o.value} onChange={() => setAdvance(o.value)} />{o.label}
          </label>
        ))}
      </div>
      <label className={styles.field}>Why (optional)
        <textarea className="form-input" rows={2} maxLength={REASON_MAX} value={reason} onChange={(e) => setReason(e.target.value)} />
      </label>
      {error && <div role="alert" className={styles.error}>{error}</div>}
      <div><button type="button" className="btn btn-primary" disabled={!advance || busy} onClick={() => void save()}>{last ? "Finish" : "Next person"}</button></div>
    </div>
  );
}

export function LabelReviewSurvey({ token }: { token: string }) {
  const [data, setData] = useState<Survey | null>(null);
  const [loading, setLoading] = useState(true);
  const [gone, setGone] = useState(false);
  const [index, setIndex] = useState(0);
  const [cited, setCited] = useState<number[]>([]);
  const [finished, setFinished] = useState<number | null>(null);

  const load = async () => {
    try {
      const d = await api.get(token);
      setData(d);
      if (d.status === "open") {
        const next = d.candidates.findIndex((c) => !c.complete);
        setIndex(next === -1 ? 0 : next);
      }
    } catch {
      setGone(true);
    } finally {
      setLoading(false);
    }
  };
  useEffect(() => { void load(); }, [token]); // eslint-disable-line react-hooks/exhaustive-deps

  const open = data?.status === "open" ? data : null;
  const candidate = open?.candidates[index] ?? null;
  const current = useMemo(() => (candidate ? currentItem(candidate) : null), [candidate]);
  const citing = current?.kind === "competency" && current.answer === null;

  const replaceItem = (next: SurveyItem) => {
    if (!open || !candidate) return;
    const items = candidate.items.map((i) => (i.key === next.key ? next : i));
    const candidates = open.candidates.map((c, i) => (i === index ? { ...c, items } : c));
    setData({ ...open, candidates });
  };

  if (loading) {
    return <div className={styles.center} role="status" aria-live="polite"><div className="spinner" aria-label="Loading the review" /></div>;
  }
  if (gone || !data) {
    return (
      <PublicLinkGone title="This review link isn't available">
        It may have expired or been withdrawn. Ask the person who sent it for a new link.
      </PublicLinkGone>
    );
  }
  if (data.status === "done" || finished !== null) {
    const n = finished ?? (data.status === "done" ? data.answers : 0);
    return (
      <div className={styles.page}>
        <PublicHeader organization="Recruiter AI" />
        <main className={styles.done} role="main">
          <h1 className={styles.h1}>{finished !== null ? "Thank you. You're done." : "Already completed"}</h1>
          <p>You gave {n} answers. They help Recruiter AI check the answer key it tests itself against.</p>
          <p className={styles.muted}>You can close this page.</p>
        </main>
        <PublicFooter />
      </div>
    );
  }
  const d = data;
  return (
    <div className={styles.page}>
      <PublicHeader organization="Recruiter AI" width={1180} />
      <main className={styles.main} role="main">
        <header className={styles.head}>
          <div>
            <h1 className={styles.h1}>Check our test labels: {d.role.title}</h1>
            <p className={styles.muted}>
              Five made-up candidates. For each, answer from the resume alone, then see what Claude drafted and say whether you agree.
              Your answers save as you go; you can close this page and come back to the same link.
            </p>
          </div>
          {d.about_done && candidate && <span className={styles.progress} aria-label="Progress">{index + 1} of {d.candidates.length}</span>}
        </header>

        {!d.about_done ? (
          <AboutYouForm token={token} onDone={() => setData({ ...d, about_done: true })} />
        ) : candidate && (
          <div className={styles.split}>
            <Resume c={candidate} cited={new Set(citing ? cited : [])} citing={citing}
              onToggle={(n) => setCited(cited.includes(n) ? cited.filter((x) => x !== n) : [...cited, n])} />
            <section className={styles.questions} aria-label={`Questions about ${candidate.id}`}>
              <h2 className={styles.h2}>{candidate.id} · {d.role.title}</h2>
              <ol className={styles.done_list}>
                {candidate.items.filter((i) => i.answer && (i.kind === "function" || i.verdict)).map((i) => <Answered key={i.key} item={i} />)}
              </ol>
              {current && current.answer === null && (
                <Question key={`${candidate.id}-${current.key}`} token={token} candidate={candidate} item={current} cited={cited}
                  clearCited={() => setCited([])} onSaved={replaceItem} />
              )}
              {current && current.answer !== null && (
                <Reveal key={`r-${candidate.id}-${current.key}`} token={token} candidate={candidate.id} item={current} onSaved={replaceItem} />
              )}
              {!current && (
                <Overall key={`o-${candidate.id}`} token={token} candidate={candidate} last={index === d.candidates.length - 1}
                  onSaved={(advance, reason, done) => {
                    const candidates = d.candidates.map((c, i) => (i === index ? { ...c, overall: { advance, reason }, complete: true } : c));
                    if (done) {
                      setFinished(candidates.reduce((n, c) => n + c.items.length + 1, 0));
                      return;
                    }
                    setData({ ...d, candidates, progress: { ...d.progress, done: d.progress.done + 1 } });
                    const next = candidates.findIndex((c) => !c.complete);
                    setIndex(next === -1 ? index : next);
                    setCited([]);
                    if (typeof window !== "undefined") window.scrollTo?.({ top: 0 });
                  }} />
              )}
            </section>
          </div>
        )}
      </main>
      <PublicFooter />
    </div>
  );
}

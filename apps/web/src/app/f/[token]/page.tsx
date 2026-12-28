'use client';

/**
 * D31: feedback from an interviewer outside the workspace. The link was emailed
 * by a recruiter; it works once and for 14 days. The interviewer sees only the
 * candidate's name, the role and its requirements: nothing the Twin concluded.
 */

import { useCallback, useEffect, useState } from 'react';
import { useParams } from 'next/navigation';
import { PublicArt, PublicFooter, PublicHeader } from '@/components/public-frame';
import { PublicLinkGone } from '@/components/public-link-gone';
import { interviewName } from '@/lib/interview-type';
import * as sapi from '@/lib/sourcing-api';
import { firstName } from '@/lib/first-name';

const RECOMMENDATIONS: { value: string; label: string }[] = [
  { value: 'strongly_recommend', label: 'Strongly recommend' },
  { value: 'recommend', label: 'Recommend' },
  { value: 'neutral', label: 'Neutral' },
  { value: 'do_not_recommend', label: 'Do not recommend' },
];

export default function OutsideFeedbackPage() {
  const { token } = useParams<{ token: string }>();
  const [data, setData] = useState<sapi.PublicFeedbackView | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [ratings, setRatings] = useState<Record<string, number | null>>({});
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [strengths, setStrengths] = useState('');
  const [concerns, setConcerns] = useState('');
  const [comments, setComments] = useState('');
  const [recommendation, setRecommendation] = useState('');
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setData(await sapi.getPublicFeedback(String(token)));
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'This link is not available.');
    } finally {
      setLoading(false);
    }
  }, [token]);
  useEffect(() => {
    if (token) void load();
  }, [token, load]);

  const submit = async () => {
    if (!data) return;
    setBusy(true);
    setError(null);
    try {
      const res = await sapi.submitPublicFeedback(String(token), {
        ratings: data.requirements.map((r) => ({
          requirement_id: r.id,
          name: r.name,
          rating: ratings[r.id] ?? null,
          note: (notes[r.id] || '').trim(),
        })),
        strengths,
        concerns,
        observations: '',
        recommendation,
        comments,
        interview_date: data.interview_date,
      });
      setDone(res.message);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'That did not go through. Please try again.');
    } finally {
      setBusy(false);
    }
  };

  const hasContent =
    !!strengths.trim() || !!concerns.trim() || Object.values(ratings).some((v) => typeof v === 'number');

  if (loading) {
    return (
      <div className="shell" role="status" aria-live="polite">
        <div className="main-content" role="main" style={{ display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
          <div className="loading" aria-label="Loading the feedback form"><div className="spinner"></div></div>
        </div>
      </div>
    );
  }

  if (!data) {
    return (
      <PublicLinkGone title="This feedback link isn't available">
        It may have expired, been cancelled or already been used. Ask the person who sent it for a new link.
      </PublicLinkGone>
    );
  }

  const closed = done || data.status !== 'open';

  return (
    <div className="public-page">
      <PublicHeader organization={data.organization_name} />
      <PublicArt />
      <main className="public-main">
        <div>
          {closed ? (
            <div role="status">
              <h1>{done ? 'Thank you' : data.heading || 'Nothing to do here'}</h1>
              <p style={{ color: 'var(--text-secondary)', margin: 0 }}>{done || data.message}</p>
            </div>
          ) : data.stage === 'before' ? (
            <Prepare data={data} />
          ) : (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                void submit();
              }}
            >
              <h1>
                Your feedback on {data.candidate_name}
              </h1>
              <p className="public-lede">
                {interviewName(data.interview_type)} for {data.role_title}
                {data.interview_date ? ` · ${shortDate(data.interview_date)}` : ''}. Hi {firstName(data.reviewer_name)}: rate what you saw
                for each requirement, then give an overall recommendation. It goes straight to the hiring team.
              </p>

              {data.requirements.length > 0 && (
                <fieldset style={{ border: 'none', padding: 0, margin: '0 0 16px' }}>
                  <legend style={{ fontWeight: 500, marginBottom: '8px' }}>Requirements</legend>
                  {data.requirements.map((r) => (
                    <div key={r.id} className="public-req">
                      <div style={{ fontWeight: 500, marginBottom: '6px' }}>
                        {r.name}
                        {r.importance === 'must_have' && (
                          <span style={{ fontWeight: 400, fontSize: '13px', color: 'var(--text-secondary)' }}> · must-have</span>
                        )}
                      </div>
                      <div role="radiogroup" aria-label={`Rating for ${r.name}`} style={{ display: 'flex', flexWrap: 'wrap', gap: '6px' }}>
                        {Object.entries(data.rating_labels).map(([value, label]) => {
                          const n = Number(value);
                          const on = ratings[r.id] === n;
                          return (
                            <button
                              key={value}
                              type="button"
                              role="radio"
                              aria-checked={on}
                              className={on ? 'btn btn-primary' : 'btn btn-secondary'}
                              style={{ padding: '6px 12px', minHeight: '36px' }}
                              onClick={() => setRatings((m) => ({ ...m, [r.id]: on ? null : n }))}
                            >
                              {label}
                            </button>
                          );
                        })}
                        <span style={{ alignSelf: 'center', fontSize: '13px', color: 'var(--text-secondary)' }}>
                          Leave blank if it didn&apos;t come up
                        </span>
                      </div>
                      <label style={{ display: 'block', marginTop: '6px' }}>
                        <span className="sr-only">Note on {r.name}</span>
                        <input className="form-input"
                          type="text"
                          placeholder="What you saw (optional)"
                          value={notes[r.id] || ''}
                          maxLength={1000}
                          onChange={(e) => setNotes((m) => ({ ...m, [r.id]: e.target.value }))}
                          style={{ width: '100%' }}
                        />
                      </label>
                    </div>
                  ))}
                </fieldset>
              )}

              <label style={{ display: 'block', marginBottom: '10px' }}>
                <span style={{ display: 'block', fontWeight: 500, marginBottom: '4px' }}>Strengths</span>
                <textarea className="form-input" rows={3} value={strengths} maxLength={5000} onChange={(e) => setStrengths(e.target.value)} style={{ width: '100%' }} />
              </label>
              <label style={{ display: 'block', marginBottom: '10px' }}>
                <span style={{ display: 'block', fontWeight: 500, marginBottom: '4px' }}>Concerns</span>
                <textarea className="form-input" rows={3} value={concerns} maxLength={5000} onChange={(e) => setConcerns(e.target.value)} style={{ width: '100%' }} />
              </label>

              <fieldset style={{ border: 'none', padding: 0, margin: '0 0 10px' }}>
                <legend style={{ fontWeight: 500, marginBottom: '6px' }}>Overall recommendation</legend>
                {RECOMMENDATIONS.map((r) => (
                  <label key={r.value} style={{ display: 'flex', gap: '8px', alignItems: 'center', padding: '6px 0', cursor: 'pointer' }}>
                    <input type="radio" name="recommendation" value={r.value} checked={recommendation === r.value} onChange={() => setRecommendation(r.value)} />
                    {r.label}
                  </label>
                ))}
              </fieldset>

              <label style={{ display: 'block', marginBottom: '10px' }}>
                <span style={{ display: 'block', fontWeight: 500, marginBottom: '4px' }}>Anything else (optional)</span>
                <textarea className="form-input" rows={2} value={comments} maxLength={5000} onChange={(e) => setComments(e.target.value)} style={{ width: '100%' }} />
              </label>

              {error && <div role="alert" style={{ color: 'var(--color-danger)', margin: '8px 0' }}>{error}</div>}
              {!recommendation && (
                <p style={{ fontSize: '13px', color: 'var(--text-secondary)', margin: '0 0 8px' }}>
                  Choose an overall recommendation to send.
                </p>
              )}
              <button type="submit" className="btn btn-primary btn-lg" disabled={busy || !recommendation || !hasContent}>
                {busy ? 'Sending…' : 'Send feedback'}
              </button>
              <p style={{ fontSize: '13px', color: 'var(--text-secondary)', margin: '12px 0 0' }}>
                You can send this once. Treat what you saw about the candidate as confidential to the hiring team.
              </p>
            </form>
          )}
        </div>
      </main>
      <PublicFooter />
    </div>
  );
}

/** B-11: before the interview, the same link says when, where and what is still worth asking. */
function Prepare({ data }: { data: sapi.PublicFeedbackView }) {
  const url = data.where && /^https?:\/\//i.test(data.where) ? data.where : null;
  return (
    <div>
      <h1>Your interview with {data.candidate_name}</h1>
      <p className="public-lede">
        {interviewName(data.interview_type)} for {data.role_title}
      </p>
      {data.when && <p style={{ margin: '0 0 4px' }}><strong>When:</strong> {data.when}</p>}
      {data.where && (
        <p style={{ margin: '0 0 4px', overflowWrap: 'anywhere' }}>
          <strong>Where:</strong> {url ? <a href={url} target="_blank" rel="noopener noreferrer">{url}</a> : data.where}
        </p>
      )}
      {!!data.covers?.length && (
        <>
          <h2 style={{ margin: '32px 0 10px' }}>This interview should cover</h2>
          <ul style={{ margin: 0, paddingLeft: '20px' }}>
            {data.covers.map((name) => <li key={name}>{name}</li>)}
          </ul>
        </>
      )}
      {!data.covers?.length && data.requirements.length > 0 && (
        <>
          <h2 style={{ margin: '32px 0 10px' }}>What the role needs</h2>
          <ul style={{ margin: 0, paddingLeft: '20px' }}>
            {data.requirements.map((r) => <li key={r.id}>{r.name}{r.importance === 'must_have' ? ' (must-have)' : ''}</li>)}
          </ul>
        </>
      )}
      {data.questions?.length === 0 && !data.covers?.length && <p style={{ margin: '18px 0 0' }}>What we have so far covers these, so ask for the story behind the ones that matter most to you.</p>}
      {!!data.questions?.length && (
        <>
          <h2 style={{ margin: '32px 0 10px' }}>Worth asking</h2>
          <ul style={{ margin: 0, paddingLeft: '20px' }}>
            {data.questions.map((q) => (
              <li key={q.ask} style={{ marginBottom: '10px' }}>
                <div>{q.ask}</div>
                <div style={{ fontSize: '13px', color: 'var(--text-secondary)' }}>{q.why}</div>
              </li>
            ))}
          </ul>
        </>
      )}
      <p style={{ fontSize: '13px', color: 'var(--text-secondary)', margin: '18px 0 0' }}>
        Hi {firstName(data.reviewer_name)}. After the interview, this same link is where you leave your feedback.
      </p>
    </div>
  );
}

function shortDate(iso: string): string {
  const d = new Date(`${iso.slice(0, 10)}T00:00:00`);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

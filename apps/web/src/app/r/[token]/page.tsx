'use client';

/**
 * B-14: a hiring manager's view of one role's shortlist. Emailed by a recruiter,
 * no account. Evidence per requirement, then yes, no or a question. An answer is
 * an opinion for the recruiter; it decides nothing.
 */

import { useEffect, useState } from 'react';
import { useParams } from 'next/navigation';
import { PublicArt, PublicFooter, PublicHeader } from '@/components/public-frame';
import { PublicLinkGone } from '@/components/public-link-gone';
import { ShortlistPerson } from '@/components/shortlist-person';
import * as api from '@/lib/api';
import { firstName } from '@/lib/first-name';

type Person = api.PublicShortlist['people'][number];
type Answer = 'yes' | 'no' | 'question';
const SAID: Record<Answer, string> = { yes: 'You said yes.', no: 'You said no.', question: 'You asked a question.' };

function PersonCard({ token, person }: { token: string; person: Person }) {
  const [answer, setAnswer] = useState(person.answer);
  const [note, setNote] = useState(person.answer?.note ?? '');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const send = async (verdict: Answer) => {
    setBusy(true);
    setError(null);
    try {
      await api.answerPublicShortlist(token, { application_id: person.application_id, verdict, note: note.trim() });
      setAnswer({ verdict, note: note.trim(), reply: null });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'That did not go through. Please try again.');
    } finally {
      setBusy(false);
    }
  };
  const button = (verdict: Answer, text: string, name: string) => (
    <button
      type="button" aria-label={name} aria-pressed={answer?.verdict === verdict} disabled={busy || (verdict === 'question' && !note.trim())}
      className={answer?.verdict === verdict ? 'btn btn-primary' : 'btn btn-secondary'} onClick={() => void send(verdict)}
    >
      {text}
    </button>
  );
  return (
    <article className="public-person" aria-label={person.name}>
      <ShortlistPerson person={person} />
      <label style={{ display: 'block', margin: '20px 0 12px' }}>
        <span style={{ display: 'block', fontWeight: 500, marginBottom: '6px', fontSize: '14px' }}>Note or question (optional for yes and no)</span>
        <textarea aria-label={`Note or question about ${person.name}`} className="form-input" rows={2} maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} style={{ width: '100%' }} />
      </label>
      <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap', alignItems: 'center' }}>
        {button('yes', 'Yes', `Yes to ${person.name}`)}
        {button('no', 'No', `No to ${person.name}`)}
        {button('question', 'Ask', `Ask about ${person.name}`)}
        {answer && <span role="status" style={{ fontSize: '13px', color: 'var(--text-secondary)' }}>{SAID[answer.verdict]} You can change it.</span>}
      </div>
      {/* A note written after answering is not sent until they say so; say that, and give them the button. */}
      {answer && note.trim() !== (answer.note ?? '').trim() && (
        <div style={{ display: 'flex', gap: '8px', alignItems: 'center', marginTop: '8px', flexWrap: 'wrap' }}>
          <span style={{ fontSize: '13px', color: 'var(--color-warning, var(--text-secondary))' }}>Your note isn&apos;t sent yet.</span>
          <button type="button" className="btn btn-secondary btn-sm" disabled={busy} onClick={() => void send(answer.verdict)}>
            {`Send note about ${person.name}`}
          </button>
        </div>
      )}
      {answer?.reply && <p style={{ margin: '10px 0 0', fontSize: '14px' }}><strong>The hiring team replied:</strong> {answer.reply}</p>}
      {error && <div role="alert" style={{ color: 'var(--color-danger)', marginTop: '8px' }}>{error}</div>}
    </article>
  );
}

export default function ManagerShortlistPage() {
  const token = String(useParams<{ token: string }>().token);
  const [data, setData] = useState<api.PublicShortlist | null>(null);
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    let live = true;
    api.getPublicShortlist(token).then((d) => live && setData(d), () => undefined).finally(() => live && setLoading(false));
    return () => { live = false; };
  }, [token]);

  if (loading) {
    return (
      <div className="shell" role="status" aria-live="polite">
        <div className="main-content" role="main" style={{ display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
          <div className="loading" aria-label="Loading the shortlist"><div className="spinner"></div></div>
        </div>
      </div>
    );
  }
  if (!data || data.status !== 'open') {
    return (
      <PublicLinkGone title="This shortlist link isn't available">
        It may have expired, been closed, or the role may be filled. Ask the person who sent it for a new link.
      </PublicLinkGone>
    );
  }
  return (
    <div className="public-page">
      <PublicHeader organization={data.organization} />
      <PublicArt />
      <main className="public-main">
        <div>
          <h1>{data.role}: who should we go ahead with?</h1>
          <p className="public-lede">
            Hi {firstName(data.reviewer)}. Say yes, no or ask a question for each person. Your answer goes to the hiring team, who make the decision.
            Please keep what you read here confidential.
          </p>
        </div>
        {data.people.length === 0 && <p className="public-panel">Nobody is on the shortlist right now.</p>}
        {data.people.map((p) => <PersonCard key={p.application_id} token={token} person={p} />)}
      </main>
      <PublicFooter />
    </div>
  );
}

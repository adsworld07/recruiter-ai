'use client';

/**
 * A candidate's interview invitation (D26). Works only for an invitation a
 * recruiter approved and Recruiter AI sent. The candidate picks one of the offered
 * times or says none of them work; Recruiter AI cannot see anyone's calendar.
 */

import { useCallback, useEffect, useState } from 'react';
import { useParams } from 'next/navigation';
import { PublicArt, PublicFooter, PublicHeader } from '@/components/public-frame';
import { PublicLinkGone } from '@/components/public-link-gone';
import { interviewName } from '@/lib/interview-type';
import { CandidatePrivacyNotice } from '@/components/candidate-privacy-notice';
import * as api from '@/lib/api';

function localTime(iso: string): string {
  try {
    return new Date(iso).toLocaleString(undefined, { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', timeZoneName: 'short' });
  } catch {
    return iso;
  }
}

export default function InterviewInvitationPage() {
  const { token } = useParams<{ token: string }>();
  const [data, setData] = useState<api.PublicInterviewOut | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [choice, setChoice] = useState<string>('');
  const [noneWorkPicked, setNoneWork] = useState(false);
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setData(await api.getPublicInterview(String(token)));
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
    const noneWork = noneWorkPicked || data.slots.length === 0;
    setBusy(true);
    setError(null);
    try {
      setData(await api.respondPublicInterview(String(token), noneWork ? { none_work: true, note } : { slot_start: choice }));
    } catch (err) {
      // Reload first: it clears the message, and the times may have changed (someone else took one).
      await load();
      setChoice('');
      setError(err instanceof Error ? err.message : 'That did not go through. Please try again.');
    } finally {
      setBusy(false);
    }
  };

  if (loading) {
    return (
      <div className="shell" role="status" aria-live="polite">
        <div className="main-content" role="main" style={{ display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
          <div className="loading" aria-label="Loading your interview invitation"><div className="spinner"></div></div>
        </div>
      </div>
    );
  }

  if (!data) {
    return (
      <PublicLinkGone title="This interview link isn't available">
        It may have expired, or the interview may have changed. Reply to the email you received and the hiring team
        will send a new one.
      </PublicLinkGone>
    );
  }

  // With no times left, the only useful answer is when they are free.
  const noTimesLeft = data.slots.length === 0;
  const noneWork = noneWorkPicked || noTimesLeft;

  // Only translate the times when the reader's clock differs; otherwise it says the same thing twice.
  // (Compare wall-clock times, not zone names: browsers report aliases such as Asia/Calcutta.)
  const sameZone = [data.confirmed_start, ...data.slots.map((x) => x.start)]
    .filter((iso): iso is string => !!iso)
    .every((iso) => {
      const at = new Date(iso);
      try {
        return at.toLocaleString("en-US", { timeZone: data.timezone }) === at.toLocaleString("en-US");
      } catch {
        return false;
      }
    });

  return (
    <div className="public-page">
      <PublicHeader organization={data.organization_name} />
      <PublicArt />
      <main className="public-main">
        <div>
          <h1>
            {interviewName(data.interview_type)}: {data.role_title}{data.company_name && data.company_name !== data.organization_name ? ` at ${data.company_name}` : ""}
          </h1>
          <p className="public-lede">
            {data.candidate_name ? `Hi ${data.candidate_name}. ` : ''}
            {data.duration_minutes} minutes with {data.interviewer_name}. {data.status_text}
          </p>

          {data.status === 'confirmed' && data.confirmed_label && (
            <div role="status" className="public-panel">
              <div style={{ fontWeight: 500 }}>{data.confirmed_label}</div>
              {data.confirmed_start && !sameZone && (
                <div style={{ fontSize: '13px', color: 'var(--text-secondary)' }}>Your local time: {localTime(data.confirmed_start)}</div>
              )}
              {data.meeting_url && (
                <div style={{ marginTop: '6px' }}>
                  Join: <a href={data.meeting_url} target="_blank" rel="noreferrer">{data.meeting_url}</a>
                </div>
              )}
              {data.location && <div style={{ marginTop: '6px' }}>Where: {data.location}</div>}
              <a className="btn btn-secondary" href={api.publicInterviewIcsUrl(String(token))} download style={{ marginTop: '12px' }}>
                Add to my calendar
              </a>
              <p style={{ fontSize: '13px', color: 'var(--text-secondary)', margin: '10px 0 0' }}>
                Need to change it? Reply to the email you received and the hiring team will help.
              </p>
            </div>
          )}

          {data.said_none_work && (
            <div role="status" className="public-panel">
              Thanks. We&apos;ve told the hiring team none of these times work. They&apos;ll send new times.
            </div>
          )}

          {data.can_respond && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                void submit();
              }}
            >
              <fieldset style={{ border: 'none', padding: 0, margin: 0 }}>
                <legend style={{ fontWeight: 500, marginBottom: '8px' }}>{noTimesLeft ? 'When are you free?' : `Choose a time (${data.timezone})`}</legend>
                {data.slots.map((s) => (
                  <label key={s.start} className="public-choice">
                    <input type="radio" name="slot" value={s.start} checked={!noneWork && choice === s.start} onChange={() => { setChoice(s.start); setNoneWork(false); }} />
                    <span>
                      {s.label}
                      {!sameZone && (
                        <>
                          <br />
                          <span style={{ fontSize: '13px', color: 'var(--text-secondary)' }}>Your local time: {localTime(s.start)}</span>
                        </>
                      )}
                    </span>
                  </label>
                ))}
                {!noTimesLeft && <label className="public-choice">
                  <input type="radio" name="slot" value="none" checked={noneWork} onChange={() => setNoneWork(true)} />
                  <span>None of these times work for me</span>
                </label>}
                {noneWork && (
                  <div>
                    <label htmlFor="none-note" style={{ display: 'block', fontSize: '14px', margin: '4px 0' }}>When are you usually available? (optional)</label>
                    <textarea className="form-input" id="none-note" value={note} onChange={(e) => setNote(e.target.value)} maxLength={1000} rows={3} style={{ width: '100%' }} />
                  </div>
                )}
              </fieldset>
              {error && <div role="alert" style={{ color: 'var(--color-danger)', margin: '8px 0' }}>{error}</div>}
              <button type="submit" className="btn btn-primary btn-lg" disabled={busy || (!noneWork && !choice)} style={{ margin: '12px 0 24px' }}>
                {noneWork ? 'Send' : 'Confirm this time'}
              </button>
            </form>
          )}
          <CandidatePrivacyNotice employer={data.organization_name} />
        </div>
      </main>
      <PublicFooter />
    </div>
  );
}

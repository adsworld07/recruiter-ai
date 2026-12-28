'use client';

import { useState, useEffect, useRef } from 'react';
import { useParams } from 'next/navigation';
import { PublicArt, PublicFooter, PublicHeader } from '@/components/public-frame';
import { PublicLinkGone } from '@/components/public-link-gone';
import { CandidatePrivacyNotice } from "@/components/candidate-privacy-notice";

type ConversationTurn = {
  question: string;
  response: string;
};

type ScreeningData = {
  candidate_name: string;
  role_title: string;
  welcome_message?: string;
  context?: string;
  conversation_history: ConversationTurn[];
  current_question: string | null;
  is_complete: boolean;
  is_processing: boolean;
  organization_name?: string | null;
};

export default function CandidateScreeningPage() {
  const { token } = useParams();
  const [data, setData] = useState<ScreeningData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [response, setResponse] = useState('');
  const [submitting, setSubmitting] = useState(false);
  // A dead link (unknown, expired or used) can never be fixed by retrying.
  const [linkGone, setLinkGone] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);

  const fetchData = async () => {
    try {
      const res = await fetch(`/api/v1/s/${token}`);
      if (!res.ok) {
        setLinkGone(res.status === 404 || res.status === 410 || res.status === 403);
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || 'This link is not available.');
      }
      const json = await res.json();
      setData(json);
      setError(null);
      setLinkGone(false);
    } catch (err: any) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  // Initial fetch and polling
  useEffect(() => {
    if (token) {
      fetchData();
    }
  }, [token]);

  useEffect(() => {
    let interval: NodeJS.Timeout;
    if (data?.is_processing) {
      interval = setInterval(fetchData, 3000);
    }
    return () => {
      if (interval) clearInterval(interval);
    };
  }, [data?.is_processing]);

  useEffect(() => {
    if (scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [data?.conversation_history, data?.current_question, data?.is_processing]);

  const handleSubmit = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    if (submitting || !response.trim() || !data?.current_question) return;

    setSubmitting(true);
    setError(null);
    try {
      const res = await fetch(`/api/v1/s/${token}`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ response_text: response.trim() }),
      });

      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData.detail || 'Failed to submit response. Please click Retry.');
      }

      setResponse('');
      await fetchData();
    } catch (err: any) {
      setError(err.message || 'Network error submitting response. Please try again.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
      e.preventDefault();
      handleSubmit();
    }
  };

  if (loading && !data) {
    return (
      <div className="shell" role="status" aria-live="polite">
        <div className="main-content" role="main" style={{ display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
          <div className="loading" aria-label="Loading candidate screening session">
            <div className="spinner"></div>
          </div>
        </div>
      </div>
    );
  }

  if (error && !data) {
    return linkGone ? (
      <PublicLinkGone title="This link is no longer active">
        It may have expired or already been used. If you still want to answer, reply to the email you received and ask
        for a new link.
      </PublicLinkGone>
    ) : (
      <PublicLinkGone title="We couldn't load this page">
        <p style={{ margin: "0 0 16px" }}>{error}</p>
        <button type="button" onClick={fetchData} className="btn btn-secondary btn-sm">
          Try again
        </button>
      </PublicLinkGone>
    );
  }

  return (
    <div className="public-page">
      <PublicHeader organization={data?.organization_name}>
        <span>A question from the hiring team</span>
      </PublicHeader>
      <PublicArt />

      <main className="public-main">
        <h1>{data?.role_title}</h1>
        <p className="public-lede">
          Hi {data?.candidate_name}. {data?.welcome_message || data?.context || `Thank you for taking the time to share more about your experience for the ${data?.role_title || 'role'}.`}
          {data?.current_question && !data.is_complete && !data.is_processing
            ? ' Please answer the question below. It helps the hiring team understand your experience.' : ''}
        </p>

        {/* Conversation Area */}
        <div ref={scrollRef} aria-live="polite" style={{ display: 'flex', flexDirection: 'column', gap: '28px', paddingTop: '32px', borderTop: '1px solid var(--color-border-strong)' }}>
          {data?.conversation_history.map((turn, i) => (
            <div key={i}>
              <p className="public-question">{turn.question}</p>
              <p className="public-answer">{turn.response}</p>
            </div>
          ))}

          {/* Current Question */}
          {data?.current_question && <p className="public-question">{data.current_question}</p>}

          {/* Processing State */}
          {data?.is_processing && (
            <div role="status" style={{ display: 'flex', gap: '12px', alignItems: 'center', color: 'var(--text-secondary)' }}>
              <div className="spinner" style={{ width: '16px', height: '16px', borderTopColor: 'var(--color-text-primary)' }}></div>
              <span style={{ fontSize: '14px' }}>Reading your answer…</span>
            </div>
          )}

          {/* Complete State */}
          {data?.is_complete && (
            <div className="public-panel">
              <p style={{ fontWeight: 500 }}>Thank you, that’s everything</p>
              <p className="public-small" style={{ marginTop: '4px' }}>Your answer has been shared with the hiring team. You can close this page.</p>
            </div>
          )}
        </div>

          {/* Input Area */}
          {!data?.is_complete && !data?.is_processing && data?.current_question && (
            <div style={{ marginTop: '20px' }}>
              <form onSubmit={handleSubmit}>

                <textarea
                  id="screening-response-input"
                  rows={6}
                  className="form-input"
                  style={{ resize: 'vertical', marginBottom: '12px', width: '100%' }}
                  placeholder="Type your answer"
                  value={response}
                  onChange={(e) => setResponse(e.target.value)}
                  onKeyDown={handleKeyDown}
                  disabled={submitting}
                  required
                  aria-label="Your response to the question"
                />
                <CandidatePrivacyNotice employer={data.organization_name} />
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '12px' }}>
                  <span style={{ fontSize: '12px', color: 'var(--text-tertiary)' }}>
                    ⌘+Enter / Ctrl+Enter to send
                  </span>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
                    {error && (
                      <span role="alert" style={{ color: 'var(--negative)', fontSize: '13px' }}>
                        {error}
                      </span>
                    )}
                    <button
                      type="submit"
                      disabled={submitting || !response.trim()}
                      className="btn btn-primary btn-lg"
                      id="submit-response-btn"
                    >
                      {submitting ? 'Sending…' : 'Send answer'}
                    </button>
                  </div>
                </div>
              </form>
            </div>
          )}

      </main>
      <PublicFooter />
    </div>
  );
}

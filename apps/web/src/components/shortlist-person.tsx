/** One person on the client's shortlist page: evidence for each requirement, and pay only when the
 * recruiter shares it. The client's page and the recruiter's preview both use this. */

import { VERDICT } from '@/components/journey/candidate-story';
import { PAY_FIELDS } from '@/components/journey/pay-line';
import type * as api from '@/lib/api';

function stated(pay: NonNullable<api.PublicShortlist['people'][number]['pay']>): string {
  const fields = PAY_FIELDS.filter((f) => !pay.mentioned || f.key === 'notice_period').map((f) => `${f.label}: ${pay[f.key] ?? 'not stated'}`);
  return [...(pay.mentioned ? [`Pay: ${pay.mentioned}`] : []), ...fields].join(' · ');
}

export function ShortlistPerson({ person }: { person: api.PublicShortlist['people'][number] }) {
  return (
    <>
      <h2 className="title-serif" style={{ fontSize: "28px", margin: "0 0 8px" }}>{person.name}</h2>
      {person.now && <p style={{ margin: '0 0 6px', fontSize: '15px' }}>{person.now}</p>}
      <p style={{ margin: '0 0 16px', color: 'var(--text-secondary)' }}>{person.read}</p>
      {person.pay && (
        <p style={{ margin: '0 0 12px', fontSize: '14px' }}>{stated(person.pay)}</p>
      )}
      {person.requirements.map((r) => (
        <div key={r.name} className="public-req">
          <div style={{ display: 'flex', justifyContent: 'space-between', gap: '10px', flexWrap: 'wrap' }}>
            <span style={{ fontWeight: 500 }}>
              {r.name}
              {r.importance === 'must_have' && <span style={{ fontWeight: 400, fontSize: '13px', color: 'var(--text-secondary)' }}> · must-have</span>}
            </span>
            <span style={{ fontSize: '13px', fontWeight: 500, color: VERDICT[r.verdict].tone }}>{VERDICT[r.verdict].label}</span>
          </div>
          {r.note && <p style={{ margin: '6px 0 0', fontSize: '14px' }}>{r.note}</p>}
          {r.quotes.map((q) => (
            <blockquote key={q} style={{ margin: '8px 0 0', paddingLeft: '14px', borderLeft: '2px solid var(--color-border-strong)', color: 'var(--ink-2)', fontSize: '14px', overflowWrap: 'anywhere' }}>{q}</blockquote>
          ))}
          {r.ratings.length > 0 && (
            <div style={{ marginTop: '6px', fontSize: '13px', color: 'var(--text-secondary)' }}>{r.ratings.map((x) => `${x.interviewer}: ${x.label}`).join(' · ')}</div>
          )}
        </div>
      ))}
    </>
  );
}

/**
 * What happens to a candidate's data, shown wherever a candidate gives it
 * to us (G-15; D5: India, Digital Personal Data Protection Act 2023).
 * The employer decides; Recruiter AI processes the data on the employer's behalf.
 */
export function CandidatePrivacyNotice({ employer }: { employer?: string | null }) {
  const who = employer?.trim() || "the employer";
  return (
    <p
      data-testid="candidate-privacy-notice"
      style={{ fontSize: "12px", lineHeight: 1.5, color: "var(--color-text-tertiary)", margin: "12px 0" }}
    >
      By sending this, you share your details and what you write here with {who} for this role only. {who} uses Recruiter AI, which reads
      your resume and answers to help the hiring team review them; a person on the hiring team makes every
      decision, and nothing is decided automatically. If you agree to an interview being recorded, Recruiter AI may also read
      its transcript. Your data is stored in India; the AI service that reads it
      may process it outside India. You can ask {who} for a
      copy of your data, to correct it, or to delete it at any time, and they will act on it; deleting it also
      withdraws your application.
    </p>
  );
}

/**
 * The Recruiter AI mark: two square brackets holding a line of evidence, the way an editor
 * marks a quoted source. Drawn in the action colour with the marker behind the line.
 * The tile version (favicon, app icons, email) is in `public/recruiter-ai-mark.svg`.
 */
export function BrandMark({ size = 24, className = "brand-mark" }: { size?: number; className?: string }) {
  // Small, the brackets are drawn heavier or they disappear.
  const stroke = size <= 16 ? 3 : 2.5;
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" className={className} aria-hidden="true" focusable="false">
      <rect x="6.5" y="9" width="11" height="6" style={{ fill: "var(--marker-line)" }} />
      <path
        d="M8 3H3.5v18H8M16 3h4.5v18H16"
        style={{ stroke: "var(--action)" }}
        strokeWidth={stroke}
        strokeLinecap="square"
        strokeLinejoin="miter"
      />
    </svg>
  );
}

export const PRODUCT_NAME = "Recruiter AI";

export function Wordmark() {
  return (
    <span className="wordmark">
      Recruiter <span className="wordmark-product">AI</span>
    </span>
  );
}

export function BrandLockup({ href = "/" }: { href?: string }) {
  return (
    <a href={href} className="auth-brand" aria-label={`${PRODUCT_NAME} home`}>
      <BrandMark size={26} />
      <Wordmark />
    </a>
  );
}

/** A candidate's or client's page belongs to the recruiter's company; this small line says what runs it. */
export function PoweredBy() {
  return (
    <p className="powered-by">
      <BrandMark size={14} className="powered-by-mark" />
      <span>
        Powered by <Wordmark />
      </span>
    </p>
  );
}

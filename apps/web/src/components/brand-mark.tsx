import { useId } from "react";

/**
 * The Recruiter AI mark: an ink tile with a Twin Light edge, holding a tick over
 * a line of evidence. No letter. Same artwork as `public/recruiter-ai-mark.svg`
 * and `app/icon.svg`.
 *
 * At 16px and under the strokes are drawn heavier, or they disappear.
 *
 * One of the three components allowed to use Twin Light (colour-rule.test.ts).
 */
export function BrandMark({ size = 24, className = "brand-mark" }: { size?: number; className?: string }) {
  // Each mark on a page needs its own gradient id, or a hidden first copy would blank the rest.
  const light = `twin-light-${useId().replace(/[^a-zA-Z0-9_-]/g, "")}`;
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 104 104"
      fill="none"
      className={className}
      aria-hidden="true"
      focusable="false"
    >
      <defs>
        <linearGradient id={light} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" style={{ stopColor: "var(--twin-light-1)" }} />
          <stop offset="0.55" style={{ stopColor: "var(--twin-light-2)" }} />
          <stop offset="1" style={{ stopColor: "var(--twin-light-3)" }} />
        </linearGradient>
      </defs>
      <rect x="6" y="6" width="92" height="92" rx="25" fill={`url(#${light})`} />
      <rect x="14" y="14" width="76" height="76" rx="18" style={{ fill: "var(--ink)" }} />
      <path
        d="M32 46 L47 61 L73 33 M34 77 L70 77"
        style={{ stroke: "var(--paper)" }}
        strokeWidth={size <= 16 ? 10 : 7}
        fill="none"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

/** The product name (D49): "Recruiter" in 600, then "AI" in regular secondary ink. */
export const PRODUCT_NAME = "Recruiter AI";

export function Wordmark({ product = "AI" }: { product?: string | null }) {
  return (
    <span className="wordmark">
      <span className="wordmark-company">Recruiter</span>
      {product && <span className="wordmark-product"> {product}</span>}
    </span>
  );
}

export function BrandLockup({ href = "/" }: { href?: string }) {
  return (
    <a href={href} className="auth-brand" aria-label={`${PRODUCT_NAME} home`}>
      <BrandMark size={28} />
      <Wordmark />
    </a>
  );
}

/**
 * D51 (pending): a candidate's or client's page belongs to the recruiter's
 * company, which comes first; this small line in the footer says what runs it.
 */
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

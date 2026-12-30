import type { ReactNode } from "react";
import { BrandLockup } from "@/components/brand-mark";
import { Cited } from "@/components/cited";

/** Sign-in, register, password, invitation and email pages: the form, beside a worked example of evidence. */
export function AuthFrame({ children }: { children: ReactNode }) {
  return (
    <div className="auth-split">
      <div className="auth-side" role="main">
        <BrandLockup />
        {children}
      </div>
      <aside className="auth-show" aria-label="What Recruiter AI does">
        <p>Every assessment points to the line it came from.</p>
        <Specimen />
      </aside>
    </div>
  );
}

const EXAMPLE = [
  { name: "Runs production Postgres", verdict: "shown", label: "Shown", quote: "Moved a 4 TB Postgres cluster to a new region with no downtime." },
  { name: "Led an on-call rota", verdict: "partly", label: "Partly shown", quote: "Joined the platform on-call rota in 2023." },
  { name: "Has worked with Rust", verdict: "open", label: "Not settled yet", quote: null },
] as const;

/** An invented example, labelled as one. */
function Specimen() {
  return (
    <div className="specimen">
      {EXAMPLE.map((r) => (
        <div key={r.name} className="specimen-row">
          <div>
            {r.name}
            <small className={`verdict verdict--${r.verdict}`}>{r.label}</small>
          </div>
          {r.quote ? <Cited>{r.quote}</Cited> : <span className="evidence-none">Nothing on the resume settles this. You could ask.</span>}
        </div>
      ))}
      <p className="specimen-note">Example with an invented candidate. You make every decision.</p>
    </div>
  );
}

import type { ReactNode } from "react";
import { PoweredBy } from "@/components/brand-mark";

/**
 * A candidate or interviewer link that no longer works. Same card as the app's other
 * dead ends, but with no link into the recruiter app: whoever is reading this is not a user.
 */
export function PublicLinkGone({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="auth-page error-page" role="main">
      <div className="auth-card" role="alert">
        <h1>{title}</h1>
        <div className="subtitle">{children}</div>
      </div>
      <PoweredBy />
    </div>
  );
}

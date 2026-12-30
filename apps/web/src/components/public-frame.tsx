import type { ReactNode } from "react";
import { PoweredBy } from "@/components/brand-mark";

/**
 * The frame of a page a candidate, interviewer or client opens from a link. The recruiter's
 * company comes first; "Powered by Recruiter AI" is a small line in the footer. The product's
 * mark is never put beside the company's name, so nobody mistakes it for their logo.
 */
export function PublicHeader({ organization, width = 720, children }: { organization?: string | null; width?: number; children?: ReactNode }) {
  return (
    <header className="public-header">
      <div className="public-header-inner" style={{ maxWidth: width }}>
        <span className="public-org">{organization?.trim() || "The hiring team"}</span>
        {children}
      </div>
    </header>
  );
}

export function PublicFooter() {
  return (
    <footer className="public-footer">
      <PoweredBy />
    </footer>
  );
}

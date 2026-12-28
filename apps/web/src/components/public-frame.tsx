import type { ReactNode } from "react";
import { PoweredBy } from "@/components/brand-mark";
import { Texture } from "@/components/texture";

/**
 * The frame of a page a candidate, interviewer or client opens from a link
 * (D51, pending): the recruiter's company comes first, in plain ink, and a
 * small "Powered by Recruiter AI" sits in the footer. Recruiter AI's mark is never
 * put beside the company's name, so nobody mistakes it for their logo.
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

/** The band of painted grain under the header. Decoration only: it carries no mark and no words. */
export function PublicArt() {
  return <div className="public-art" aria-hidden="true"><Texture tone="stone" /></div>;
}

export function PublicFooter() {
  return (
    <footer className="public-footer">
      <PoweredBy />
    </footer>
  );
}

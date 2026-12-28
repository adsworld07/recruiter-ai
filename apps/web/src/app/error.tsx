"use client";

import Link from "next/link";
import { useEffect } from "react";
import { usePathname } from "next/navigation";
import { BrandLockup } from "@/components/brand-mark";
import { ReportProblem } from "@/components/report-problem";
import { useAuth } from "@/lib/auth-context";

/** Candidate-facing pages: no link into the recruiter app, no report form. */
const PUBLIC_PREFIXES = ["/s/", "/i/", "/f/", "/review/", "/jobs/", "/invite/", "/reset-password/", "/verify-email/"];

function digestOf(error: unknown): string | null {
  if (error && typeof error === "object" && "digest" in error && typeof error.digest === "string") {
    return error.digest;
  }
  return null;
}

export default function ErrorPage({ error, retry }: { error: unknown; retry: () => void }) {
  const pathname = usePathname() || "/";
  const { user } = useAuth();
  const isPublic = PUBLIC_PREFIXES.some((p) => pathname.startsWith(p));
  const digest = digestOf(error);

  useEffect(() => {
    console.error(error);
  }, [error]);

  return (
    <div className="auth-page error-page" role="main">
      <BrandLockup />
      <div className="auth-card">
        <h1>Something went wrong</h1>
        <p className="subtitle">
          This page couldn&apos;t load. Nothing you saved was lost.
          {isPublic ? " Try again in a few minutes." : " Try again, or tell us if it keeps happening."}
        </p>
        {digest && <p className="form-hint">Reference: {digest}</p>}
        <div className="error-page-actions">
          <button type="button" className="btn btn-primary btn-sm" onClick={() => retry()}>
            Try again
          </button>
          {!isPublic && (
            <Link href="/" className="btn btn-ghost btn-sm">
              Go to Recruiter AI
            </Link>
          )}
          {!isPublic && user && <ReportProblem className="btn btn-ghost btn-sm" />}
        </div>
      </div>
    </div>
  );
}

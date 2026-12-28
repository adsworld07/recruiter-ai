import Link from "next/link";
import { BrandLockup } from "@/components/brand-mark";

export const metadata = { title: "Page not found" };

export default function NotFound() {
  return (
    <div className="auth-page error-page" role="main">
      <BrandLockup />
      <div className="auth-card">
        <h1>Page not found</h1>
        <p className="subtitle">
          This link doesn&apos;t lead anywhere. It may be mistyped, or what it pointed to was removed.
        </p>
        <div className="error-page-actions">
          <Link href="/" className="btn btn-primary btn-sm">
            Go to Recruiter AI
          </Link>
        </div>
      </div>
    </div>
  );
}

"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import { useAuth } from "@/lib/auth-context";
import { EmptyState } from "@/components/ui/state";

/** Recruiter AI staff only. Customers who land here see a plain not-found, like the API gives them. */
export function AdminGate({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  if (!user) return null;
  if (!user.platform_role) {
    return (
      <EmptyState
        title="Page not found"
        description="This link doesn't lead anywhere. It may be mistyped, or what it pointed to was removed."
        action={<Link href="/" className="btn btn-primary btn-sm">Go home</Link>}
      />
    );
  }
  return <>{children}</>;
}

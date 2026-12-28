import type { Metadata } from "next";
import type { ReactNode } from "react";

/** A personal survey link: never indexed (also disallowed in robots.txt). */
export const metadata: Metadata = { title: "Check our test labels · Recruiter AI", robots: { index: false, follow: false } };

export default function ReviewLayout({ children }: { children: ReactNode }) {
  return children;
}

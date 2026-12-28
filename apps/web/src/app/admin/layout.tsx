import type { Metadata } from "next";

// D49: the staff dashboard is company-level (it spans workspaces and, later,
// products), so its tab says "Recruiter AI", not a product name.
export const metadata: Metadata = { title: { absolute: "Admin · Recruiter AI" } };

export default function AdminLayout({ children }: { children: React.ReactNode }) {
  return children;
}

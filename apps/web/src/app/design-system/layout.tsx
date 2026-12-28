import type { Metadata } from "next";

// The component showcase stays available (it holds no data), but search
// engines should not list it on a customer-facing domain.
export const metadata: Metadata = {
  title: "Design system",
  robots: { index: false, follow: false },
};

export default function DesignSystemLayout({ children }: { children: React.ReactNode }) {
  return <main>{children}</main>;
}

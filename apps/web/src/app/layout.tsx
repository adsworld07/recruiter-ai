import type { Metadata, Viewport } from "next";
import { IBM_Plex_Mono, IBM_Plex_Sans, Schibsted_Grotesk } from "next/font/google";
import "./globals.css";
import { AuthProvider } from "@/lib/auth-context";
import { ToastProvider } from "@/components/ui/toast";
import { COLOURS } from "./design-system/tokens";

// Schibsted Grotesk for headings, IBM Plex Sans for everything else, IBM Plex Mono for counts
// and shortcuts. latin-ext: names are international.
const head = Schibsted_Grotesk({ subsets: ["latin", "latin-ext"], weight: ["600", "700"], variable: "--font-head", display: "swap" });
const body = IBM_Plex_Sans({ subsets: ["latin", "latin-ext"], weight: ["400", "500", "600"], variable: "--font-body", display: "swap" });
const code = IBM_Plex_Mono({ subsets: ["latin"], weight: ["500", "600"], variable: "--font-code", display: "swap" });

export const metadata: Metadata = {
  title: { default: "Recruiter AI", template: "%s · Recruiter AI" },
  applicationName: "Recruiter AI",
  description: "Recruiter AI reads every candidate against the role and quotes the evidence behind each assessment. People make the decisions.",
};

export const viewport: Viewport = {
  themeColor: COLOURS.panel,
  width: "device-width",
  initialScale: 1,
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" className={`${head.variable} ${body.variable} ${code.variable}`}>
      <body>
        <AuthProvider>
          <ToastProvider>{children}</ToastProvider>
        </AuthProvider>
      </body>
    </html>
  );
}

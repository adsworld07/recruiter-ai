import type { Metadata, Viewport } from "next";
import { Geist, Geist_Mono, Newsreader } from "next/font/google";
import "./globals.css";
import { AuthProvider } from "@/lib/auth-context";
import { ToastProvider } from "@/components/ui/toast";
import { COLOURS } from "./design-system/tokens";

// D87: Newsreader for page titles and key names, Geist for everything else, Geist Mono for
// counts. latin-ext: names are international.
const newsreader = Newsreader({ subsets: ["latin", "latin-ext"], variable: "--font-serif", display: "swap", axes: ["opsz"], weight: "variable" });
const geist = Geist({ subsets: ["latin", "latin-ext"], variable: "--font-sans-face", display: "swap" });
const geistMono = Geist_Mono({ subsets: ["latin"], variable: "--font-mono-face", display: "swap" });

export const metadata: Metadata = {
  // D49: the app's screens say the product's name, "Recruiter AI".
  title: { default: "Recruiter AI", template: "%s · Recruiter AI" },
  applicationName: "Recruiter AI",
  description: "Recruiter AI: your recruiter Twin. Describe the role; your Twin reads every candidate and shows you the evidence.",
};

export const viewport: Viewport = {
  themeColor: COLOURS.paper,
  width: "device-width",
  initialScale: 1,
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" className={`${newsreader.variable} ${geist.variable} ${geistMono.variable}`}>
      <body>
        <AuthProvider>
          <ToastProvider>{children}</ToastProvider>
        </AuthProvider>
      </body>
    </html>
  );
}

import { headers } from "next/headers";

/** The public origin this request was served on (behind the load balancer),
 * for absolute URLs in the sitemap and robots.txt. APP_URL wins when set. */
export async function siteOrigin(): Promise<string> {
  const configured = process.env.APP_URL || process.env.NEXT_PUBLIC_APP_URL;
  if (configured) return configured.replace(/\/$/, "");
  const h = await headers();
  const host = h.get("x-forwarded-host") || h.get("host") || "localhost:3000";
  const proto = h.get("x-forwarded-proto") || (host.startsWith("localhost") ? "http" : "https");
  return `${proto}://${host}`;
}

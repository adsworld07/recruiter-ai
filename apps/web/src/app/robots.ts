import type { MetadataRoute } from "next";
import { siteOrigin } from "@/lib/site-origin";

/** D31: job pages are public and should be found; personal links (screening,
 * interview, feedback, invitations, password resets) must never be indexed. */
export default async function robots(): Promise<MetadataRoute.Robots> {
  const origin = await siteOrigin();
  return {
    rules: {
      userAgent: "*",
      allow: ["/jobs/"],
      disallow: ["/f/", "/i/", "/r/", "/review/", "/s/", "/invite/", "/reset-password", "/verify-email", "/admin", "/goals", "/settings"],
    },
    sitemap: `${origin}/sitemap.xml`,
  };
}

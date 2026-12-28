import type { MetadataRoute } from "next";
import { siteOrigin } from "@/lib/site-origin";

// The same API the server reaches through /api (next.config.ts rewrites).
const API = process.env.API_INTERNAL_URL || process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";

/** D31: every open job page, so search engines (and Google for Jobs) find new
 * postings within hours instead of waiting for a link. */
export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  const origin = await siteOrigin();
  try {
    const res = await fetch(`${API}/v1/public/jobs-sitemap`, { cache: "no-store" });
    if (!res.ok) return [];
    const jobs = (await res.json()) as { slug: string; updated_at: string }[];
    return jobs.map((j) => ({
      url: `${origin}/jobs/${encodeURIComponent(j.slug)}`,
      lastModified: new Date(j.updated_at),
      changeFrequency: "daily",
    }));
  } catch {
    return [];
  }
}

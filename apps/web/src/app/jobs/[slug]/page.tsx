import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { cache } from "react";
import type * as api from "@/lib/api";
import { PublicJobView } from "@/components/public-job-view";
import { previewText } from "@/lib/job-labels";
import { siteOrigin } from "@/lib/site-origin";
import { PublicJobClient } from "./public-job-client";

// The same API the browser reaches through /api (next.config.ts rewrites).
const API = process.env.API_INTERNAL_URL || process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";

type Loaded = { job: api.PublicJobView } | { missing: true } | { unavailable: true };

/** Rendered on the server so a shared link shows the role (title, preview) and
 * an unknown link is a real 404. Fetched once per request for both uses. */
const loadJob = cache(async (slug: string): Promise<Loaded> => {
  try {
    const res = await fetch(`${API}/v1/public/jobs/${encodeURIComponent(slug)}`, { cache: "no-store" });
    if (res.status === 404) return { missing: true };
    if (!res.ok) return { unavailable: true };
    return { job: (await res.json()) as api.PublicJobView };
  } catch {
    return { unavailable: true };
  }
});

export async function generateMetadata({ params }: { params: Promise<{ slug: string }> }): Promise<Metadata> {
  const { slug } = await params;
  const loaded = await loadJob(slug);
  if (!("job" in loaded)) return { title: { absolute: "Apply" } };
  const { job } = loaded;
  const where = job.company_name || job.organization_name;
  const company = where ? ` at ${where}` : "";
  const title = `${job.public_title}${company}`;
  const description = previewText(job.public_description) || `Apply for ${job.public_title}${company}.`;
  // D31: every tracked link (?src=linkedin, ?src=naukri ...) is the SAME job. The
  // canonical URL tells Google so, so one job is one Google for Jobs listing.
  const canonical = `${await siteOrigin()}/jobs/${encodeURIComponent(job.slug || slug)}`;
  return {
    title: { absolute: title },
    description,
    alternates: { canonical },
    openGraph: { title, description, type: "website", url: canonical },
    twitter: { card: "summary", title, description },
    robots: job.is_closed ? { index: false } : undefined,
  };
}

export default async function PublicJobPage({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = await params;
  const loaded = await loadJob(slug);
  if ("missing" in loaded) notFound();
  if ("unavailable" in loaded) return <PublicJobClient />;
  const structured = loaded.job.structured_data;
  return (
    <>
      {structured && (
        // D31: schema.org/JobPosting, read by Google for Jobs and Indeed. "<" is
        // escaped so text in the description can never close the script tag.
        <script
          type="application/ld+json"
          dangerouslySetInnerHTML={{ __html: JSON.stringify(structured).replace(/</g, "\\u003c") }}
        />
      )}
      <PublicJobView job={{ ...loaded.job, slug: loaded.job.slug || slug }} />
    </>
  );
}

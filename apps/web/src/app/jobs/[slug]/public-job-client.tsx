"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import * as api from "@/lib/api";
import { PublicJobView } from "@/components/public-job-view";

/** Client-side loader: used when the server could not reach the API while rendering. */
export function PublicJobClient() {
  const params = useParams();
  const slug = params.slug as string;

  const [job, setJob] = useState<api.PublicJobView | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    async function load() {
      try {
        const data = await api.getPublicJob(slug);
        setJob(data);
      } catch (err: any) {
        if (err.status === 404) {
          setError("This job listing is not available.");
        } else {
          setError(err.message || "Failed to load job listing.");
        }
      } finally {
        setLoading(false);
      }
    }
    load();
  }, [slug]);

  if (loading) {
    return (
      <div style={{ display: "flex", justifyContent: "center", alignItems: "center", minHeight: "100vh" }}>
        <div style={{ color: "var(--color-text-tertiary)" }}>Loading...</div>
      </div>
    );
  }

  if (error || !job) {
    return (
      <div className="auth-page error-page" role="main">
        <div className="auth-card">
          <h1>This job isn&apos;t available</h1>
          <p className="subtitle">{error || "It may have been filled or closed."}</p>
        </div>
      </div>
    );
  }

  return <PublicJobView job={{ ...job, slug: job.slug || slug }} />;
}

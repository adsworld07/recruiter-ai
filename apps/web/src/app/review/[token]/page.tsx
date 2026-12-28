"use client";

/**
 * The recruiter label review link (design 2026-12-21, approved 2026-12-22). No
 * sign-in. A recruiter answers blind about five synthetic candidates, then sees
 * Claude's draft label for each item and says whether they agree.
 */

import { useParams } from "next/navigation";
import { LabelReviewSurvey } from "@/components/label-review/survey";

export default function LabelReviewPage() {
  const token = String(useParams<{ token: string }>().token);
  return <LabelReviewSurvey token={token} />;
}

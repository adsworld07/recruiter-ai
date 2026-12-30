"use client";

/**
 * "Since you were last here": what the assistant did since the recruiter last
 * looked, counted from the record (GET /v1/twin-since). Up to three counts in
 * the counting face, each with one plain line; the assistant glyph marks whose
 * they are. While the assistant is really working (`working`, from the same
 * open reading jobs as Home's "Now:" line) the working line runs across the top.
 *
 * Nothing on a first visit (D44: there is no "since" yet) and nothing if the
 * count cannot be fetched. When nothing happened: one quiet line, not a card.
 * On Home it is a card; on a role page the same words sit on one line.
 */

import Link from "next/link";
import { useEffect, useId, useState } from "react";
import * as api from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import { SINCE_SHOWN, sinceItems, takeLastVisit } from "@/lib/assistant-since";
import { AssistantGlyph } from "@/components/assistant-glyph";
import { AssistantWorkingLine } from "@/components/assistant-working-line";

interface Props {
  hiringGoalId?: string;
  /** Home: the live roles, whose Assistant tabs hold the full record. */
  roles?: { id: string; title: string }[];
  variant?: "card" | "line";
  className?: string;
  /** Change it to count again from the same last visit (Home does, when the reading it showed is done). */
  refresh?: number;
  /** True only while the assistant is really working (open reading jobs): shows the working line. */
  working?: boolean;
}

export function AssistantSinceLine({ hiringGoalId, roles = [], variant = hiringGoalId ? "line" : "card", className, refresh = 0, working = false }: Props) {
  const { user } = useAuth();
  const [since, setSince] = useState<api.AssistantSince | null>(null);
  const [all, setAll] = useState(false);
  const headingId = useId();
  const userId = user?.user_id;
  useEffect(() => {
    if (!userId) return;
    const before = takeLastVisit(userId, hiringGoalId ? `role.${hiringGoalId}` : "home");
    if (!before) return;
    let live = true;
    api.getAssistantSince(before, hiringGoalId).then((t) => live && setSince(t), () => undefined);
    return () => { live = false; };
    // `refresh` asks again for the same visit (takeLastVisit answers once per page load), e.g. when reading finishes.
  }, [userId, hiringGoalId, refresh]);
  // Nothing to count yet (a first visit, or the count failed): the working line alone, while there is work.
  if (!since) {
    if (!working) return null;
    return variant === "card" ? <AssistantWorkingLine working /> : <div className={className}><AssistantWorkingLine working className="assistant-since-line-working" /></div>;
  }

  const items = sinceItems(since);
  const title = since.clamped ? "In the last 90 days" : "Since you were last here";
  if (items.length === 0) {
    return (
      <div className={className}>
        <AssistantWorkingLine working={working} className={variant === "card" ? undefined : "assistant-since-line-working"} />
        <p className="assistant-since-quiet">Nothing new since you were last here.</p>
      </div>
    );
  }
  const shown = all ? items : items.slice(0, SINCE_SHOWN);

  // The full record: a role's Assistant tab. On Home, "See everything I did" opens every count and points to each role's tab.
  const seeAll = hiringGoalId ? (
    <Link href={`/goals/${hiringGoalId}?tab=assistant`} className="assistant-since-more">See everything I did</Link>
  ) : (
    <button type="button" className="assistant-since-more" aria-expanded={all} onClick={() => setAll((v) => !v)}>
      {all ? "Show less" : "See everything I did"}
    </button>
  );

  if (variant === "line") {
    return (
      <div className={className}>
      <AssistantWorkingLine working={working} className="assistant-since-line-working" />
      <p className="assistant-since assistant-since-line">
        <AssistantGlyph />
        <span>
          <span className="assistant-since-label">{title}:</span>{" "}
          {shown.map((i) => (
            <span key={i.key} className="assistant-since-item">
              <span className="assistant-count">{i.count}</span> {i.line}{" "}
            </span>
          ))}
          {seeAll}
        </span>
      </p>
      </div>
    );
  }

  return (
    <section className={`assistant-since-card ${className ?? ""}`} aria-labelledby={headingId}>
      <AssistantWorkingLine working={working} className="assistant-since-working" />
      <h2 id={headingId} className="assistant-since-title">
        <AssistantGlyph />
        {title}
      </h2>
      <ul className="assistant-since-list">
        {shown.map((i) => (
          <li key={i.key}>
            <span className="assistant-count assistant-since-count">{i.count}</span>
            <span className="assistant-since-words">{i.line}</span>
          </li>
        ))}
      </ul>
      {all && roles.length > 0 && (
        <p className="assistant-since-roles">
          Every step is on each role&apos;s Assistant tab:{" "}
          {roles.map((r, n) => (
            <span key={r.id}>
              {n > 0 && ", "}
              <Link href={`/goals/${r.id}?tab=assistant`}>{r.title}</Link>
            </span>
          ))}
          .
        </p>
      )}
      {(items.length > SINCE_SHOWN || roles.length > 0) && <div className="assistant-since-foot">{seeAll}</div>}
    </section>
  );
}

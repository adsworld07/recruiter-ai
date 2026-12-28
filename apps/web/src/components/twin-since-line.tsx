"use client";

/**
 * "Since you were last here" (D48): what the Twin did since the recruiter last
 * looked, counted from the record (GET /v1/twin-since). Up to three counts in
 * Geist Mono, in ink, each with one plain line; the Twin glyph marks whose
 * they are (D59). While the Twin is really working (`working`, from the same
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
import { SINCE_SHOWN, sinceItems, takeLastVisit } from "@/lib/twin-since";
import { TwinGlyph } from "@/components/twin-glyph";
import { TwinWorkingLine } from "@/components/twin-working-line";

interface Props {
  hiringGoalId?: string;
  /** Home: the live roles, whose Twin tabs hold the full record. */
  roles?: { id: string; title: string }[];
  variant?: "card" | "line";
  className?: string;
  /** Change it to count again from the same last visit (Home does, when the reading it showed is done). */
  refresh?: number;
  /** True only while the Twin is really working (open reading jobs): shows the working line. */
  working?: boolean;
}

export function TwinSinceLine({ hiringGoalId, roles = [], variant = hiringGoalId ? "line" : "card", className, refresh = 0, working = false }: Props) {
  const { user } = useAuth();
  const [since, setSince] = useState<api.TwinSince | null>(null);
  const [all, setAll] = useState(false);
  const headingId = useId();
  const userId = user?.user_id;
  useEffect(() => {
    if (!userId) return;
    const before = takeLastVisit(userId, hiringGoalId ? `role.${hiringGoalId}` : "home");
    if (!before) return;
    let live = true;
    api.getTwinSince(before, hiringGoalId).then((t) => live && setSince(t), () => undefined);
    return () => { live = false; };
    // `refresh` asks again for the same visit (takeLastVisit answers once per page load), e.g. when reading finishes.
  }, [userId, hiringGoalId, refresh]);
  // Nothing to count yet (a first visit, or the count failed): the working line alone, while there is work.
  if (!since) {
    if (!working) return null;
    return variant === "card" ? <TwinWorkingLine working /> : <div className={className}><TwinWorkingLine working className="twin-since-line-working" /></div>;
  }

  const items = sinceItems(since);
  const title = since.clamped ? "In the last 90 days" : "Since you were last here";
  if (items.length === 0) {
    return (
      <div className={className}>
        <TwinWorkingLine working={working} className={variant === "card" ? undefined : "twin-since-line-working"} />
        <p className="twin-since-quiet">Nothing new since you were last here.</p>
      </div>
    );
  }
  const shown = all ? items : items.slice(0, SINCE_SHOWN);

  // The full record: a role's Twin tab. On Home, "See everything I did" opens every count and points to each role's tab.
  const seeAll = hiringGoalId ? (
    <Link href={`/goals/${hiringGoalId}?tab=twin`} className="twin-since-more">See everything I did</Link>
  ) : (
    <button type="button" className="twin-since-more" aria-expanded={all} onClick={() => setAll((v) => !v)}>
      {all ? "Show less" : "See everything I did"}
    </button>
  );

  if (variant === "line") {
    return (
      <div className={className}>
      <TwinWorkingLine working={working} className="twin-since-line-working" />
      <p className="twin-since twin-since-line">
        <TwinGlyph />
        <span>
          <span className="twin-since-label">{title}:</span>{" "}
          {shown.map((i) => (
            <span key={i.key} className="twin-since-item">
              <span className="twin-count">{i.count}</span> {i.line}{" "}
            </span>
          ))}
          {seeAll}
        </span>
      </p>
      </div>
    );
  }

  return (
    <section className={`twin-since-card ${className ?? ""}`} aria-labelledby={headingId}>
      <TwinWorkingLine working={working} className="twin-since-working" />
      <h2 id={headingId} className="twin-since-title">
        <TwinGlyph size={16} />
        {title}
      </h2>
      <ul className="twin-since-list">
        {shown.map((i) => (
          <li key={i.key}>
            <span className="twin-count twin-since-count">{i.count}</span>
            <span className="twin-since-words">{i.line}</span>
          </li>
        ))}
      </ul>
      {all && roles.length > 0 && (
        <p className="twin-since-roles">
          Every step is on each role&apos;s Twin tab:{" "}
          {roles.map((r, n) => (
            <span key={r.id}>
              {n > 0 && ", "}
              <Link href={`/goals/${r.id}?tab=twin`}>{r.title}</Link>
            </span>
          ))}
          .
        </p>
      )}
      {(items.length > SINCE_SHOWN || roles.length > 0) && <div className="twin-since-foot">{seeAll}</div>}
    </section>
  );
}

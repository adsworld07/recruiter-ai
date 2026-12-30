/**
 * A person's next step, drawn the same way everywhere (assistant-voice brief,
 * 2026-12-20): what the assistant already did, led by the assistant glyph (no glyph
 * when it was someone else's doing), then the one thing left, in full-strength text.
 * The words themselves come from
 * `lib/needs-you-words.ts`, the one place they are written.
 */
import type { ReactNode } from "react";
import { AssistantGlyph } from "@/components/assistant-glyph";
import type { CanonicalCandidate } from "@/lib/canonical-state";
import { needsYouWords, type NeedsYouWords } from "@/lib/needs-you-words";

/** The words for one candidate's next step. Without a server step, the line the page already had. */
export function candidateWords(c: Pick<CanonicalCandidate, "nextStep" | "displayName" | "lastActivityText">): NeedsYouWords {
  return c.nextStep ? needsYouWords(c.nextStep, { name: c.displayName, count: 1 }) : { did: null, next: c.lastActivityText || null };
}

export function StepWords({ words, stacked = false }: { words: NeedsYouWords; stacked?: boolean }) {
  return (
    <span className={`step-words${stacked ? " step-words--stacked" : ""}`}>
      {words.did && (words.by === "others" ? <span className="step-did">{words.did}</span> : <AssistantDid className="step-did">{words.did}</AssistantDid>)}
      {words.did && words.next && !stacked && " "}
      {words.next && <span className="step-next">{words.next}</span>}
    </span>
  );
}

/** A line saying what the assistant did: the glyph, then the words. */
export function AssistantDid({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <span className={`assistant-line assistant-did${className ? ` ${className}` : ""}`}>
      <AssistantGlyph />
      <span>{children}</span>
    </span>
  );
}

/** Which people need the recruiter, said once and short (amber means only this). */
export function NeedsYouMarker() {
  return <span className="needs-marker">Needs you</span>;
}

/** In a list: that they need you, and for what, in the two or three words of the step's own button. */
export function NeedsYouFor({ action }: { action?: string | null }) {
  return <><NeedsYouMarker />{action && <span className="step-next"> {action}</span>}</>;
}

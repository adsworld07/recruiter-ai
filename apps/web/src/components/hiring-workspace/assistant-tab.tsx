"use client";

import { CanonicalCandidate, statusLabel, statusTone } from "@/lib/canonical-state";
import { countIn } from "@/lib/candidate-views";
import { DoneByAssistant } from "./done-by-assistant";
import { StepWords, candidateWords } from "@/components/step-words";
import { needsYou } from "./needs-you-panel";
import * as api from "@/lib/api";
import { CheckCircle2, UploadCloud, Link2 } from "lucide-react";
import { copyText } from "@/lib/clipboard";
import { useToast } from "@/components/ui/toast";
import { useAssistantChat } from "@/components/search-room-assistant/hooks/use-assistant-chat";
import { AssistantMessage } from "@/components/search-room-assistant/assistant-message";
import { AssistantInput } from "@/components/search-room-assistant/assistant-input";
import { AssistantEmptyState } from "@/components/search-room-assistant/assistant-empty-state";
import { AssistantGlyph } from "@/components/assistant-glyph";

interface AssistantTabProps {
  goal: api.HiringGoalOut;
  candidates: CanonicalCandidate[];
  onSelectCandidate: (candidateId: string) => void;
  onNavigateToCandidates: (filterId?: string) => void;
}

function getTimeAgo(dateStr: string): string {
  const diff = Date.now() - new Date(dateStr).getTime();
  const mins = Math.floor(diff / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  return `${Math.floor(hrs / 24)}d ago`;
}

export function AssistantTab({
  goal,
  candidates,
  onSelectCandidate,
  onNavigateToCandidates,
}: AssistantTabProps) {
  // Chat hook for Section 4
  const { state: chatState, sendMessage, scrollRef } = useAssistantChat(goal.id);
  const { showToast } = useToast();
  const publicUrl =
    goal.public_job?.status === "published" && goal.public_job?.slug && typeof window !== "undefined"
      ? `${window.location.origin}/jobs/${goal.public_job.slug}`
      : null;
  const copyJobLink = async () => {
    if (!publicUrl) return;
    if (await copyText(publicUrl)) showToast("Job link copied", "success");
    else showToast(`Could not copy. The link is ${publicUrl}`, "error");
  };

  // Derived counts from actual state
  // The assistant's view of everyone it has read, whatever was decided since.
  const strong = countIn(candidates, "recommended");
  const investigating = countIn(candidates, "investigating");
  const notMatch = countIn(candidates, "not_match");
  const toJudge = candidates.filter((c) => !c.decision && c.judgment === "Recruiter Review").length;
  const stillOpen = countIn(candidates, "still_open");
  const reading = candidates.filter((c) => c.judgment === "Processing").length;
  const read = candidates.filter((c) => !["Processing", "Not yet applied", "Not read", "Couldn't read"].includes(c.judgment)).length;
  const numAttention = candidates.filter((c) => c.needsAttention).length;

  /* One honest sentence: where everyone is, then what needs the recruiter. */
  const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
  const whereParts: string[] = [];
  if (strong > 0) whereParts.push(`${plural(strong, "strong match", "strong matches")}`);
  if (investigating > 0) whereParts.push(`${plural(investigating, "possible match", "possible matches")}`);
  if (toJudge > 0) whereParts.push(`${toJudge} for you to judge`);
  if (stillOpen > 0) whereParts.push(`${stillOpen} still open`);
  if (notMatch > 0) whereParts.push(`${notMatch} not a match`);
  const unread = candidates.filter((c) => !c.decision && c.judgment === "Couldn't read").length;
  if (unread > 0) whereParts.push(`${unread} I couldn't read`);
  if (reading > 0) whereParts.push(`${reading} still reading`);
  const where = whereParts.length
    ? `${whereParts.slice(0, -1).join(", ")}${whereParts.length > 1 ? " and " : ""}${whereParts[whereParts.length - 1]}`
    : "";
  const assistantReadText =
    candidates.length === 0
      ? "No candidates yet. Add resumes or share the job link and I will start reading."
      : read === 0 && reading > 0
      ? `I'm reading ${plural(reading, "candidate")}.`
      : `I've read ${plural(read, "candidate")}${where ? `: ${where}` : ""}.`;
  const hiringParts = (
    [["shortlisted", "shortlisted"], ["interviewing", "interviewing"], ["offer", "with an offer"], ["hired", "hired"]] as const
  ).flatMap(([view, word]) => { const n = countIn(candidates, view); return n > 0 ? [`${n} ${word}`] : []; });
  const hiringText = hiringParts.length ? `In hiring: ${hiringParts.join(", ")}.` : "";
  const assistantReadNext =
    numAttention > 0 ? `${plural(numAttention, "person needs", "people need")} you.` : "Nothing needs you right now.";

  const attentionCandidates = needsYou(candidates);
  const attentionIds = new Set(attentionCandidates.map((c) => c.id));
  const recentCandidates = [...candidates]
    .filter((c) => !attentionIds.has(c.id))
    .sort(
      (a, b) =>
        new Date(b.updatedAt).getTime() - new Date(a.updatedAt).getTime()
    )
    .slice(0, 5);

  return (
    <div
      id="tabpanel-assistant"
      role="tabpanel"
      aria-labelledby="tab-assistant"
      className="hw-assistant-container"
    >
      <div className="hw-assistant-col">
      {candidates.length === 0 ? (
        /* ── First run: the only useful thing to do is get candidates in ── */
        <section className="hw-section" aria-labelledby="section-get-started">
          <div className="hw-start-card">
            <h2 id="section-get-started" className="hw-start-title">Get candidates in front of the assistant</h2>
            <p className="hw-start-text">
              The assistant reads each resume against the requirements you confirmed and quotes the evidence it finds.
              Nobody is contacted or turned away without you.
            </p>
            <div className="hw-start-actions">
              <button type="button" className="btn btn-primary" onClick={() => onNavigateToCandidates("all")}>
                <UploadCloud size={16} aria-hidden="true" /> Add resumes
              </button>
              {publicUrl && (
                <button type="button" className="btn btn-secondary" onClick={copyJobLink}>
                  <Link2 size={16} aria-hidden="true" /> Copy job link
                </button>
              )}
            </div>
          </div>
        </section>
      ) : (
        <>
      {/* ── Section 1: AI assessment ────────────────────────── */}
      <section className="hw-section" aria-labelledby="section-assistants-read">
        <h2 id="section-assistants-read" className="hw-section-label assistant-labelled">
          <AssistantGlyph />
          <span>AI assessment</span>
        </h2>
        <div className="hw-read-card">
          <p className="hw-read-lead">
            {assistantReadText} {hiringText} <span className="hw-read-next">{assistantReadNext}</span>
          </p>
          <div className="hw-read-links" role="group" aria-label="Jump to candidates">
            <button type="button" onClick={() => onNavigateToCandidates("all")}>
              <strong>{candidates.length}</strong> in all
            </button>
            <button type="button" onClick={() => onNavigateToCandidates("needs_review")} data-tone={numAttention > 0 ? "attention" : undefined}>
              <strong>{numAttention}</strong> need you
            </button>
            <button type="button" onClick={() => onNavigateToCandidates("recommended")} data-tone={strong > 0 ? "good" : undefined}>
              <strong>{strong}</strong> strong
            </button>
            <button type="button" onClick={() => onNavigateToCandidates("investigating")}>
              <strong>{investigating}</strong> possible
            </button>
          </div>
        </div>
      </section>

      {/* ── Section 2: What Needs Your Attention ──────────── */}
      <section className="hw-section" aria-labelledby="section-attention">
        <h2 id="section-attention" className="hw-section-label">
          What needs you
        </h2>
        {attentionCandidates.length > 0 ? (
          <div className="hw-attention-container">
            {attentionCandidates.map((c) => (
              <div
                key={c.id}
                className="hw-attention-item"
                onClick={() => onSelectCandidate(c.id)}
              >
                <div className="hw-attention-left">
                  <span className="hw-attention-dot" aria-hidden="true" />
                  <div>
                    <div className="hw-attention-name">{c.displayName}</div>
                    <div className="hw-attention-reason">
                      <StepWords words={candidateWords(c)} stacked />
                    </div>
                  </div>
                </div>

                <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={(e) => {
                      e.stopPropagation();
                      onSelectCandidate(c.id);
                    }}
                    aria-label={`${c.nextStep?.action ?? "Review"}: ${c.displayName}`}
                  >
                    {c.nextStep?.action ?? "Review"}
                  </button>
                </div>
              </div>
            ))}
          </div>
        ) : (
          <div className="hw-clear-card">
            <div className="hw-clear-icon-wrap">
              <CheckCircle2 size={22} />
            </div>
            <div>
              <div className="hw-clear-title">You&apos;re clear</div>
              <div className="hw-clear-subtitle">
                I keep reading new candidates as they arrive.
              </div>
            </div>
          </div>
        )}
      </section>

        </>
      )}

      <DoneByAssistant hiringGoalId={goal.id} />

      {/* ── Section 3: Recent Activity ────────────────────── */}
      {recentCandidates.length > 0 && (
        <section className="hw-section" aria-labelledby="section-recent">
          <h2 id="section-recent" className="hw-section-label">
            Recent activity
          </h2>

          <div className="hw-recent-card">
            {recentCandidates.map((c) => {
              const tone = statusTone(c);
              const recBadgeClass =
                tone === "success" ? "hw-rec-badge--promising"
                  : c.judgment === "Needs Investigation" && !c.decision ? "hw-rec-badge--investigating"
                  : tone === "info" ? "hw-rec-badge--review"
                  : c.judgment === "Processing" ? "hw-rec-badge--processing"
                  : "hw-rec-badge--notmatch";

              return (
                <div
                  key={c.id}
                  className="hw-recent-item"
                  onClick={() => onSelectCandidate(c.id)}
                  role="button"
                  tabIndex={0}
                  onKeyDown={(e) => e.key === "Enter" && onSelectCandidate(c.id)}
                >
                  <div>
                    <div className="hw-recent-title">{c.displayName}</div>
                    <div className="hw-recent-meta">
                      {c.displayFunction ? `${c.displayFunction} · ` : ""}{getTimeAgo(c.updatedAt)}
                    </div>
                  </div>

                  <span className={`hw-rec-badge ${recBadgeClass}`}>
                    {statusLabel(c)}
                  </span>
                </div>
              );
            })}
          </div>
        </section>
      )}

      </div>

      <div className="hw-assistant-col hw-assistant-col--chat">
      {/* ── Section 4: Assistant Conversation ──────────────────── */}
      <section className="hw-section" aria-labelledby="section-conversation">
        <h2 id="section-conversation" className="hw-section-label">
          Ask the assistant
        </h2>

        <div className="hw-assistant-chat-block">
          <div ref={scrollRef} className="hw-assistant-chat-messages" tabIndex={0} role="log" aria-label="Conversation with the assistant">
            {chatState.isHydrating ? (
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  height: "200px",
                  color: "var(--text-2)",
                  fontSize: "14px",
                }}
              >
                Loading the conversation…
              </div>
            ) : chatState.messages.length === 0 ? (
              <AssistantEmptyState onSuggest={sendMessage} hasCandidates={candidates.length > 0} />
            ) : (
              chatState.messages.map((msg, i) => (
                <AssistantMessage
                  key={msg.id}
                  message={msg}
                  hiringGoalId={goal.id}
                  pending={chatState.isStreaming && i === chatState.messages.length - 1 ? chatState.progress || "Working on it…" : null}
                  onSend={sendMessage}
                />
              ))
            )}
          </div>

          <AssistantInput
            onSend={sendMessage}
            disabled={chatState.isStreaming || chatState.isHydrating}
          />
        </div>
      </section>
      </div>
    </div>
  );
}

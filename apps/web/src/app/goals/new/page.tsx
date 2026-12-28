"use client";

import AppShell from "@/components/app-shell";
import * as api from "@/lib/api";
import { announceRolesChanged } from "@/lib/messages-events";
import { Texture } from "@/components/texture";
import { useRouter, useSearchParams } from "next/navigation";
import { FormEvent, useEffect, useState, Suspense, useRef, useCallback } from "react";
import {
  EMPTY_DRAFT, describeChanges, draftFromJob, draftIsBehind, forRevision, jobPayload, notCheckedNote, withTwinText, type JobDraft,
} from "@/lib/job-draft";
import { parseUserTurn } from "@/lib/chat-turn";
import { FieldType } from "@/types/application-form";

import { Stack, Row } from "@/components/layout/flex";
import { Button } from "@/components/ui/button";
import { LoadingState, ErrorState } from "@/components/ui/state";
import { Divider } from "@/components/ui/divider";
import { RoleFunctionPicker } from "@/components/role-function-picker";
import { useToast } from "@/components/ui/toast";
import { MessageSquare, FileText, CheckCircle2, AlertTriangle, ArrowRight, RefreshCw, Sparkles } from "lucide-react";
import { JobFactsFields, type JobFacts } from "@/components/job-facts-fields";
import { CompactRequirementCard } from "@/components/compact-requirement-card";
import { JobPageSummary } from "@/components/job-page-summary";
import { ApplicantReplyRow } from "@/components/hiring-workspace/inbound-rows";
import { TAKING_LONG, useTakingLong } from "@/lib/use-taking-long";

// Utility SVG icons with accessible labels
const PlusIcon = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>
);

const UpArrowIcon = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 19V5M5 12l7-7 7 7"/></svg>
);

const CheckIcon = () => (
  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><polyline points="20 6 9 17 4 12"></polyline></svg>
);

/** Place, work mode, type and pay the recruiter already gave in the conversation. */
function factsFromRole(role: api.HiringGoalOut["role"]): JobFacts {
  const facts = role?.structured?.job_facts;
  return {
    location: role?.location ?? "",
    workMode: facts?.work_mode ?? "",
    employmentType: facts?.employment_type ?? "",
    pay: facts?.pay ?? "",
  };
}

/** The job page is confirmed but not online: what I ask the Twin for can still change its words. */
const CONFIRMED_NOT_LIVE = new Set(["evaluation_drafted", "evaluation_confirmed"]);

const HAS_EVAL_STATUSES = new Set([
  "evaluation_drafted",
  "evaluation_confirmed",
  "published",
  "paused",
  "achieved",
  "closed",
]);

function AutoTextArea({
  value,
  onInput,
  style,
  ...props
}: React.TextareaHTMLAttributes<HTMLTextAreaElement>) {
  const ref = useRef<HTMLTextAreaElement>(null);
  
  useEffect(() => {
    if (ref.current) {
      ref.current.style.height = "auto";
      if (value && String(value).trim()) {
        ref.current.style.height = `${Math.min(ref.current.scrollHeight, 160)}px`;
      }
    }
  }, [value]);

  return (
    <textarea 
      {...props}
      value={value}
      ref={ref}
      style={{ ...style }}
      onInput={(e) => {
        const target = e.target as HTMLTextAreaElement;
        target.style.height = "auto";
        if (target.value && target.value.trim()) {
          target.style.height = `${Math.min(target.scrollHeight, 160)}px`;
        }
        if (onInput) onInput(e);
      }}
    />
  );
}

function ClarificationCard({ 
  clarification, 
  value, 
  onChange 
}: { 
  clarification: api.Clarification,
  value: { selected: string[], custom?: string } | undefined,
  onChange: (val: { selected: string[], custom?: string }) => void 
}) {
  const isMulti = clarification.input_type === "multi_select";
  const selected = value?.selected || [];

  const toggleOption = (id: string) => {
    if (isMulti) {
      if (selected.includes(id)) {
        onChange({ ...value, selected: selected.filter(x => x !== id) });
      } else {
        onChange({ ...value, selected: [...selected, id] });
      }
    } else {
      onChange({ ...value, selected: [id] });
    }
  };

  return (
    <div style={{ 
      background: "var(--color-surface)", 
      border: "1px solid var(--color-border-subtle)", 
      borderRadius: "var(--radius-lg, 8px)", 
      padding: "16px",
      marginBottom: "12px",
      boxShadow: "none"
    }}>
      <div style={{ fontWeight: 500, color: "var(--color-text-primary)", marginBottom: "4px" }}>{clarification.question}</div>
      <div style={{ fontSize: "13px", color: "var(--color-text-secondary)", marginBottom: "12px" }}>{clarification.reason}</div>
      
      <div style={{ display: "flex", flexWrap: "wrap", gap: "8px" }}>
        {clarification.options.map(opt => {
          const isSelected = selected.includes(opt.id);
          return (
            <button
              key={opt.id}
              onClick={() => toggleOption(opt.id)}
              aria-pressed={isSelected}
              style={{
                padding: "6px 12px",
                borderRadius: "var(--radius-lg)",
                border: `1px solid ${isSelected ? "var(--color-accent)" : "var(--color-border)"}`,
                background: isSelected ? "var(--color-accent-subtle)" : "var(--color-surface)",
                color: isSelected ? "var(--color-text-primary)" : "var(--color-text-secondary)",
                fontSize: "13px",
                cursor: "pointer",
                fontWeight: isSelected ? 500 : 400,
                transition: "all 0.15s",
                display: "flex", alignItems: "center", gap: "6px"
              }}
            >
              {isSelected && <CheckIcon />}
              {opt.label}
            </button>
          );
        })}
      </div>
      
      {clarification.allow_custom && (
        <div style={{ marginTop: "12px" }}>
          <input 
            type="text" 
            placeholder="Something else…" 
            value={value?.custom || ""}
            onChange={e => onChange({ ...value, selected, custom: e.target.value })}
            aria-label="Custom response"
            style={{ 
              width: "100%", padding: "8px 12px", borderRadius: "var(--radius-md, 6px)", 
              border: "1px solid var(--color-border-input)", fontSize: "14px", outline: "none" 
            }}
          />
        </div>
      )}
    </div>
  );
}

function ChatMessageBubble({ msg }: { msg: api.HiringGoalMessageOut }) {
  const isUser = msg.role === "user";
  
  if (isUser) {
    const { text, answers } = parseUserTurn(msg.content);
    if (answers.length > 0) {
      return (
        <div style={{ display: "flex", flexDirection: "column", alignItems: "flex-end", gap: "8px", marginBottom: "20px", width: "100%" }}>
          {text && (
            <div className="chat-user-bubble">{text}</div>
          )}
          {answers.map((a, i) => (
            <div key={i} className="chat-answer">
              {a.question && <span className="chat-answer-q">{a.question}</span>}
              <span className="chat-answer-a">{a.answer}</span>
            </div>
          ))}
        </div>
      );
    }
    return (
      <div style={{ display: "flex", justifyContent: "flex-end", marginBottom: "20px", width: "100%" }}>
        <div style={{
          maxWidth: "85%",
          background: "var(--color-surface-sunken)",
          color: "var(--color-text-primary)",
          padding: "12px 16px",
          borderRadius: "var(--radius-lg)",
          fontSize: "15px",
          lineHeight: 1.5,
          whiteSpace: "pre-wrap",
          wordBreak: "break-word",
        }}>
          {msg.content}
        </div>
      </div>
    );
  }

  // Assistant message flows naturally
  return (
    <div style={{
      marginBottom: "24px",
      fontSize: "15px",
      lineHeight: 1.6,
      color: "var(--color-text-primary)",
      whiteSpace: "pre-wrap",
      wordBreak: "break-word",
      width: "100%",
    }}>
      {msg.content}
    </div>
  );
}

interface RefinementChange {
  section: string;
  label: string;
  detail: string;
}

interface RefinementResult {
  prompt?: string;
  changes: RefinementChange[];
  timestamp: string;
}

/** Said on every draft step: this is not out in the world yet. */
function DraftStrip() {
  return (
    <div className="draft-strip">
      <span className="needs-dot" aria-hidden="true" /> Draft · review before publishing
    </div>
  );
}

function JobDraftSkeletonLoader({ phase }: { phase: "analyzing" | "drafting" | "readying" }) {
  return (
    <div style={{ padding: "clamp(20px, 3vw, 40px)", maxWidth: "840px", margin: "0 auto", width: "100%", animation: "fadeIn 0.25s ease-out" }}>
      {/* Active Status Header Card */}
      <div className="twin-working" style={{ marginBottom: "24px" }}>
        <div className="twin-working-icon">
          <Sparkles size={22} aria-hidden="true" />
        </div>
        <div style={{ flex: 1 }}>
          <div style={{ display: "flex", alignItems: "center", gap: "8px", marginBottom: "4px" }}>
            <h3 className="twin-working-title">
              {phase === "analyzing" && "Reading what you told me…"}
              {phase === "drafting" && "Writing the job description…"}
              {phase === "readying" && "Almost ready…"}
            </h3>
            <span className="spinner twin-spinner" style={{ width: "14px", height: "14px" }} />
          </div>
          <p className="twin-working-text">
            {phase === "analyzing" && "Working out the level and what the role really needs."}
            {phase === "drafting" && "Title, summary, responsibilities and requirements. You can edit every line."}
            {phase === "readying" && "Opening it for you to edit."}
          </p>
        </div>
      </div>

      {/* Form Skeleton Container */}
      <div style={{
        background: "var(--color-surface)",
        borderRadius: "var(--radius-lg, 8px)",
        padding: "clamp(24px, 5vw, 64px)",
        border: "1px solid var(--color-border-subtle)",
        boxShadow: "none",
      }}>
        {/* Title skeleton */}
        <div className="skeleton-shimmer" style={{ width: "65%", height: "36px", marginBottom: "16px" }} />
        
        {/* Meta tags skeleton */}
        <div style={{ display: "flex", gap: "12px", marginBottom: "36px" }}>
          <div className="skeleton-shimmer" style={{ width: "120px", height: "24px", borderRadius: "var(--radius-lg)" }} />
          <div className="skeleton-shimmer" style={{ width: "100px", height: "24px", borderRadius: "var(--radius-lg)" }} />
          <div className="skeleton-shimmer" style={{ width: "90px", height: "24px", borderRadius: "var(--radius-lg)" }} />
        </div>

        {/* Intro skeleton */}
        <div style={{ display: "flex", flexDirection: "column", gap: "8px", marginBottom: "32px" }}>
          <div className="skeleton-shimmer" style={{ width: "95%", height: "16px" }} />
          <div className="skeleton-shimmer" style={{ width: "70%", height: "16px" }} />
        </div>

        {/* About Company skeleton */}
        <div style={{ marginBottom: "32px" }}>
          <div className="skeleton-shimmer" style={{ width: "160px", height: "18px", marginBottom: "12px" }} />
          <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
            <div className="skeleton-shimmer" style={{ width: "100%", height: "16px" }} />
            <div className="skeleton-shimmer" style={{ width: "90%", height: "16px" }} />
          </div>
        </div>

        {/* About Role skeleton */}
        <div style={{ marginBottom: "32px" }}>
          <div className="skeleton-shimmer" style={{ width: "140px", height: "18px", marginBottom: "12px" }} />
          <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
            <div className="skeleton-shimmer" style={{ width: "100%", height: "16px" }} />
            <div className="skeleton-shimmer" style={{ width: "92%", height: "16px" }} />
            <div className="skeleton-shimmer" style={{ width: "80%", height: "16px" }} />
          </div>
        </div>

        {/* Responsibilities skeleton */}
        <div style={{ marginBottom: "32px" }}>
          <div className="skeleton-shimmer" style={{ width: "180px", height: "18px", marginBottom: "16px" }} />
          <div style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
            {[88, 94, 76, 82].map((w, idx) => (
              <div key={idx} style={{ display: "flex", gap: "10px", alignItems: "center" }}>
                <div style={{ width: "6px", height: "6px", borderRadius: "50%", background: "var(--color-border)" }} />
                <div className="skeleton-shimmer" style={{ width: `${w}%`, height: "16px" }} />
              </div>
            ))}
          </div>
        </div>

        {/* Requirements skeleton */}
        <div style={{ marginBottom: "32px" }}>
          <div className="skeleton-shimmer" style={{ width: "160px", height: "18px", marginBottom: "16px" }} />
          <div style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
            {[85, 90, 78].map((w, idx) => (
              <div key={idx} style={{ display: "flex", gap: "10px", alignItems: "center" }}>
                <div style={{ width: "6px", height: "6px", borderRadius: "50%", background: "var(--color-border)" }} />
                <div className="skeleton-shimmer" style={{ width: `${w}%`, height: "16px" }} />
              </div>
            ))}
          </div>
        </div>

        {/* Skills pills skeleton */}
        <div>
          <div className="skeleton-shimmer" style={{ width: "110px", height: "18px", marginBottom: "14px" }} />
          <div style={{ display: "flex", flexWrap: "wrap", gap: "8px" }}>
            {[70, 95, 80, 110, 65, 85].map((w, idx) => (
              <div key={idx} className="skeleton-shimmer" style={{ width: `${w}px`, height: "28px", borderRadius: "var(--radius-lg)" }} />
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

function UnifiedWorkspaceContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { showToast } = useToast();
  
  const [goalId, setGoalId] = useState<string | null>(searchParams.get("id"));
  const [goal, setGoal] = useState<api.HiringGoalOut | null>(null);
  const [messages, setMessages] = useState<api.HiringGoalMessageOut[]>([]);
  const [chatInput, setChatInput] = useState("");
  const [isChatting, setIsChatting] = useState(false);
  const chatTakingLong = useTakingLong(isChatting);
  const [mobileTab, setMobileTab] = useState<"chat" | "preview">("chat");
  
  // Clarification State
  const activeClarifications = goal?.role?.structured?.active_clarifications || [];
  const [clarificationAnswers, setClarificationAnswers] = useState<Record<string, { selected: string[], custom?: string }>>({});
  
  // Job Draft State
  const [publicDraft, setPublicDraft] = useState<JobDraft>(EMPTY_DRAFT);
  const [draftSaveState, setDraftSaveState] = useState<"saved" | "saving" | "failed">("saved");
  const [isConfirmingJob, setIsConfirmingJob] = useState(false);
  const [isGeneratingJD, setIsGeneratingJD] = useState(false);
  const [jdGenerationPhase, setJdGenerationPhase] = useState<"analyzing" | "drafting" | "readying">("analyzing");
  const [isRefiningJD, setIsRefiningJD] = useState(false);
  const [refiningPhase, setRefiningPhase] = useState<"analyzing" | "drafting">("analyzing");
  const [lastRefinementPrompt, setLastRefinementPrompt] = useState("");
  const lastRefinementPromptRef = useRef("");
  const [refinementResult, setRefinementResult] = useState<RefinementResult | null>(null);
  const [highlightedSections, setHighlightedSections] = useState<string[]>([]);
  const [justRefined, setJustRefined] = useState(false);
  const publicDraftRef = useRef(publicDraft);

  // What the server holds, so only real edits are sent; saves go one at a time, in order.
  const savedDraftRef = useRef("");
  const savingRef = useRef<Promise<void>>(Promise.resolve());

  useEffect(() => {
    publicDraftRef.current = publicDraft;
  }, [publicDraft]);

  const saveDraft = useCallback((id: string, draft: JobDraft, leaving = false): Promise<void> => {
    const job = jobPayload(draft);
    const key = JSON.stringify(job);
    if (!job.public_title || !job.public_description || key === savedDraftRef.current) return savingRef.current;
    savedDraftRef.current = key;
    setDraftSaveState("saving");
    const send = () => api.savePublicJobDraft(id, job, leaving).then(
      () => { if (savedDraftRef.current === key) setDraftSaveState("saved"); },
      () => {
        if (savedDraftRef.current !== key) return; // a newer save is on its way
        savedDraftRef.current = "";
        setDraftSaveState("failed");
      },
    );
    savingRef.current = leaving ? send() : savingRef.current.then(send);
    return savingRef.current;
  }, []);

  /** Show a draft that the server already has. */
  const showSavedDraft = useCallback((draft: JobDraft) => {
    savedDraftRef.current = JSON.stringify(jobPayload(draft));
    publicDraftRef.current = draft;
    setPublicDraft(draft);
  }, []);

  // The recruiter's edits are kept as they type, and when they leave.
  const editingDraft = goal?.status === "job_drafted" && Boolean(goalId) && !isConfirmingJob;
  useEffect(() => {
    if (!editingDraft || !goalId) return;
    const timer = setTimeout(() => void saveDraft(goalId, publicDraft), 700);
    return () => clearTimeout(timer);
  }, [publicDraft, editingDraft, goalId, saveDraft]);
  useEffect(() => {
    if (!editingDraft || !goalId) return;
    const leave = () => void saveDraft(goalId, publicDraftRef.current, true);
    window.addEventListener("pagehide", leave);
    return () => {
      window.removeEventListener("pagehide", leave);
      leave();
    };
  }, [editingDraft, goalId, saveDraft]);
  
  // Ideal Candidate Evaluation State
  const [idealCandidate, setIdealCandidate] = useState<api.IdealCandidateOut | null>(null);
  const [localReqs, setLocalReqs] = useState<any[]>([]);
  const [deletedReqIds, setDeletedReqIds] = useState<Set<string>>(new Set());
  const [editingReqId, setEditingReqId] = useState<string | null>(null);
  const [hasUnsavedEvalChanges, setHasUnsavedEvalChanges] = useState(false);
  const [isSavingEval, setIsSavingEval] = useState(false);
  const [isGeneratingIdealCandidate, setIsGeneratingIdealCandidate] = useState(false);
  const [idealCandidateError, setIdealCandidateError] = useState<string | null>(null);
  
  const [isPublishing, setIsPublishing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const isGeneratingRef = useRef(false);
  const skipInitialFetchRef = useRef(false);

  const fetchState = useCallback(async (id: string, forceUpdateMessages = false) => {
    try {
      const [g, msgs] = await Promise.all([
        api.getHiringGoal(id),
        api.getMessages(id),
      ]);
      // A closed role has nothing left to set up here; its record is the role page.
      if (g.status === "closed") {
        router.replace(`/goals/${id}`);
        return;
      }
      setGoal(g);

      setMessages(prev => {
        if (forceUpdateMessages) return msgs;
        const hasTemp = prev.some(m => m.id.startsWith("temp-"));
        if (hasTemp) return prev;
        return msgs;
      });

      // Fetch ideal candidate only when the evaluation phase has been reached
      if (HAS_EVAL_STATUSES.has(g.status)) {
        try {
          const ic = await api.getIdealCandidate(id);
          setIdealCandidate(ic);
          if (!hasUnsavedEvalChanges) {
            setLocalReqs(ic.characteristics);
            setDeletedReqIds(new Set());
          }
        } catch {
          // Not drafted yet
        }
      } else if (g.status !== "job_confirmed" && g.status !== "evaluation_generating") {
        setIdealCandidate(null);
      }

      if (g.status === "draft") {
        setIsGeneratingJD(false);
        setIsRefiningJD(false);
      }

      if (g.public_job && !publicDraftRef.current.title) {
        showSavedDraft(draftFromJob(g.public_job));
        // On a phone, open on what is next: the draft, unless a question waits for an answer.
        if (!g.role?.structured?.active_clarifications?.length) setMobileTab("preview");
      }

      // The Twin writes the description once, then only revises it when the
      // recruiter asks for a change. Opening the page never rewrites it.
      const before = publicDraftRef.current;
      const hasExisting = Boolean(before.title);
      const askedForChange = forceUpdateMessages || Boolean(g.public_job && draftIsBehind(g.public_job, msgs));
      const confirmed = CONFIRMED_NOT_LIVE.has(g.status);
      if (confirmed ? hasExisting && askedForChange : g.status === "job_drafted" && (!hasExisting || askedForChange)) {
        if (!hasExisting) {
          setIsGeneratingJD(true);
          setJdGenerationPhase("drafting");
        } else {
          setIsRefiningJD(true);
          setRefiningPhase("drafting");
        }

        try {
          const written = await api.generatePublicJobDraft(id, hasExisting ? forRevision(before) : undefined);
          const after = withTwinText(before, factsFromRole(g.role), written, g.role?.structured?.job_facts_said_now);
          publicDraftRef.current = after;
          setPublicDraft(after);
          // Saved even when nothing changed: the recruiter's message has been dealt with.
          savedDraftRef.current = "";
          if (confirmed) {
            const saved = await api.editPublicJob(id, jobPayload(after));
            setGoal(saved);
            if (saved.public_job) showSavedDraft(draftFromJob(saved.public_job));
          } else {
            await saveDraft(id, after);
          }
          // On a phone the draft sits behind a toggle: show it the moment it exists.
          if (!hasExisting) setMobileTab("preview");

          if (hasExisting) {
            const changes = describeChanges(before, after);
            if (changes.length === 0) {
              showToast("The job description stays as it was", "success");
            } else {
              setRefinementResult({
                prompt: lastRefinementPromptRef.current,
                changes,
                timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
              });
              setHighlightedSections(changes.map(c => c.section));
              setJustRefined(true);
              showToast(`Job description updated: ${changes.map(c => c.label).join(", ")}`, "success");

              setTimeout(() => setJustRefined(false), 8000);
              setTimeout(() => setHighlightedSections([]), 8000);
            }
          }
        } catch (draftErr: any) {
          console.error("Failed to generate job draft", draftErr);
          setError(hasExisting
            ? "Couldn't apply that to the job description. Your draft is unchanged; send your message again."
            : "Couldn't write the job description. Refresh the page to try again.");
        } finally {
          setIsGeneratingJD(false);
          setIsRefiningJD(false);
        }
      } else {
        setIsGeneratingJD(false);
        setIsRefiningJD(false);
      }

      // State transition: If job is confirmed or evaluation generating, trigger generation if not active
      if (g.status === "job_confirmed" || g.status === "evaluation_generating") {
        if (!isGeneratingRef.current) {
          isGeneratingRef.current = true;
          setIsGeneratingIdealCandidate(true);
          setIdealCandidateError(null);

          api.generateIdealCandidateDraft(id)
            .then(updated => {
              setIdealCandidate(updated);
              setLocalReqs(updated.characteristics);
              setDeletedReqIds(new Set());
              // Refresh goal to reflect evaluation_drafted state
              api.getHiringGoal(id).then(fresh => setGoal(fresh));
            })
            .catch(err => {
              console.error("Ideal Candidate generation failed:", err);
              const msg = err.isTimeout
                ? "This took longer than a minute. Your Twin may still be working on it; try again in a moment."
                : (err.message || "Couldn't draft what to look for. Try again.");
              setIdealCandidateError(msg);
            })
            .finally(() => {
              setIsGeneratingIdealCandidate(false);
              isGeneratingRef.current = false;
            });
        }
      }
      
    } catch(err: any) {
      console.error("Fetch state error:", err);
      setError(err.message || "Failed to sync hiring goal state.");
    }
  }, [hasUnsavedEvalChanges, showToast, router, saveDraft, showSavedDraft]);

  useEffect(() => {
    if (goalId) {
      if (skipInitialFetchRef.current) {
        skipInitialFetchRef.current = false;
        return;
      }
      fetchState(goalId);
    }
  }, [goalId, fetchState]);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, activeClarifications]);

  const handleSendChat = async (e: FormEvent | React.KeyboardEvent) => {
    e.preventDefault();
    const hasAnswers = Object.values(clarificationAnswers).some(a => a.selected.length > 0 || a.custom);
    if (!chatInput.trim() && !hasAnswers) return;
    if (isChatting) return;
    
    const content = chatInput;
    const previousAnswers = { ...clarificationAnswers };
    const answersList = Object.entries(clarificationAnswers)
      .filter(([_, a]) => a.selected.length > 0 || a.custom)
      .map(([id, a]) => ({ clarification_id: id, selected_options: a.selected, custom_value: a.custom }));
      
    // Optimistically add user message if text content exists
    const tempId = `temp-${Date.now()}`;
    if (content.trim()) {
      const optimisticMessage: api.HiringGoalMessageOut = {
        id: tempId,
        role: "user",
        content: content,
        created_at: new Date().toISOString()
      };
      setMessages(prev => [...prev, optimisticMessage]);
    }
      
    setChatInput("");
    setClarificationAnswers({});
    setIsChatting(true);
    setError(null);

    // If already drafted, show refining indicator in right preview
    if (publicDraftRef.current.title) {
      lastRefinementPromptRef.current = content.trim();
      setLastRefinementPrompt(content.trim());
      setIsRefiningJD(true);
      setRefiningPhase("analyzing");
      setRefinementResult(null);
    } else {
      setIsGeneratingJD(true);
      setJdGenerationPhase("analyzing");
    }
    
    try {
      if (!goalId) {
        const firstLine = content.split("\n")[0].slice(0, 100);
        const title = firstLine.length > 0 ? firstLine : "New role";
        const newGoal = await api.createHiringGoal({ title, description_raw: content.trim() });
        window.history.replaceState(null, "", `/goals/new?id=${newGoal.id}`);
        skipInitialFetchRef.current = true;
        setGoalId(newGoal.id);
        await api.chatWithTwin(newGoal.id, { content, clarification_answers: answersList });
        await fetchState(newGoal.id, true);
      } else {
        await api.chatWithTwin(goalId, { content, clarification_answers: answersList });
        await fetchState(goalId, true);
      }
    } catch(err: any) {
      // Check if backend completed the message despite a client/proxy timeout
      const activeGoalId = goalId || (typeof window !== "undefined" ? new URLSearchParams(window.location.search).get("id") : null);
      if (activeGoalId) {
        try {
          const [freshGoal, freshMessages] = await Promise.all([
            api.getHiringGoal(activeGoalId),
            api.getMessages(activeGoalId),
          ]);
          const hasAssistantReply = freshMessages.some((m: api.HiringGoalMessageOut) => m.role === "assistant");
          if (freshMessages.length > messages.length || hasAssistantReply || freshGoal.status === "job_drafted") {
            await fetchState(activeGoalId, true);
            setError(null);
            return;
          }
        } catch {
          // Ignore recovery check error and proceed to normal error state
        }
      }

      // PRESERVE INPUT on failure!
      setChatInput(content);
      setClarificationAnswers(previousAnswers);
      setMessages(prev => prev.filter(m => m.id !== tempId));
      setError(err.message || "Failed to send message. Please retry.");
      setIsGeneratingJD(false);
      setIsRefiningJD(false);
    } finally {
      setIsChatting(false);
    }
  };

  const handleConfirmJob = async () => {
    if (!goalId) return;
    setIsConfirmingJob(true);
    setError(null);
    try {
      await saveDraft(goalId, publicDraft); // one save at a time: none may land after this
      await api.confirmPublicJob(goalId, jobPayload(publicDraft));
      showToast("Job description confirmed", "success");
      await fetchState(goalId);
    } catch(err: any) {
      setError(err.message || "Couldn't confirm the job description. Try again.");
      showToast(err.message || "Couldn't confirm the job description. Try again.", "error");
    } finally {
      setIsConfirmingJob(false);
    }
  };
  
  const addRequirement = (importance: "must_have" | "nice_to_have") => {
    const newId = `new-${Date.now()}`;
    setLocalReqs(prev => [...prev, {
      id: newId, stable_id: newId, version: 1, name: "", description: "", importance, type: "custom", evidence_needed: ""
    } as any]);
    setEditingReqId(newId);
    setHasUnsavedEvalChanges(true);
  };

  /** True when every change was saved. */
  const saveRequirements = async (): Promise<boolean> => {
    if (!goalId) return false;
    setIsSavingEval(true);
    try {
      for (const stableId of deletedReqIds) await api.deleteCharacteristic(goalId, stableId);
      for (const req of localReqs) {
        if (req.id.startsWith("new-")) {
          await api.addCharacteristic(goalId, {
            name: req.name || "Untitled requirement",
            description: req.description || "",
            importance: req.importance || "nice_to_have",
          });
        } else {
          await api.editCharacteristic(goalId, req.stable_id, { name: req.name, description: req.description, importance: req.importance });
        }
      }
      const updated = await api.getIdealCandidate(goalId);
      setIdealCandidate(updated);
      setLocalReqs(updated.characteristics);
      setDeletedReqIds(new Set());
      setHasUnsavedEvalChanges(false);
      setEditingReqId(null);
      showToast("Saved", "success");
      return true;
    } catch (e: any) {
      showToast(e.message || "Couldn't save your changes", "error");
      return false;
    } finally {
      setIsSavingEval(false);
    }
  };

  const handlePublish = async () => {
    if (!goalId) return;
    setIsPublishing(true);
    setError(null);
    try {
      try {
        await api.confirmIdealCandidate(goalId);
      } catch (err: unknown) {
        // AI §6: criteria that mention a protected characteristic need an
        // explicit, informed acknowledgement; cancelling leaves the role unpublished.
        if (err instanceof api.ApiError && err.code === api.FAIRNESS_REVIEW_REQUIRED) {
          const proceed = window.confirm(`${err.message}\n\nPublish with these criteria anyway?`);
          if (!proceed) {
            setError(err.message);
            return;
          }
          await api.confirmIdealCandidate(goalId, true);
        } else {
          throw err;
        }
      }
      const res = await api.publishPublicJob(goalId, jobPayload(publicDraft));
      setGoal(res);
      announceRolesChanged();
      showToast("Role published. I'm reading candidates as they arrive.", "success");
    } catch(err: any) {
      setError(err.message || "Couldn't publish the role. Try again.");
      showToast(err.message || "Couldn't publish the role. Try again.", "error");
    } finally {
      setIsPublishing(false);
    }
  };

  const isDone = goal?.status === "published";
  
  const renderJobDraftEditor = () => {
    const inputStyle = { border: "none", background: "transparent", outline: "none", padding: 0, fontSize: "15px", color: "var(--color-text-primary)", width: "100%", fontFamily: "var(--font-sans)" };
    const headerStyle = { fontSize: "16px", lineHeight: "24px", fontWeight: 500, color: "var(--color-text-primary)", marginBottom: "8px", marginTop: "32px" };

    const updateArrayItem = (field: "responsibilities" | "expectations" | "niceToHave" | "skills", index: number, value: string) => {
      setPublicDraft(prev => {
        const arr = [...prev[field]];
        arr[index] = value;
        return { ...prev, [field]: arr };
      });
    };
    const addArrayItem = (field: "responsibilities" | "expectations" | "niceToHave" | "skills", placeholder = "") => {
      setPublicDraft(prev => ({ ...prev, [field]: [...prev[field], placeholder] }));
    };
    const removeArrayItem = (field: "responsibilities" | "expectations" | "niceToHave" | "skills", index: number) => {
      setPublicDraft(prev => {
        const arr = [...prev[field]];
        arr.splice(index, 1);
        return { ...prev, [field]: arr };
      });
    };

    const ListEditor = ({ 
      label, 
      field, 
      placeholder, 
      addLabel = "+ Add item",
      isHighlighted = false,
    }: { 
      label: string, 
      field: "responsibilities" | "expectations" | "niceToHave" | "skills", 
      placeholder: string, 
      addLabel?: string,
      isHighlighted?: boolean,
    }) => {
      if (field === "skills" && publicDraft[field].length === 0) return null;
      if (publicDraft[field].length === 0 && !isConfirmingJob) {
          return (
              <div style={{ marginTop: "32px" }}>
                  <div style={headerStyle}>
                    {label}
                    {isHighlighted && <span className="refinement-updated-tag">Updated</span>}
                  </div>
                  <button onClick={() => addArrayItem(field, "")} style={{ color: "var(--color-text-secondary)", fontWeight: 500, padding: 0, background: "transparent", border: "none", cursor: "pointer", fontSize: "14px" }}>
                    {addLabel}
                  </button>
              </div>
          );
      }
      return (
        <div style={{ marginBottom: "24px" }} className={isHighlighted ? "refinement-highlight-box" : ""}>
          <div style={headerStyle}>
            {label}
            {isHighlighted && <span className="refinement-updated-tag">Updated</span>}
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: "6px" }}>
            {publicDraft[field].map((item, idx) => (
              <div key={idx} style={{ display: "flex", gap: "12px", alignItems: "flex-start" }}>
                {field !== "skills" && <span aria-hidden="true" style={{ color: "var(--color-text-tertiary)", lineHeight: "24px" }}>•</span>}
                <AutoTextArea
                  rows={1}
                  value={item}
                  onChange={(e) => updateArrayItem(field, idx, e.target.value)}
                  style={{ ...inputStyle, resize: "none", overflow: "hidden", lineHeight: 1.6 }}
                  placeholder={placeholder}
                  aria-label={`${label} item ${idx + 1}`}
                />
                <button 
                  onClick={() => removeArrayItem(field, idx)} 
                  aria-label={`Remove ${label} item ${idx + 1}`}
                  className="icon-quiet"
                >×</button>
              </div>
            ))}
          </div>
          <button onClick={() => addArrayItem(field, "")} style={{ marginTop: "12px", color: "var(--color-text-secondary)", fontWeight: 500, padding: 0, background: "transparent", border: "none", cursor: "pointer", fontSize: "14px", display: "inline-block" }}>
            {addLabel}
          </button>
        </div>
      );
    };

    return (
      <div 
        className={isRefiningJD ? "refinement-pulse-active" : justRefined ? "twin-just-refined" : ""}
        style={{ minHeight: "100%", display: "flex", flexDirection: "column", position: "relative" }}
      >
        <DraftStrip />
        <div className="draft-doc">
        {/* Refinement in progress indicator */}
        {isRefiningJD && (
          <div className="twin-working twin-working-tint" style={{ marginBottom: "24px", animation: "fadeIn 0.2s ease-out" }}>
            <span className="spinner twin-spinner" style={{ width: "20px", height: "20px", flexShrink: 0 }} />
            <div style={{ flex: 1 }}>
              <div className="twin-working-title">
                {refiningPhase === "analyzing" 
                  ? "Reading your note…" 
                  : "Updating the job description…"}
              </div>
              {lastRefinementPrompt && (
                <div className="twin-working-text" style={{ marginTop: "3px", fontStyle: "italic" }}>
                  Applying: &ldquo;{lastRefinementPrompt.length > 100 ? lastRefinementPrompt.slice(0, 100) + "…" : lastRefinementPrompt}&rdquo;
                </div>
              )}
            </div>
          </div>
        )}

        {/* Refinement completed notice banner with specific changes breakdown */}
        {refinementResult && !isRefiningJD && (
          <div className="twin-working-tint twin-done-banner" style={{ marginBottom: "28px", animation: "fadeIn 0.3s ease-out" }}>
            <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: "12px" }}>
              <div style={{ display: "flex", gap: "14px", alignItems: "flex-start" }}>
                <div className="twin-working-icon twin-working-icon-sm">
                  <Sparkles size={18} aria-hidden="true" />
                </div>
                <div>
                  <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap", marginBottom: "4px" }}>
                    <span className="twin-working-title">
                      I updated the job description
                    </span>
                    <span className="twin-working-text" style={{ fontSize: "12px" }}>
                      {refinementResult.timestamp || "Just now"}
                    </span>
                  </div>
                  {refinementResult.prompt && (
                    <div className="twin-working-text" style={{ marginBottom: "10px", fontStyle: "italic" }}>
                      Based on: &ldquo;{refinementResult.prompt.length > 90 ? refinementResult.prompt.slice(0, 90) + "…" : refinementResult.prompt}&rdquo;
                    </div>
                  )}
                  <div style={{ display: "flex", flexWrap: "wrap", gap: "6px" }}>
                    {refinementResult.changes.map((c, i) => (
                      <span key={i} style={{ 
                        display: "inline-flex", alignItems: "center", gap: "5px",
                        fontSize: "13px", padding: "4px 10px", borderRadius: "var(--radius-lg)",
                        background: "var(--color-surface)", border: "1px solid var(--color-border)", color: "var(--color-text-primary)", fontWeight: 500,
                      }}>
                        <CheckCircle2 size={13} aria-hidden="true" />
                        <strong>{c.label}:</strong> {c.detail}
                      </span>
                    ))}
                  </div>
                </div>
              </div>
              <button
                onClick={() => setRefinementResult(null)}
                aria-label="Dismiss refinement banner"
                style={{ 
                  background: "none", border: "none", color: "var(--color-text-secondary)", 
                  cursor: "pointer", fontSize: "20px", padding: "2px 6px", lineHeight: 1, opacity: 0.7 
                }}
                onMouseEnter={(e) => (e.currentTarget.style.opacity = "1")}
                onMouseLeave={(e) => (e.currentTarget.style.opacity = "0.7")}
              >
                ×
              </button>
            </div>
          </div>
        )}

        {/* Form Body - Dimmed and non-interactive during active refinement */}
        <div style={{ 
          opacity: isRefiningJD ? 0.6 : 1, 
          pointerEvents: isRefiningJD ? "none" : "auto", 
          transition: "opacity 0.2s ease-in-out" 
        }}>
          <div style={{ marginBottom: "24px" }} className={highlightedSections.includes("title") ? "refinement-highlight-box" : ""}>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
              <AutoTextArea
                rows={1}
                value={publicDraft.title}
                onChange={e => setPublicDraft(p => ({ ...p, title: e.target.value.replace(/\n/g, " ") }))}
                onKeyDown={e => { if (e.key === "Enter") e.preventDefault(); }}
                style={{ ...inputStyle, resize: "none", overflow: "hidden", fontFamily: "var(--serif)", fontSize: "var(--title-m)", fontWeight: 400, lineHeight: 1.15, letterSpacing: "-0.3px" }}
                placeholder="Job title"
                aria-label="Job title"
              />
              {highlightedSections.includes("title") && (
                <span className="refinement-updated-tag">Updated</span>
              )}
            </div>
            <div style={{ marginTop: "16px" }}>
              <JobFactsFields value={publicDraft} onChange={(patch) => setPublicDraft(p => ({ ...p, ...patch }))} />
            </div>
          </div>
          
          <div style={{ marginBottom: "24px" }} className={highlightedSections.includes("intro") ? "refinement-highlight-box" : ""}>
            {highlightedSections.includes("intro") && (
              <div style={{ marginBottom: "6px" }}>
                <span className="refinement-updated-tag" style={{ margin: 0 }}>Updated</span>
              </div>
            )}
            <AutoTextArea 
              value={publicDraft.intro}
              onChange={e => setPublicDraft(p => ({ ...p, intro: e.target.value }))}
              style={{ ...inputStyle, resize: "none", overflow: "hidden", minHeight: "26px", lineHeight: 1.6, fontSize: "16px", color: "var(--color-text-secondary)" }}
              placeholder="A short engaging hook (e.g. We're hiring a founding engineer to...)"
              aria-label="Job introduction hook"
            />
          </div>
          
          <div style={{ marginBottom: "24px" }} className={highlightedSections.includes("companyContext") ? "refinement-highlight-box" : ""}>
            <div style={headerStyle}>
              About the Company
              {highlightedSections.includes("companyContext") && <span className="refinement-updated-tag">Updated</span>}
            </div>
            <AutoTextArea 
              value={publicDraft.companyContext}
              onChange={e => setPublicDraft(p => ({ ...p, companyContext: e.target.value }))}
              style={{ ...inputStyle, resize: "none", overflow: "hidden", minHeight: "48px", lineHeight: 1.6 }}
              placeholder="What the company does, its size, its stage. I only write what you tell me; leave this empty to leave it off the page."
              aria-label="About the company"
            />
          </div>
          
          <div style={{ marginBottom: "24px" }} className={highlightedSections.includes("about") ? "refinement-highlight-box" : ""}>
            <div style={headerStyle}>
              About the role
              {highlightedSections.includes("about") && <span className="refinement-updated-tag">Updated</span>}
            </div>
            <AutoTextArea 
              value={publicDraft.about}
              onChange={e => setPublicDraft(p => ({ ...p, about: e.target.value }))}
              style={{ ...inputStyle, resize: "none", overflow: "hidden", minHeight: "48px", lineHeight: 1.6 }}
              placeholder="What the role is and why it exists"
              aria-label="About the role"
            />
          </div>
          
          <ListEditor label="Responsibilities" field="responsibilities" placeholder="Responsibility" addLabel="+ Add responsibility" isHighlighted={highlightedSections.includes("responsibilities")} />
          <ListEditor label="Requirements" field="expectations" placeholder="Requirement" addLabel="+ Add requirement" isHighlighted={highlightedSections.includes("expectations")} />
          <ListEditor label="Skills" field="skills" placeholder="Skill" addLabel="+ Add skill" isHighlighted={highlightedSections.includes("skills")} />
          <ListEditor label="Nice-to-have" field="niceToHave" placeholder="Nice-to-have" addLabel="+ Add item" isHighlighted={highlightedSections.includes("niceToHave")} />
          
          <Divider style={{ margin: "48px 0" }} />
          
          {/* Application Form Customizer */}
          <div style={{ marginBottom: "32px" }}>
            <div style={headerStyle}>Application form</div>
            <p style={{ color: "var(--color-text-secondary)", fontSize: "15px", marginBottom: "24px" }}>
              Customize the application form candidates will fill out.
            </p>
            
            <div style={{ marginBottom: "24px", borderTop: "1px solid var(--color-border)" }}>
              {[["Name", true], ["Email", true], ["Phone", false], ["LinkedIn profile", false], ["Resume", true]].map(([df, required], i) => (
                <div key={i} style={{ 
                  padding: "10px 0", borderBottom: "1px solid var(--color-border)", display: "flex", justifyContent: "space-between", alignItems: "center"
                }}>
                  <div>{df}</div>
                  <div style={{ fontSize: "13px", color: "var(--color-text-tertiary)" }}>{required ? "Required" : "Optional"}</div>
                </div>
              ))}
            </div>

            <div style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
              {publicDraft.applicationForm.map((field, idx) => (
                <div key={field.id} style={{ 
                  padding: "16px", background: "var(--color-surface)", border: "1px solid var(--color-border-subtle)", 
                  borderRadius: "var(--radius-md, 6px)", display: "flex", flexDirection: "column", gap: "12px",
                  boxShadow: "none"
                }}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start" }}>
                    <div style={{ flex: 1, display: "flex", flexDirection: "column", gap: "8px" }}>
                      <input 
                        value={field.label}
                        onChange={(e) => {
                          const newForm = [...publicDraft.applicationForm];
                          newForm[idx].label = e.target.value;
                          setPublicDraft(p => ({ ...p, applicationForm: newForm }));
                        }}
                        placeholder="Question"
                        aria-label="Question label"
                        style={{ border: "none", fontSize: "15px", fontWeight: 500, outline: "none", width: "100%" }}
                      />
                      <div style={{ fontSize: "13px", color: "var(--color-text-tertiary)" }}>
                        Type: {field.type === "short_text" ? "Short answer" : field.type === "long_text" ? "Long answer" : field.type === "number" ? "Number" : "Multiple choice"}
                      </div>
                    </div>
                    
                    <div style={{ display: "flex", alignItems: "center", gap: "16px" }}>
                      <label style={{ display: "flex", alignItems: "center", gap: "6px", fontSize: "13px", color: "var(--color-text-secondary)", cursor: "pointer" }}>
                        <input 
                          type="checkbox" 
                          checked={field.required} 
                          onChange={(e) => {
                            const newForm = [...publicDraft.applicationForm];
                            newForm[idx].required = e.target.checked;
                            setPublicDraft(p => ({ ...p, applicationForm: newForm }));
                          }}
                        />
                        Required
                      </label>
                      <button 
                        onClick={() => {
                          const newForm = [...publicDraft.applicationForm];
                          newForm.splice(idx, 1);
                          setPublicDraft(p => ({ ...p, applicationForm: newForm }));
                        }}
                        aria-label="Delete question"
                        style={{ color: "var(--color-danger)", background: "transparent", border: "none", cursor: "pointer", fontSize: "13px", padding: "4px" }}
                      >
                        Delete
                      </button>
                    </div>
                  </div>
                  
                  {field.type === "mcq" && (
                    <div style={{ marginTop: "8px", display: "flex", flexDirection: "column", gap: "8px" }}>
                      <div style={{ fontSize: "13px", fontWeight: 500, color: "var(--color-text-secondary)" }}>Options:</div>
                      {(field.options || []).map((opt, optIdx) => (
                        <div key={optIdx} style={{ display: "flex", gap: "8px", alignItems: "center", marginLeft: "16px" }}>
                          <div style={{ width: "12px", height: "12px", borderRadius: "50%", border: "1px solid var(--color-border)" }} />
                          <input 
                            value={opt}
                            onChange={(e) => {
                              const newForm = [...publicDraft.applicationForm];
                              if (newForm[idx].options) {
                                newForm[idx].options![optIdx] = e.target.value;
                                setPublicDraft(p => ({ ...p, applicationForm: newForm }));
                              }
                            }}
                            placeholder={`Option ${optIdx + 1}`}
                            aria-label={`Option ${optIdx + 1}`}
                            style={{ border: "1px solid var(--color-border-subtle)", borderRadius: "var(--radius-md)", padding: "4px 8px", fontSize: "14px", outline: "none", flex: 1 }}
                          />
                          <button 
                            onClick={() => {
                              const newForm = [...publicDraft.applicationForm];
                              newForm[idx].options?.splice(optIdx, 1);
                              setPublicDraft(p => ({ ...p, applicationForm: newForm }));
                            }}
                            aria-label="Delete option"
                            style={{ color: "var(--color-text-tertiary)", background: "transparent", border: "none", cursor: "pointer" }}
                          >×</button>
                        </div>
                      ))}
                      <button 
                        onClick={() => {
                          const newForm = [...publicDraft.applicationForm];
                          if (!newForm[idx].options) newForm[idx].options = [];
                          newForm[idx].options!.push("");
                          setPublicDraft(p => ({ ...p, applicationForm: newForm }));
                        }}
                        style={{ marginLeft: "16px", color: "var(--color-link)", textDecoration: "underline", background: "transparent", border: "none", cursor: "pointer", fontSize: "13px", textAlign: "left" }}
                      >
                        + Add option
                      </button>
                    </div>
                  )}
                </div>
              ))}
            </div>
            
            <div style={{ marginTop: "16px", display: "flex", gap: "8px" }}>
              <select 
                id="newFieldType" 
                aria-label="Select custom question type"
                className="form-input" style={{ width: "auto" }}
              >
                <option value="short_text">Short answer</option>
                <option value="long_text">Long answer</option>
                <option value="number">Number</option>
                <option value="mcq">Multiple choice</option>
              </select>
              <button 
                onClick={() => {
                  const select = document.getElementById("newFieldType") as HTMLSelectElement;
                  const type = select.value as FieldType;
                  setPublicDraft(p => ({
                    ...p,
                    applicationForm: [...p.applicationForm, {
                      id: Math.random().toString(36).substring(2, 9),
                      type,
                      label: "",
                      required: false,
                      options: type === "mcq" ? [""] : undefined
                    }]
                  }));
                }}
                className="btn btn-secondary"
              >
                + Add question
              </button>
            </div>
          </div>
        </div>
        
        </div>
        {/* Kept in view while the recruiter reads the draft, like Confirm and publish. */}
        <Row className="wizard-action-bar" justify="space-between" align="center">
          <span role="status" style={{ fontSize: "13px", color: draftSaveState === "failed" ? "var(--color-danger)" : "var(--color-text-tertiary)" }}>
            {draftSaveState === "failed" ? "Couldn't save your last change. Edit again to retry." : draftSaveState === "saving" ? "Saving…" : "Changes saved"}
          </span>
          <Button onClick={handleConfirmJob} disabled={isConfirmingJob || isRefiningJD}>
            {isConfirmingJob ? "Confirming…" : "Confirm job description"}
          </Button>
        </Row>
      </div>
    );
  };
  
  const renderEvaluationEditor = () => {
    const requiredReqs = localReqs.filter(r => r.importance === "must_have" || r.importance === "required");
    const preferredReqs = localReqs.filter(r => r.importance === "nice_to_have" || r.importance === "preferred");
    const unchecked = notCheckedNote(goal?.public_job, requiredReqs.map((r) => `${r.name} ${r.description ?? ""}`));
    
    return (
      <div style={{ background: "var(--color-surface-muted)", minHeight: "100%", display: "flex", flexDirection: "column" }}>
        <DraftStrip />
        
        <div style={{ padding: "40px clamp(20px, 3vw, 48px) 64px", flex: 1 }}>
          {idealCandidateError && (
            <div style={{ maxWidth: "700px", margin: "0 auto 24px", background: "var(--color-danger-subtle)", border: "1px solid var(--color-danger-border)", borderRadius: "var(--radius-md, 6px)", padding: "16px 20px", display: "flex", alignItems: "center", justifyContent: "space-between", gap: "12px" }}>
              <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
                <AlertTriangle size={20} color="var(--color-danger)" style={{ flexShrink: 0 }} />
                <span style={{ color: "var(--color-danger)", fontSize: "15px" }}>{idealCandidateError}</span>
              </div>
              <Button 
                size="small" 
                variant="ghost"
                disabled={isGeneratingIdealCandidate}
                onClick={() => {
                  if (goalId && !isGeneratingRef.current) {
                    isGeneratingRef.current = true;
                    setIsGeneratingIdealCandidate(true);
                    setIdealCandidateError(null);
                    api.generateIdealCandidateDraft(goalId)
                      .then(updated => {
                        setIdealCandidate(updated);
                        setLocalReqs(updated.characteristics);
                        setDeletedReqIds(new Set());
                        api.getHiringGoal(goalId).then(fresh => setGoal(fresh));
                      })
                      .catch(e => {
                        const msg = e.isTimeout
                          ? "This took longer than a minute. Your Twin may still be working on it; try again in a moment."
                          : (e.message || "That didn't work either. Try again in a moment.");
                        setIdealCandidateError(msg);
                      })
                      .finally(() => {
                        setIsGeneratingIdealCandidate(false);
                        isGeneratingRef.current = false;
                      });
                  }
                }}
              >
                <RefreshCw size={12} style={{ marginRight: "6px" }} /> Retry
              </Button>
            </div>
          )}
          <div style={{ maxWidth: "672px", margin: "0 auto" }}>
            <h2 className="title-serif" style={{ marginBottom: "8px" }}>What I&apos;ll look for</h2>
            <p style={{ color: "var(--color-text-secondary)", marginBottom: "40px", fontSize: "16px", lineHeight: 1.6 }}>
              Your Twin checks every candidate against these requirements and quotes the resume for each one. Edit anything before you publish.
            </p>

            {goal && <JobPageSummary goal={goal} onSaved={(updated) => {
              setGoal(updated);
              if (updated.public_job) showSavedDraft(draftFromJob(updated.public_job));
              showToast("Job page saved", "success");
            }} />}

            {goal?.role && (
              <div style={{ marginBottom: "32px" }}>
                {goal.role.function_decided && <h3 className="eyebrow">Kind of work</h3>}
                <RoleFunctionPicker
                  goal={goal}
                  compact
                  tone={goal.role.function_decided ? "neutral" : "attention"}
                  onSaved={(updated) => {
                    setGoal(updated);
                    showToast("Saved", "success");
                  }}
                />
              </div>
            )}

            {idealCandidate?.narrative && (
              <div style={{ marginBottom: "40px" }}>
                <h3 className="eyebrow">The person you are looking for</h3>
                <div style={{ fontSize: "16px", color: "var(--color-text-primary)", lineHeight: 1.7, paddingBottom: "16px", borderBottom: "1px solid var(--color-border-subtle)" }}>
                  {idealCandidate.narrative}
                </div>
              </div>
            )}
            
            <h3 className="eyebrow">Requirements</h3>
            
            <h4 className="req-group-title">Must-haves <span>Each one is checked against every resume</span></h4>
            <Stack gap={0} style={{ marginBottom: "32px" }}>
              {requiredReqs.map((req) => (
                <CompactRequirementCard 
                  key={req.id} 
                  req={req}
                  isEditing={editingReqId === req.id}
                  onEdit={() => setEditingReqId(req.id)}
                  onCancel={() => {
                    if (req.id.startsWith("new-")) {
                      setLocalReqs(prev => prev.filter(r => r.id !== req.id));
                    }
                    setEditingReqId(null);
                  }}
                  onSave={(updated) => {
                    setLocalReqs(prev => prev.map(r => r.id === req.id ? updated : r));
                    setEditingReqId(null);
                    setHasUnsavedEvalChanges(true);
                  }}
                  onRemove={() => {
                    setLocalReqs(prev => prev.filter(r => r.id !== req.id));
                    if (!req.id.startsWith("new-")) {
                      setDeletedReqIds(prev => new Set(prev).add(req.stable_id));
                    }
                    setHasUnsavedEvalChanges(true);
                  }}
                  onChangeImportance={() => {
                    setLocalReqs(prev => prev.map(r => r.id === req.id ? { ...r, importance: "nice_to_have" } : r));
                    setHasUnsavedEvalChanges(true);
                  }}
                />
              ))}
              {requiredReqs.length === 0 && <div style={{ color: "var(--color-text-tertiary)", fontStyle: "italic", paddingBottom: "16px" }}>No must-haves yet.</div>}
              <button
                type="button"
                onClick={() => addRequirement("must_have")}
                className="req-add"
              >
                <PlusIcon /> Add a must-have
              </button>
              {unchecked && <p className="req-unchecked">{unchecked}</p>}
            </Stack>

            <h4 className="req-group-title">Nice-to-haves <span>Strengthen a candidate; never rule one out</span></h4>
            <Stack gap={0}>
              {preferredReqs.map((req) => (
                <CompactRequirementCard 
                  key={req.id} 
                  req={req}
                  isEditing={editingReqId === req.id}
                  onEdit={() => setEditingReqId(req.id)}
                  onCancel={() => {
                    if (req.id.startsWith("new-")) {
                      setLocalReqs(prev => prev.filter(r => r.id !== req.id));
                    }
                    setEditingReqId(null);
                  }}
                  onSave={(updated) => {
                    setLocalReqs(prev => prev.map(r => r.id === req.id ? updated : r));
                    setEditingReqId(null);
                    setHasUnsavedEvalChanges(true);
                  }}
                  onRemove={() => {
                    setLocalReqs(prev => prev.filter(r => r.id !== req.id));
                    if (!req.id.startsWith("new-")) {
                      setDeletedReqIds(prev => new Set(prev).add(req.stable_id));
                    }
                    setHasUnsavedEvalChanges(true);
                  }}
                  onChangeImportance={() => {
                    setLocalReqs(prev => prev.map(r => r.id === req.id ? { ...r, importance: "must_have" } : r));
                    setHasUnsavedEvalChanges(true);
                  }}
                />
              ))}
              {preferredReqs.length === 0 && <div style={{ color: "var(--color-text-tertiary)", fontStyle: "italic", paddingBottom: "16px" }}>No nice-to-haves yet.</div>}
              
              <button
                type="button"
                onClick={() => addRequirement("nice_to_have")}
                className="req-add"
              >
                <PlusIcon /> Add a nice-to-have
              </button>
            </Stack>
            
            <div style={{ marginTop: "40px", paddingTop: "24px", borderTop: "1px solid var(--color-border-subtle)", display: "flex", alignItems: "center", justifyContent: "space-between", gap: "16px", flexWrap: "wrap" }}>
              <p style={{ margin: 0, fontSize: "14px", color: "var(--color-text-secondary)", lineHeight: 1.6, maxWidth: "460px" }}>
                Does this look like the person you&apos;d hire? Edit anything above, or tell your Twin what&apos;s missing.
              </p>
              <Button variant="ghost" size="small" onClick={() => {
                setMobileTab("chat");
                document.querySelector('textarea')?.focus();
              }}>Tell your Twin</Button>
            </div>
            
          </div>
        </div>
        
        {/* Sticky Action Bar */}
        <div className="wizard-action-bar">
          <div style={{ fontSize: "14px", color: "var(--color-text-secondary)" }}>
            {hasUnsavedEvalChanges ? (
               <span style={{ color: "var(--color-warning)", fontWeight: 500 }}>Unsaved changes</span>
            ) : (
               `${requiredReqs.length} must-have${requiredReqs.length === 1 ? "" : "s"} · ${preferredReqs.length} nice-to-have${preferredReqs.length === 1 ? "" : "s"}`
            )}
            <div style={{ fontSize: "13px" }}>Publishing puts the job page online. Google for Jobs may list it too.</div>
          </div>
          
          <div style={{ display: "flex", gap: "12px" }}>
            {hasUnsavedEvalChanges ? (
              <>
                <Button variant="ghost" size="small" onClick={() => {
                  setLocalReqs(idealCandidate?.characteristics || []);
                  setDeletedReqIds(new Set());
                  setHasUnsavedEvalChanges(false);
                  setEditingReqId(null);
                }}>Discard</Button>
                <Button variant="ghost" size="small" onClick={() => void saveRequirements()} disabled={isSavingEval || !!editingReqId}>
                  {isSavingEval ? "Saving…" : "Save changes"}
                </Button>
                <Button
                  size="small"
                  onClick={async () => { if (await saveRequirements()) await handlePublish(); }}
                  disabled={isSavingEval || isPublishing || !!editingReqId || !goal?.role?.function_decided}
                  title={goal?.role?.function_decided ? undefined : "Choose what kind of work this role is first"}
                >
                  Save and publish
                </Button>
              </>
            ) : (
              <Button
                onClick={handlePublish}
                disabled={isPublishing || !goal?.role?.function_decided}
                title={goal?.role?.function_decided ? undefined : "Choose what kind of work this role is first"}
              >
                {isPublishing ? "Publishing…" : "Confirm and publish"}
              </Button>
            )}
          </div>
        </div>
      </div>
    );
  };

  if (isDone) {
    return (
      <AppShell fullWidth>
        <div style={{ maxWidth: 600, margin: "0 auto", textAlign: "center", paddingTop: "100px", paddingLeft: "24px", paddingRight: "24px" }}>
          <div style={{ width: "64px", height: "64px", borderRadius: "50%", background: "var(--color-success-subtle)", color: "var(--color-success)", display: "flex", alignItems: "center", justifyContent: "center", margin: "0 auto 24px" }}>
            <CheckCircle2 size={36} />
          </div>
          <h1 className="title-serif" style={{ marginBottom: "12px" }}>
            Your role is live.
          </h1>
          <p style={{ fontSize: "16px", color: "var(--color-text-secondary)", marginBottom: "40px", lineHeight: 1.6 }}>
            Your Twin reads every candidate against the requirements you confirmed. Share the job on LinkedIn, Google for Jobs, Indeed and Naukri, or add resumes on the role page.
          </p>
          <Row justify="center" gap={16}>
            <Button onClick={() => router.push(`/goals/${goalId}?tab=candidates&share=1`)}>
              Share the job <ArrowRight size={16} />
            </Button>
            <Button variant="ghost" onClick={() => router.push(`/goals/${goalId}`)}>
              Open the role
            </Button>
          </Row>
          <ul style={{ listStyle: "none", margin: "40px 0 0", padding: 0, textAlign: "left" }}>
            <ApplicantReplyRow hiringGoalId={goalId!} />
          </ul>
        </div>
      </AppShell>
    );
  }

  return (
    <AppShell fullWidth>
      {/* Page heading for screen readers; on phones either pane may be hidden. */}
      <h1 className="sr-only">New role</h1>
      {/* Mobile viewport switcher (< 900px) */}
      <div className="mobile-only" style={{ display: "none", borderBottom: "1px solid var(--color-border-subtle)", background: "var(--color-surface)", padding: "8px 16px" }}>
        <div style={{ display: "flex", gap: "8px" }}>
          <button
            onClick={() => setMobileTab("chat")}
            style={{
              flex: 1,
              padding: "8px 12px",
              borderRadius: "var(--radius-md, 6px)",
              border: mobileTab === "chat" ? "1px solid var(--color-accent)" : "1px solid var(--color-border-subtle)",
              background: mobileTab === "chat" ? "var(--color-accent)" : "var(--color-surface)",
              color: mobileTab === "chat" ? "var(--color-accent-foreground)" : "var(--color-text-secondary)",
              fontSize: "13px",
              fontWeight: 500,
              cursor: "pointer",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              gap: "6px",
            }}
          >
            <MessageSquare size={16} /> Conversation
          </button>
          <button
            onClick={() => setMobileTab("preview")}
            style={{
              flex: 1,
              padding: "8px 12px",
              borderRadius: "var(--radius-md, 6px)",
              border: mobileTab === "preview" ? "1px solid var(--color-accent)" : "1px solid var(--color-border-subtle)",
              background: mobileTab === "preview" ? "var(--color-accent)" : "var(--color-surface)",
              color: mobileTab === "preview" ? "var(--color-accent-foreground)" : "var(--color-text-secondary)",
              fontSize: "13px",
              fontWeight: 500,
              cursor: "pointer",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              gap: "6px",
            }}
          >
            <FileText size={16} /> Draft
          </button>
        </div>
      </div>

      <div style={{ display: "flex", height: "calc(100vh - 1px)", overflow: "hidden" }} className="workspace-panes-wrapper">
        
        {/* Left Chat Screen */}
        <div 
          className={`workspace-chat-pane ${mobileTab === "preview" ? "mobile-hidden" : ""}`}
          style={{ flex: "1 1 45%", minWidth: "320px", display: "flex", flexDirection: "column", borderRight: "1px solid var(--color-border-subtle)", background: "var(--color-surface)" }}
        >
          <div style={{ padding: "16px 24px", display: "flex", justifyContent: "space-between", alignItems: "center", borderBottom: "1px solid var(--color-border-subtle)" }}>
            <h2 style={{ fontSize: "var(--text-md)", fontWeight: 500, color: "var(--color-text-primary)" }}>Conversation</h2>
            <div style={{ fontSize: "var(--text-xs)", color: "var(--color-text-tertiary)" }}>Nothing is published until you confirm</div>
          </div>
          
          <div style={{ flex: 1, overflowY: "auto", padding: "24px 28px" }} tabIndex={0} aria-label="Conversation messages">
            
            {messages.length === 0 && goal?.public_job && (
              <div className="twin-intro">
                <p className="twin-intro-lede">This role already has a draft. Tell me what to change, or check it and publish.</p>
              </div>
            )}
            {messages.length === 0 && !goal?.public_job && (
              <div className="twin-intro">
                <p className="twin-intro-lede">
                  Who are you hiring? Describe the role the way you would to a colleague: what the person will do,
                  what they must already know, and anything that would rule someone out.
                </p>
                <p className="twin-intro-hint">Start from an example, then edit it:</p>
                <div className="twin-intro-examples">
                  {STARTER_PROMPTS.map((prompt) => (
                    <button key={prompt} type="button" className="twin-example" onClick={() => setChatInput(prompt)}>
                      {prompt}
                    </button>
                  ))}
                </div>
              </div>
            )}
            {messages.map(msg => <ChatMessageBubble key={msg.id} msg={msg} />)}
            
            {activeClarifications.map((clar: api.Clarification) => (
              <ClarificationCard 
                key={clar.id}
                clarification={clar} 
                value={clarificationAnswers[clar.id]}
                onChange={(val) => setClarificationAnswers(prev => ({ ...prev, [clar.id]: val }))}
              />
            ))}

            {activeClarifications.length > 0 && (
              <div style={{ marginTop: "16px", display: "flex", justifyContent: "flex-end" }}>
                <Button 
                  size="small"
                  onClick={handleSendChat}
                  disabled={isChatting || Object.keys(clarificationAnswers).length === 0}
                >
                  Send answers
                </Button>
              </div>
            )}
            
            {isChatting && (
              <div aria-live="polite" style={{ color: "var(--color-text-tertiary)", fontSize: "14px", marginTop: "12px" }}>
                <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
                  <span className="spinner" style={{ width: "14px", height: "14px" }} />
                  Twin is thinking...
                </div>
                {chatTakingLong && <p style={{ margin: "6px 0 0 22px", color: "var(--color-text-secondary)" }}>{TAKING_LONG}</p>}
              </div>
            )}

            {error && (
              <div style={{ marginTop: "16px", background: "var(--color-danger-subtle)", border: "1px solid var(--color-danger-border)", borderRadius: "var(--radius-md, 6px)", padding: "12px 16px", display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <div style={{ color: "var(--color-danger)", fontSize: "14px" }}>{error}</div>
                <Button variant="ghost" size="small" onClick={handleSendChat} style={{ color: "var(--color-danger)", padding: "2px 8px", height: "auto" }}>
                  Retry
                </Button>
              </div>
            )}
            <div ref={messagesEndRef} />
          </div>
          
          {/* Chat Composer */}
          <div style={{ padding: "20px 24px", borderTop: "1px solid var(--color-border-subtle)", background: "var(--color-surface)" }}>
            <form onSubmit={handleSendChat} style={{ 
              display: "flex", 
              alignItems: "flex-end",
              gap: "8px", 
              border: "1px solid var(--color-border-input)", 
              borderRadius: "var(--radius-lg)",
              padding: "8px 8px 8px 12px",
              background: "var(--color-surface)"
            }}>
              <AutoTextArea 
                placeholder={messages.length === 0 && !goal?.public_job ? "Describe the role…" : "Reply to your Twin…"}
                // A new role starts by typing the brief: the box is ready for it.
                autoFocus={!goalId}
                value={chatInput}
                onChange={e => setChatInput(e.target.value)}
                rows={1}
                disabled={isChatting}
                aria-label="Message your Twin"
                onKeyDown={e => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    handleSendChat(e);
                  }
                }}
                style={{ 
                  flex: 1, resize: "none", border: "none", outline: "none", 
                  fontFamily: "var(--font-sans)", fontSize: "15px",
                  color: "var(--color-text-primary)", background: "transparent",
                  lineHeight: 1.5, padding: "6px 0", maxHeight: "160px"
                }}
              />
              <div style={{ display: "flex", alignItems: "center", gap: "6px", marginBottom: "2px" }}>
                <button 
                  type="submit" 
                  disabled={(!chatInput.trim() && Object.keys(clarificationAnswers).length === 0) || isChatting} 
                  aria-label="Send message"
                  style={{ 
                    background: (chatInput.trim() || Object.keys(clarificationAnswers).length > 0) && !isChatting ? "var(--color-accent)" : "var(--color-surface-sunken)", 
                    border: "none", 
                    color: (chatInput.trim() || Object.keys(clarificationAnswers).length > 0) && !isChatting ? "var(--color-accent-foreground)" : "var(--color-text-disabled)", 
                    cursor: (chatInput.trim() || Object.keys(clarificationAnswers).length > 0) && !isChatting ? "pointer" : "not-allowed", 
                    display: "flex", alignItems: "center", justifyContent: "center",
                    padding: "6px", height: "32px", width: "32px", borderRadius: "var(--radius-md)",
                    transition: "background-color var(--transition-fast)"
                  }}
                >
                  <UpArrowIcon />
                </button>
              </div>
            </form>
            <div className="keyboard-hint" style={{ fontSize: "12px", color: "var(--color-text-tertiary)", marginTop: "8px", textAlign: "center" }}>
              Press Enter to send, Shift + Enter for new line
            </div>
          </div>
        </div>

        {/* Right Preview Screen */}
        <div 
          className={`workspace-preview-pane ${mobileTab === "chat" ? "mobile-hidden" : ""}`}
          style={{ flex: "1 1 55%", background: "var(--color-surface-muted)", overflowY: "auto", position: "relative" }}
        >
          
          {/* Initial empty state: before any prompt is sent */}
          {(!goal || goal.status === "draft") && !isGeneratingJD && !isChatting && (messages.length === 0 || !publicDraft.title) && (
            <div className="draft-empty">
              <Texture tone="slate" />
              <div className="draft-placeholder">
                <strong>Your job description appears here</strong>
                <span>{messages.length === 0
                  ? "Describe the role and your Twin drafts it. You can edit every line before anything is published."
                  : "Answer your Twin's question and it writes the first draft."}</span>
              </div>
            </div>
          )}

          {/* Form loader state: active while initial JD is drafting or before content is ready */}
          {(isGeneratingJD || isChatting || (goal?.status === "job_drafted" && !publicDraft.title)) && !publicDraft.title && (
            <JobDraftSkeletonLoader phase={jdGenerationPhase} />
          )}
          
          {(goal?.status === "job_drafted" && Boolean(publicDraft.title) && !isGeneratingJD) && renderJobDraftEditor()}

          {(goal?.status === "job_confirmed" || goal?.status === "evaluation_generating" || isGeneratingIdealCandidate) && (!idealCandidate || idealCandidate.characteristics.length === 0) && (
            <div style={{ display: "flex", alignItems: "center", justifyContent: "center", height: "100%", flexDirection: "column", gap: "20px", padding: "32px", textAlign: "center" }}>
              {idealCandidateError ? (
                <div style={{ maxWidth: "420px", background: "var(--color-danger-subtle)", border: "1px solid var(--color-danger-border)", borderRadius: "var(--radius-md, 6px)", padding: "24px" }}>
                  <AlertTriangle size={32} color="var(--color-danger)" style={{ margin: "0 auto 12px" }} />
                  <h4 style={{ color: "var(--color-danger)", fontWeight: 500, marginBottom: "8px" }}>Drafting stopped</h4>
                  <p style={{ color: "var(--color-danger)", fontSize: "14px", lineHeight: 1.5, marginBottom: "16px" }}>{idealCandidateError}</p>
                  <Button 
                    disabled={isGeneratingIdealCandidate}
                    onClick={() => {
                      if (goalId && !isGeneratingRef.current) {
                        isGeneratingRef.current = true;
                        setIsGeneratingIdealCandidate(true);
                        setIdealCandidateError(null);
                        api.generateIdealCandidateDraft(goalId)
                          .then(updated => {
                            setIdealCandidate(updated);
                            setLocalReqs(updated.characteristics);
                            setDeletedReqIds(new Set());
                            api.getHiringGoal(goalId).then(fresh => setGoal(fresh));
                          })
                          .catch(e => {
                            const msg = e.isTimeout
                              ? "This took longer than a minute. Your Twin may still be working on it; try again in a moment."
                              : (e.message || "That didn't work either. Try again in a moment.");
                            setIdealCandidateError(msg);
                          })
                          .finally(() => {
                            setIsGeneratingIdealCandidate(false);
                            isGeneratingRef.current = false;
                          });
                      }
                    }}
                  >
                    <RefreshCw size={14} style={{ marginRight: "6px" }} /> Try again
                  </Button>
                </div>
              ) : (
                <LoadingState text="I'm drafting what to look for…" />
              )}
            </div>
          )}
          
          {idealCandidate && idealCandidate.characteristics.length > 0 && renderEvaluationEditor()}
          
        </div>
      </div>
    </AppShell>
  );
}

const STARTER_PROMPTS = [
  "A senior backend engineer for our payments team. Must have run Go or Java services in production; fintech experience is a plus.",
  "A founding product designer who has shipped a B2B SaaS product end to end. Remote is fine.",
  "An account executive selling to mid-market companies, with a record of closing large deals.",
];

export default function NewGoalPage() {
  return (
    <Suspense fallback={<div style={{ display: "flex", justifyContent: "center", paddingTop: "var(--space-8, 64px)" }}><LoadingState text="Loading…" /></div>}>
      <UnifiedWorkspaceContent />
    </Suspense>
  );
}

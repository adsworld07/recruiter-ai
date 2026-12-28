"use client";

import { EDIT_EMAIL_EVENT, EmailLine } from "./journey/email-line";
import { DataRightsPanel } from "@/components/data-rights-panel";
import * as api from "@/lib/api";
import { useLookAgain } from "@/lib/use-look-again";
import { tabForStep } from "@/lib/candidate-tab";
import { useEffect, useState, useMemo, useRef, useCallback } from "react";
import { toCanonicalFromDetails, type CanonicalCandidate, displayLabel, displaySource, initialsOf, statusLabel, statusTone } from "@/lib/canonical-state";
import { Badge } from "@/components/ui/badge";
import { X, Clock, Mail, User, Bot } from "lucide-react";
import { OriginalResumeViewer } from "@/components/original-resume-viewer";
import { ScreeningApprovalPanel } from "@/components/screening-approval-panel";
import "@/components/hiring-workspace/hiring-workspace.css";
import { CandidateMessagesPanel } from "@/components/journey/candidate-messages-panel";
import { ClientReplies } from "@/components/journey/client-replies";
import { PayLine } from "@/components/journey/pay-line";
import { CandidateActionBar } from "@/components/journey/candidate-action-bar";
import { InviteToApplyPanel } from "@/components/journey/invite-to-apply-panel";
import { CandidateStoryView } from "@/components/journey/candidate-story";
import { useUiPreferences } from "@/lib/ui-preferences";
import { nothingKnown, repeatsTheRead, twinReadParagraph } from "@/lib/twin-read";
import { activityTitle, activityWhy } from "@/lib/activity-voice";
import { SamePerson } from "@/components/journey/same-person";
import { InterviewsTab } from "@/components/journey/interviews-tab";
import { NeedsYouMarker, StepWords, candidateWords } from "@/components/step-words";
import { TwinGlyph } from "@/components/twin-glyph";
import { onPeopleChanged } from "@/lib/messages-events";
import { firstName } from "@/lib/first-name";

/**
 * The screening box on the Requirements tab, as one line in the Twin's voice
 * with one action (partner-ready brief, A1a). The header's "Needs you" line
 * already says what to do, so this line says what the question is and where
 * it stands, never the same sentence again.
 *
 * T4 still holds: the email's delivery state wins over the investigation
 * status, so nothing reads as candidate contact before the email was sent.
 */
export interface ScreeningLine {
  text: string;
  /** Who the sentence is about: the Twin's own act is led by the Twin glyph (D59). */
  by: "twin" | "you";
  action: string;
}

export function screeningLine(
  investigationStatus: string,
  delivery: api.ScreeningDeliveryState | null,
  opts: { name?: string | null; checks?: string | null } = {},
): ScreeningLine {
  const first = firstName(opts.name);
  const who = first && !/^(candidate|unnamed)$/i.test(first) ? first : "them";
  const about = opts.checks ? ` about ${opts.checks}` : "";
  const open = "Open screening";
  if (delivery === "awaiting_approval")
    return { text: `My question${about} is drafted. Nothing is sent until you approve it.`, by: "twin", action: "Review the question" };
  if (delivery === "queued" || delivery === "approved_not_sent" || delivery === "sending")
    return { text: `You approved my question${about}. It hasn't reached ${who} yet.`, by: "you", action: open };
  if (delivery === "unconfirmed")
    return { text: `I can't confirm my question reached ${who}, so I won't send it again on my own.`, by: "twin", action: "Check delivery" };
  if (delivery === "bounced")
    return { text: `My question bounced, so it never reached ${who}. Check their email address.`, by: "you", action: "Check the address" };
  if (delivery === "not_sent" || delivery === "legacy")
    return { text: `My question${about} wasn't sent.`, by: "twin", action: open };
  if (delivery === "declined" || investigationStatus === "cancelled")
    // Only what is known here: it may have been the recruiter, a decision, a closed role or a
    // new read that set it aside, and other emails may well have gone out.
    return { text: `My question${about} wasn't sent.`, by: "twin", action: open };
  if (investigationStatus === "completed")
    return { text: `${who === "them" ? "They" : who} answered my question. I've read the answer against the requirements.`, by: "twin", action: "Read the answer" };
  if (investigationStatus === "waiting")
    return { text: `I sent my question${about} to ${who}. I'm waiting for the answer.`, by: "twin", action: open };
  return { text: `I'm working out what to ask ${who}.`, by: "twin", action: open };
}

/**
 * Sidebar "Investigation Status" value (T4). Like the banner, the email's
 * delivery state wins: only a sent question can be awaiting the candidate.
 */
export function investigationStatusLabel(
  reportStatus: string | null,
  canonicalStatus: string | null,
  delivery: api.ScreeningDeliveryState | null,
  /** Whether a question was ever prepared for them. Reading a resume isn't screening. */
  hasQuestion = true,
): string {
  if (!hasQuestion && delivery === null) return "Not started";
  const completed = reportStatus === "completed" || canonicalStatus === "completed";
  if (completed && (delivery === null || delivery === "sent")) return "Completed";
  if (delivery === "awaiting_approval") return "Awaiting your approval";
  if (delivery === "queued" || delivery === "approved_not_sent" || delivery === "sending")
    return "Approved, not yet sent";
  if (delivery === "unconfirmed") return "Delivery unconfirmed";
  if (delivery === "bounced") return "Bounced";
  if (delivery === "not_sent" || delivery === "legacy") return "Not sent";
  if (delivery === "declined" || reportStatus === "cancelled") return "Not used";
  if (completed) return "Completed";
  if (reportStatus === "waiting" || canonicalStatus === "waiting") return "Awaiting candidate response";
  if (reportStatus === "executing") return "In progress";
  return "Not started";
}

/** What an answer says about a requirement, in words. */
const ANSWER_SAYS: Record<string, string> = {
  supported: "shows it",
  partially_supported: "shows part of it",
  adjacent: "shows something close to it",
  absent: "says they haven't done it",
  contradicted: "says they haven't done it",
  unknown: "doesn't settle it",
  not_assessable: "doesn't settle it",
};

const when = (iso: string | null | undefined) =>
  iso ? new Date(iso).toLocaleDateString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : "";

/** One tab, one screen. The resume can also open beside the requirements. */
const SECTIONS = ["Requirements", "Interviews", "Screening", "Messages", "Resume"] as const;
type Section = (typeof SECTIONS)[number];

interface CandidateWorkspaceProps {
  applicationId: string;
  compact?: boolean;
  onClose?: () => void;
  /** Something about this person changed, so any list showing them is out of date. */
  onChanged?: () => void;
}

interface MessageItem {
  id: string;
  sender: "twin" | "candidate" | "recruiter";
  senderName: string;
  subject?: string;
  body: string;
  timestamp: string;
  status?: string;
}

/** Where an activity line is told in full. Null: there is nothing more to open. */
function sectionFor(title: string): Section | null {
  const t = title.toLowerCase();
  if (/interview|feedback|transcript|calendar|note/.test(t)) return "Interviews";
  if (/screening|question|answer|investigation/.test(t)) return "Screening";
  if (/message|email|invit|told|whatsapp|acknowledg/.test(t)) return "Messages";
  if (/r[eé]sum[eé]|application received|applied/.test(t)) return "Resume";
  return null;
}

/** The part of an application that moves while someone is being read or asked. */
const standing = (a: api.ApplicationOut) => JSON.stringify([
  a.stage, a.stage_label, a.shortlisting_status, a.investigation_status, a.current_lane, a.twin_lane, a.waiting_for,
  a.processing_status, a.processing_error, a.resume_status, a.name, a.next_step, a.recruiter_decision?.at,
]);

function CharacteristicAssessment({ char, open }: { char: any; open: boolean }) {
  const [expanded, setExpanded] = useState(open);
  const evidence = char.evidence || [];
  const disagree = char.assessment === "Sources disagree";
  const tone =
    char.assessment === "Strong evidence"
      ? "strong"
      : char.assessment === "Related evidence" || disagree
        ? "related"
        : "unknown";

  const explanation = disagree
    ? {
        text: "The resume and the interview say different things. I haven't picked one.",
        note: "Both are shown with where they came from. Your call.",
      }
    : char.assessment === "Unknown"
      ? { text: "No reliable evidence in the resume.", note: "Missing evidence is not treated as a failure." }
      : char.assessment === "Related evidence"
        ? {
            text: "Relevant experience, but the resume doesn't directly establish this.",
            note: "Related experience doesn't automatically count.",
          }
        : { text: char.description, note: null };

  return (
    <div className="cw-crit">
      <div className="cw-crit-head">
        <span className="cw-crit-name">{char.name}</span>
        <span className={`cw-crit-status cw-crit-status--${tone}`}>{char.assessment}</span>
      </div>
      {explanation.text && <p className="cw-crit-text">{explanation.text}</p>}
      {explanation.note && <p className="cw-crit-note">{explanation.note}</p>}

      {evidence.length > 0 && (
        <button
          type="button"
          className="cw-evidence-toggle"
          aria-expanded={expanded}
          onClick={() => setExpanded((v) => !v)}
        >
          {expanded
            ? "Hide evidence"
            : `Show ${evidence.length} ${evidence.length === 1 ? "piece" : "pieces"} of evidence`}
        </button>
      )}

      {expanded && evidence.length > 0 && (
        <div className="cw-crit-evidence">
          {evidence.map((e: any, idx: number) => (
            <div key={e.id || idx}>
              {/* G1: where each line came from — the resume, the interview, an interviewer's note, an answer. */}
              {e.source && <p className="cw-crit-note cw-crit-source">{e.source}</p>}
              <blockquote className="cw-crit-quote">{e.text}</blockquote>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export default function CandidateWorkspace({
  applicationId,
  compact = false,
  onClose,
  onChanged,
}: CandidateWorkspaceProps) {
  const [app, setApp] = useState<api.ApplicationOut | null>(null);
  const [goal, setGoal] = useState<api.HiringGoalOut | null>(null);
  const [judgment, setJudgment] = useState<any>(null);
  const [story, setStory] = useState<api.CandidateStory | null>(null);
  const { evidence_auto_expand: openEvidence } = useUiPreferences();
  const [timeline, setTimeline] = useState<any[]>([]);
  const [showAllActivity, setShowAllActivity] = useState(false);
  const [investigationReport, setInvestigationReport] =
    useState<api.InvestigationReportOut | null>(null);
  // T4: delivery state of screening emails, so no surface implies contact
  // that has not happened.
  const [screeningComms, setScreeningComms] = useState<api.ScreeningCommunicationOut[]>([]);
  const [tab, setTab] = useState<Section>("Requirements");
  // Each person opens on the tab where their next step is done (once; then the recruiter's choice stands).
  const openedFor = useRef<string | null>(null);
  const [resumeBeside, setResumeBeside] = useState(false);
  const showResume = tab === "Resume" || (tab === "Requirements" && resumeBeside);
  const page = useRef<HTMLDivElement>(null);
  // Stacked on a phone, the resume opens above what is on screen: go to it.
  useEffect(() => {
    if (resumeBeside && window.matchMedia?.("(max-width: 900px)").matches)
      page.current?.querySelector(".cw-resume-beside")?.scrollIntoView({ block: "start" });
  }, [resumeBeside]);
  // Each screen starts at its top: the pop-up scrolls its body, the full page the window.
  const firstScreen = useRef(true);
  useEffect(() => {
    if (firstScreen.current) { firstScreen.current = false; return; }
    const body = page.current?.querySelector(".cw-overview-grid");
    if (body) body.scrollTop = 0;
    if (!compact) page.current?.scrollIntoView?.({ block: "start" });
  }, [tab, compact]);
  /** Arrow keys move between tabs here; elsewhere in the pop-up they change candidate. */
  const onTabKey = (e: React.KeyboardEvent) => {
    const at = SECTIONS.indexOf(tab);
    const to =
      e.key === "ArrowRight" ? (at + 1) % SECTIONS.length
      : e.key === "ArrowLeft" ? (at + SECTIONS.length - 1) % SECTIONS.length
      : e.key === "Home" ? 0
      : e.key === "End" ? SECTIONS.length - 1
      : null;
    if (to === null) return;
    e.preventDefault();
    e.stopPropagation();
    setTab(SECTIONS[to]);
    page.current?.querySelector<HTMLElement>(`#cw-tab-${SECTIONS[to].toLowerCase()}`)?.focus();
  };
  const panel = (t: Section) => ({
    id: `cw-${t.toLowerCase()}`,
    role: "tabpanel",
    "aria-labelledby": `cw-tab-${t.toLowerCase()}`,
    hidden: tab !== t,
  });
  const [journeyTick, setJourneyTick] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [emailCount, setEmailCount] = useState(0);
  // Messages Composer state

  // Delivery state of the latest investigation's screening email (T4).
  const reportDelivery: api.ScreeningDeliveryState | null =
    screeningComms.find((c) => c.investigation_id === investigationReport?.investigation_id)
      ?.delivery_state ?? null;
  const answeredTurns = (investigationReport?.turns ?? []).filter((t) => Boolean(t.response));

  const loadData = useCallback(() => {
    return api
      .getApplication(applicationId)
      .then((appData) => {
        setApp(appData);
        if (openedFor.current !== applicationId) {
          openedFor.current = applicationId;
          setTab(tabForStep(appData.next_step));
        }
        return Promise.all([
          api.getHiringGoal(appData.hiring_goal_id),
          api.getJudgment(applicationId).catch(() => null),
          api.getStory(applicationId).catch(() => null),
          api.getTimeline(applicationId).catch(() => []),
          api.getInvestigationReport(applicationId).catch(() => null),
          api.listScreeningCommunications(applicationId).catch(() => []),
        ]);
      })
      .then(
        ([goalData, judgmentData, storyData, timelineData, reportData, commsData]) => {
          setGoal(goalData);
          setJudgment(judgmentData);
          setStory(storyData);
          setTimeline(timelineData);
          setInvestigationReport(reportData);
          setScreeningComms(commsData ?? []);
        }
      );
  }, [applicationId]);

  const [emailNote, setEmailNote] = useState<string | null>(null);
  useEffect(() => setEmailNote(null), [applicationId]);

  // A decision or a note recorded in Ask your Twin: read this person again.
  useEffect(() => onPeopleChanged(() => {
    void loadData().catch(() => {});
    setJourneyTick((t) => t + 1);
  }), [loadData]);
  // Pressing Schedule interview or Write an email opens that form, not only its tab.
  const [scheduleAsked, setScheduleAsked] = useState(0);
  const [writeAsked, setWriteAsked] = useState(0);
  /** To the draft waiting for approval, with its approve button in view and focused. */
  const review = () => {
    setTab(tabForStep(app?.next_step));
    setTimeout(() => {
      const go = page.current?.querySelector<HTMLElement>('[role="tabpanel"]:not([hidden]) [data-approve]');
      go?.focus({ preventScroll: true });
      go?.scrollIntoView?.({ block: "center" });
    }, 80);
  };

  /** A decision, an interview or an invitation changed what is next for them. */
  const changed = useCallback(() => {
    void loadData().catch(() => {});
    setJourneyTick((t) => t + 1);
    onChanged?.();
  }, [loadData, onChanged]);

  useEffect(() => {
    setLoading(true);
    setError(null);
    loadData()
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [loadData]);

  const canonical: CanonicalCandidate = useMemo(() => {
    if (!app) {
      return {
        id: applicationId,
        displayName: "Candidate",
        displayFunction: "",
        judgment: "Processing" as const,
        lane: "4" as const,
        decision: null,
        nextStep: null,
        stage: "Awaiting Investigation",
        stageLabel: "Awaiting Investigation",
        shortlistingStatus: "not_evaluated",
        shortlistingLabel: "Not Yet Evaluated",
        investigationStatus: "not_started",
        needsAttention: false,
        lastActivityText: "Processing",
        createdAt: new Date().toISOString(),
        updatedAt: new Date().toISOString(),
        raw: {} as any,
        criteria: [],
      };
    }
    return toCanonicalFromDetails(app, judgment);
  }, [app, judgment, applicationId]);

  // Their file couldn't be read and nothing else is known: not read is not the same as not shown (F2).
  const noResume = canonical.judgment === "Not read" && !app?.resume_status;
  const unread = (noResume || app?.resume_status === "unreadable" || canonical.processingStatus === "failed") && nothingKnown(story);

  // Polling effect while candidate processing or investigation is active
  useEffect(() => {
    if (loading || !app) return;
    const isPending =
      canonical.shortlistingStatus === "not_evaluated" ||
      canonical.shortlistingStatus === "evaluating" ||
      canonical.stageLabel === "Processing Evidence" ||
      canonical.stageLabel === "Ready for Shortlisting" ||
      canonical.stageLabel === "Evaluating Candidate" ||
      canonical.stageLabel === "Awaiting Candidate" ||
      canonical.stageLabel === "Investigating" ||
      canonical.stageLabel === "Awaiting Investigation";

    if (!isPending) return;

    // One question while waiting; the rest is loaded only when the answer changes.
    const timer = setInterval(() => {
      api.getApplication(applicationId)
        .then((fresh) => (standing(fresh) === standing(app) ? undefined : loadData()))
        .catch(() => {});
    }, 3000);
    return () => clearInterval(timer);
  }, [loading, app, applicationId, canonical.shortlistingStatus, canonical.stageLabel, loadData]);

  // What they or the client did meanwhile (a time picked, an answer) shows here too.
  // One question; the page is read again only when the answer changed.
  useLookAgain(() => {
    if (loading || !app) return;
    api.getApplication(applicationId)
      .then((fresh) => { if (standing(fresh) !== standing(app)) changed(); })
      .catch(() => {});
  }, 30_000);

  // Extract initials for avatar
  const initials = useMemo(() => {
    return initialsOf(canonical.displayName);
  }, [canonical.displayName]);

  // When the Twin wrote its read. Later events (an email, feedback) don't change it.
  const readAt = judgment?.summary?.at
    ? new Date(judgment.summary.at).toLocaleDateString(undefined, { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })
    : null;

  // Memoized Vertical Timeline Items
  const displayTimeline = useMemo(() => {
    if (timeline && timeline.length > 0) {
      return timeline
        .slice()
        .reverse() // events of the same moment keep their order, newest first
        .sort(
          (a, b) =>
            new Date(b.created_at).getTime() - new Date(a.created_at).getTime()
        )
        .map((e) => {
          const rawTitle = e.title || "Activity Event";
          // Sentence case: "waiting_for_recruiter_approval" → "Waiting for recruiter approval".
          // In the right voice from who did it: the Twin's own entries say "I".
          const formattedTitle = activityTitle(rawTitle, e.actor ?? null);

          let dotClass = "";
          const lower = rawTitle.toLowerCase();
          // The Twin's own entries carry the Twin glyph in place of a dot (D59); everyone else's keep a dot.
          const actor: api.TimelineActor | null = e.actor ?? null;
          if (actor === "twin") {
            dotClass = "cw-vtimeline-dot--twin";
          } else if (
            lower.includes("received") ||
            lower.includes("applied") ||
            lower.includes("source")
          ) {
            dotClass = "cw-vtimeline-dot--purple";
          } else if (
            lower.includes("verified") ||
            lower.includes("completed") ||
            lower.includes("shortlist")
          ) {
            dotClass = "cw-vtimeline-dot--green";
          } else if (
            lower.includes("investigation") ||
            lower.includes("attention") ||
            lower.includes("hold")
          ) {
            dotClass = "cw-vtimeline-dot--amber";
          }

          let timeStr = "Recently";
          if (e.created_at) {
            try {
              const d = new Date(e.created_at);
              timeStr = d.toLocaleDateString(undefined, {
                month: "short",
                day: "numeric",
                hour: "numeric",
                minute: "2-digit",
              });
            } catch {
              timeStr = e.created_at;
            }
          }

          return {
            id: e.id,
            title: formattedTitle,
            time: timeStr,
            // Said once: a line that only repeats the Twin's read is shown above, not here.
            why: repeatsTheRead(e.why, judgment?.summary?.text) ? null : activityWhy(formattedTitle, e.why),
            dotClass,
            actor,
          };
        });
    }

    // Default chronological lifecycle if timeline array is empty
    const items: { id: string; title: string; time: string; why: any; dotClass: string; actor?: api.TimelineActor | null }[] = [];
    const appliedDate = app?.created_at
      ? new Date(app.created_at).toLocaleDateString(undefined, {
          month: "short",
          day: "numeric",
          hour: "numeric",
          minute: "2-digit",
        })
      : "Recently";

    items.push({
      id: "tl-app-rec",
      title: "Application Received",
      time: appliedDate,
      why: `Resume received · ${displaySource(app?.source)}.`,
      dotClass: "cw-vtimeline-dot--purple",
    });

    items.push({
      id: "tl-twin-eval",
      title: "I read the resume",
      time: appliedDate,
      why:
        judgment?.summary?.text ||
        "I read their resume against your must-haves.",
      dotClass: "cw-vtimeline-dot cw-vtimeline-dot--twin",
      actor: "twin",
    });

    if (answeredTurns.length > 0) {
      items.push({
        id: "tl-investigation",
        title: "Candidate answered screening",
        time: "Completed",
        why: `${answeredTurns.length} clarification ${answeredTurns.length === 1 ? "question" : "questions"} answered directly by the candidate.`,
        dotClass: "cw-vtimeline-dot--green",
      });
    }

    if (canonical.judgment && canonical.judgment !== "Not yet applied") {
      items.push({
        id: "tl-status",
        title: `Recommendation: ${displayLabel(canonical.judgment)}`,
        time: "Current",
        why:
          canonical.lane === "1"
            ? "Strong match across primary characteristics."
            : "Evidence mapped across required characteristics.",
        dotClass:
          canonical.lane === "1"
            ? "cw-vtimeline-dot--green"
            : "cw-vtimeline-dot--amber",
      });
    }

    return items;
  }, [timeline, app, judgment, investigationReport, canonical]);

  const hasQuestion = (investigationReport?.turns?.length ?? 0) > 0;
  // T4: a question only counts as asked once its email was sent (or answered).
  const askedTurns = (investigationReport?.turns ?? []).filter(
    (t) => reportDelivery === "sent" || Boolean(t.response),
  );

  // Memoized Messages Thread
  const threadMessages = useMemo(() => {
    const list: MessageItem[] = [];

    // The question went out when its email was accepted, not when they applied.
    const sentAt = screeningComms.find((c) => c.delivery_state === "sent")?.sent_at;

    // 2. Investigation questions & responses, only once the email was sent (T4).
    // A question awaiting approval, queued, unconfirmed or declined never
    // reached the candidate and must not appear as a sent message.
    if (reportDelivery === "sent" && investigationReport?.turns && investigationReport.turns.length > 0) {
      investigationReport.turns.forEach((turn, idx) => {
        list.push({
          id: `msg-turn-q-${idx}`,
          sender: "twin",
          senderName: "Your Twin",
          subject: `Screening Clarification #${idx + 1}`,
          body: turn.question,
          timestamp: when(sentAt),
          status: "Sent",
        });

        if (turn.response) {
          list.push({
            id: `msg-turn-r-${idx}`,
            sender: "candidate",
            senderName: canonical.displayName,
            subject: `Re: Screening Clarification #${idx + 1}`,
            body: turn.response,
            timestamp: when(turn.answered_at),
            status: "Replied",
          });
        }
      });
    }

    // 3. Custom messages from recruiter
    return list;
  }, [canonical, investigationReport, reportDelivery, screeningComms]);

  if (loading) {
    return (
      <div className="cw-loading">
        <div style={{ color: "var(--color-text-tertiary)", fontSize: "14px" }}>
          Loading candidate profile...
        </div>
      </div>
    );
  }

  if (error || !app || !goal) {
    return (
      <div className="cw-error">
        <div style={{ color: "var(--color-text-tertiary)", fontSize: "14px" }}>
          {error || "This candidate isn't part of this role."}
        </div>
      </div>
    );
  }

  const messageCount = threadMessages.length + emailCount;
  const pastTheRead = !!canonical.nextStep && !["new", "not_applied"].includes(canonical.nextStep.phase);

  return (
    <div className="candidate-workspace" ref={page}>
      {/* ── Header Container ────────────────────────────────── */}
      <div className="cw-header-container">
        <div className="cw-profile-row">
          <div className="cw-profile-info">
            <div className="cw-avatar" aria-hidden="true">{initials}</div>
            <div>
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: "10px",
                  flexWrap: "wrap",
                }}
              >
                <h2 className="cw-name" style={{ margin: 0 }}>
                  {canonical.displayName}
                </h2>
                {/* F-02: the recruiter's decision first, the Twin's view beside it, never mixed. */}
                {(canonical.decision || pastTheRead) && (
                  <Badge variant={statusTone(canonical)}>{statusLabel(canonical)}</Badge>
                )}
                <Badge
                  variant={
                    canonical.decision || pastTheRead
                      ? "default"
                      : app.resume_status === "unreadable"
                      ? "warning"
                      : canonical.lane === "1"
                      ? "success"
                      : canonical.lane === "3"
                      ? "default"
                      : canonical.lane === "4"
                      ? "info"
                      : "default"
                  }
                >
                  {/* Named the same on every screen: the list's column is "Twin's read". */}
                  <span className="twin-label">Twin&apos;s read:</span>{" "}
                  {app.resume_status === "unreadable" ? "Couldn't read" : displayLabel(canonical.judgment)}
                </Badge>
                {/* The stage, unless it only repeats the "Needs you:" line below. */}
                {!canonical.decision && !pastTheRead && !noResume && !app.pii_cleared && (canonical.stageLabel || canonical.stage) !== canonical.judgment
                  && !(canonical.needsAttention && canonical.nextStep && ["Needs Review", "Recruiter Review", "Ready for you"].includes(canonical.stageLabel || canonical.stage)) && (
                <Badge
                  variant={
                    canonical.shortlistingStatus === "shortlisted"
                      ? "success"
                      : canonical.stageLabel === "Needs Review"
                      ? "info"
                      : canonical.stageLabel === "Processing Issue"
                      ? "danger"
                      : "default"
                  }
                >
                  {displayLabel(canonical.stageLabel || canonical.stage)}
                </Badge>
                )}
              </div>
              {!app.pii_cleared && <EmailLine
                key={`email-${applicationId}`} applicationId={applicationId} email={app.email} phone={app.phone}
                nameMissing={!app.name?.trim() && canonical.processingStatus !== "queued" && canonical.processingStatus !== "running"}
                missing={app.stage === "sourced" ? "No email yet" : "No email on the resume"}
                onSaved={(note) => { setEmailNote(note); changed(); }}
              />}
              {emailNote && <p role="status" className="cw-email-note" style={{ margin: "4px 0 0", fontSize: "13px", color: "var(--color-text-secondary)" }}>{emailNote}</p>}
              {!!app.same_person?.length && (
                <SamePerson key={`same-${applicationId}`} applicationId={applicationId} entries={app.same_person} decided={app.recruiter_decision?.action ?? null} onChanged={changed} />
              )}
              {!app.pii_cleared && <PayLine key={applicationId} applicationId={applicationId} pay={app.pay} onSaved={changed} />}
              {canonical.nextStep && (() => {
                const words = candidateWords(canonical);
                return (
                  <div className="cw-next-step" style={{ marginTop: "6px", fontSize: "14px" }}>
                    {/* What the Twin already did, then the one thing left: the same words as Home. */}
                    {canonical.needsAttention ? <NeedsYouMarker /> : !words.did && (
                      <strong style={{ color: "var(--color-text-primary)", fontWeight: 500 }}>Next: </strong>
                    )}
                    {canonical.needsAttention && " "}
                    <StepWords words={words} />
                  </div>
                );
              })()}
            </div>
          </div>

          <div className="cw-profile-actions">
            {onClose && (
              <button
                type="button"
                onClick={onClose}
                aria-label="Close candidate"
                data-autofocus
                title="Close (Esc)"
                style={{
                  background: "none",
                  border: "none",
                  cursor: "pointer",
                  padding: "6px",
                  borderRadius: "var(--radius-md)",
                  color: "var(--color-text-tertiary)",
                  display: "flex",
                  marginLeft: "4px",
                }}
              >
                <X size={19} />
              </button>
            )}
          </div>
        </div>

        <div className="cw-tabs" role="tablist" aria-label="Candidate sections" onKeyDown={onTabKey}>
          {SECTIONS.map((t) => (
            <button
              type="button"
              role="tab"
              key={t}
              id={`cw-tab-${t.toLowerCase()}`}
              className={`cw-tab ${tab === t ? "cw-tab--active" : ""}`}
              aria-selected={tab === t}
              aria-controls={`cw-${t.toLowerCase()}`}
              tabIndex={tab === t ? 0 : -1}
              onClick={() => setTab(t)}
            >
              {t}
              {t === "Messages" && messageCount > 0 && " "}
              {t === "Messages" && messageCount > 0 && (
                <span style={{ marginLeft: "2px", color: "var(--color-text-tertiary)", fontVariantNumeric: "tabular-nums" }}>
                  {messageCount}
                </span>
              )}
            </button>
          ))}
        </div>
      </div>

      {/* One screen per tab. All but the resume stay mounted, so a half-written email or interview survives a switch. */}
        {/* Activity stays beside every tab but the resume, so a short tab never leaves half the panel empty at wide widths. */}
        <div
          // It scrolls on its own in the dialog, so the keyboard must be able to reach it.
          tabIndex={0} role="group" aria-label={tab}
          className={`cw-overview-grid${tab === "Resume" ? " cw-overview-grid--single" : tab === "Requirements" && resumeBeside ? " cw-overview-grid--resume" : tab !== "Requirements" ? " cw-overview-grid--beside" : ""}`}>
          <div className="cw-overview-main" hidden={tab === "Resume"}>
          {/* The Twin's read and the requirements, with activity or the resume beside them */}
          <div {...panel("Requirements")}>
            {/* D32: added by the recruiter and not yet applied: invite them */}
            {app.stage === "sourced" && (
              <InviteToApplyPanel applicationId={applicationId} onChanged={changed} />
            )}
            <ClientReplies applicationId={applicationId} refresh={journeyTick} decision={app.recruiter_decision} nextKind={app.next_step?.kind} onChanged={changed} />
            {/* The Twin's read comes first: verdict, then why. */}
            {(() => {
              const notMatch =
                canonical.lane === "3" || canonical.judgment === "Not a match" || app.eligibility_status === "ineligible";
              const unreadable = app.resume_status === "unreadable" || canonical.processingStatus === "failed";
              const fallback = unreadable
                ? "I couldn't read this resume, so I haven't judged them."
                : noResume
                ? "There is no resume on file, so I haven't judged them."
                : "I'm still reading this resume. The read appears here when it's done.";
              const screening = investigationStatusLabel(
                investigationReport?.status ?? null,
                canonical.investigationStatus ?? null,
                reportDelivery,
                hasQuestion,
              );
              return (
                <section className={`cw-read ${notMatch ? "cw-read--muted" : ""}`} aria-labelledby="cw-read-title">
                  <div className="cw-read-head">
                    <h3 id="cw-read-title" className="cw-read-label twin-labelled">
                      <TwinGlyph />
                      <span>Twin&apos;s read{notMatch ? " · not a match" : ""}</span>
                    </h3>
                    {readAt && <span className="cw-read-time">Written {readAt}</span>}
                  </div>
                  {(() => {
                    const plain = unread ? null : twinReadParagraph(story, canonical.judgment, canonical.displayName);
                    const recorded = judgment?.summary?.text as string | undefined;
                    return (<>
                      <p className="cw-read-text">{plain || recorded || fallback}</p>
                      {plain && recorded && (
                        <details className="cw-read-note">
                          <summary>My full note</summary>
                          <p>{recorded}</p>
                        </details>
                      )}
                    </>);
                  })()}
                  {screening !== "Not started" && !(investigationReport?.turns && investigationReport.turns.length > 0) && (
                    <p className="cw-read-foot">
                      Screening question: <strong>{screening}</strong>
                    </p>
                  )}
                </section>
              );
            })()}

            {/* G-05: the recruiter has the final say, through the action bar at the foot of the page
                (decide, reason, what the Twin missed, undo, and optionally tell the candidate). */}
            {/* Investigation Banner based on authoritative status */}
            {investigationReport &&
              investigationReport.turns &&
              investigationReport.turns.length > 0 && (
                (() => {
                  const line = screeningLine(investigationReport.status, reportDelivery, {
                    name: canonical.displayName,
                    checks: screeningComms.find((c) => c.investigation_id === investigationReport.investigation_id)?.requirement_name ?? null,
                  });
                  return (
                    <div className="cw-callout" role="group" aria-label="Screening question">
                      <p className={`cw-callout-line${line.by === "twin" ? " twin-line" : ""}`}>{line.text}</p>
                      <button
                        type="button" className="btn btn-secondary btn-sm"
                        onClick={() => (reportDelivery === "bounced" ? window.dispatchEvent(new Event(EDIT_EMAIL_EVENT)) : setTab("Screening"))}
                      >
                        {line.action}
                      </button>
                    </div>
                  );
                })()
              )}

            {/* Evaluating against heading */}
            <section aria-label="Requirements">
            <div className="cw-req-head">
              <h3 className="cw-req-title">Requirements</h3>
              <button type="button" className="cw-req-resume" aria-pressed={resumeBeside} onClick={() => setResumeBeside((v) => !v)}>
                {resumeBeside ? "Close resume" : "Open resume beside"}
              </button>
            </div>

            {story && story.requirements.length > 0 ? (
              <CandidateStoryView key={String(openEvidence)} story={story} openEvidence={openEvidence} unread={unread} />
            ) : (<>
            {/* Core Hiring Bar */}
            <h4
              style={{
                fontSize: "13px",
                letterSpacing: "0",
                color: "var(--color-text-tertiary)",
                fontWeight: 500,
                marginBottom: "14px",
                marginTop: "24px",
              }}
            >
              Must-haves
            </h4>
            <div
              style={{
                display: "flex",
                flexDirection: "column",
                gap: "14px",
              }}
            >
              {(judgment?.core || []).map((c: any) => (
                <CharacteristicAssessment
                  key={`${c.characteristic_id}:${openEvidence}`}
                  char={c}
                  open={openEvidence}
                />
              ))}
              {(!judgment?.core || judgment.core.length === 0) && (
                <div
                  style={{
                    color: "var(--color-text-tertiary)",
                    fontSize: "13px",
                  }}
                >
                  {app.resume_status === "unreadable" ? "Not judged yet: the resume couldn't be read." : "Not judged yet."}
                </div>
              )}
            </div>

            {/* Good to have */}
            <h4
              style={{
                fontSize: "13px",
                letterSpacing: "0",
                color: "var(--color-text-tertiary)",
                fontWeight: 500,
                marginBottom: "14px",
                marginTop: "36px",
              }}
            >
              Nice-to-haves
            </h4>
            <div
              style={{
                display: "flex",
                flexDirection: "column",
                gap: "14px",
              }}
            >
              {(judgment?.good_to_have || []).map((c: any) => (
                <CharacteristicAssessment
                  key={`${c.characteristic_id}:${openEvidence}`}
                  char={c}
                  open={openEvidence}
                />
              ))}
              {(!judgment?.good_to_have ||
                judgment.good_to_have.length === 0) && (
                <div
                  style={{
                    color: "var(--color-text-tertiary)",
                    fontSize: "13px",
                  }}
                >
                  {app.resume_status === "unreadable" ? "Not judged yet: the resume couldn't be read." : "None for this role."}
                </div>
              )}
            </div>
            </>)}
            </section>
          </div>

        <div {...panel("Interviews")} className="cw-section">
          <InterviewsTab applicationId={applicationId} hiringGoalId={app.hiring_goal_id} onChanged={changed} refreshKey={journeyTick} openForm={scheduleAsked} />
        </div>

        <div {...panel("Screening")} className="cw-section">
          {/* T4: recruiter approval of screening emails */}
          <ScreeningApprovalPanel applicationId={applicationId} onChanged={changed} refreshKey={journeyTick} />

          <div className="cw-screening-head">
            <div>
              <h3 className="cw-screening-title">Screening</h3>
              <p className="cw-screening-sub">What the candidate told me directly, and what it settled.</p>
            </div>
            <span className="cw-screening-status">
              {investigationStatusLabel(
                investigationReport?.status ?? null,
                canonical.investigationStatus ?? null,
                reportDelivery,
                hasQuestion,
              )}
            </span>
          </div>

          {investigationReport?.summary && (
            <p className="cw-screening-summary">{investigationReport.summary}</p>
          )}

          {investigationReport?.unresolved_uncertainties &&
            investigationReport.unresolved_uncertainties.length > 0 && (
              <section className="cw-screening-open" aria-label="Still uncertain">
                <h4 className="cw-screening-h">Still uncertain</h4>
                <ul>
                  {investigationReport.unresolved_uncertainties.map((u, i) => (
                    <li key={i}>{u}</li>
                  ))}
                </ul>
                <p className="cw-screening-note">
                  Missing information is never counted against the candidate.
                </p>
              </section>
            )}

          <section aria-label="Questions and answers">
            <h4 className="cw-screening-h">Questions and answers</h4>
            {askedTurns.length === 0 ? (
              <p className="cw-screening-empty">
                {investigationReport?.turns?.length
                  ? "Nothing has been asked yet. Questions appear here once they're sent."
                  : "No screening questions have been asked for this candidate."}
              </p>
            ) : (
              <ol className="cw-qa">
                {askedTurns.map((turn, idx) => (
                  <li key={idx} className="cw-qa-item">
                    <p className="cw-qa-q">{turn.question}</p>
                    {turn.response ? (
                      <p className="cw-qa-a">{turn.response}</p>
                    ) : (
                      <p className="cw-qa-a cw-qa-a--pending">No answer yet.</p>
                    )}
                  </li>
                ))}
              </ol>
            )}
          </section>

          {investigationReport?.findings && investigationReport.findings.length > 0 && (
            <section aria-label="What the answers established">
              <h4 className="cw-screening-h">What the answers established</h4>
              <div className="cw-crit-evidence">
                {investigationReport.findings.map((f, idx) => (
                  <div key={idx} className="cw-finding">
                    <span className={`cw-crit-status${f.proposed_state === "supported" ? " cw-crit-status--strong" : ""}`}>
                      {f.requirement_name ? `${f.requirement_name}: ` : ""}{ANSWER_SAYS[f.proposed_state] ?? "On record"}
                    </span>
                    <blockquote className="cw-crit-quote">{f.verbatim_text}</blockquote>
                  </div>
                ))}
              </div>
            </section>
          )}
        </div>

        <div {...panel("Messages")} className="cw-section">
          <h3 className="cw-section-title">Messages</h3>
          {!app.email && (
            <p className="cw-messages-channel-line">
              <Mail size={14} aria-hidden="true" />
              {app.pii_cleared ? "Their data was erased, so nobody can write to them from here." : "No email on the resume, so I can't contact this candidate."}
            </p>
          )}

          {threadMessages.length > 0 && (
          <div className="cw-messages-thread">
            {threadMessages.map((msg) => {
              const isCandidate = msg.sender === "candidate";
              const isRecruiter = msg.sender === "recruiter";

              return (
                <div
                  key={msg.id}
                  className={`cw-message-bubble-wrap ${
                    isCandidate ? "cw-message-bubble-wrap--candidate" : ""
                  }`}
                >
                  <div
                    className={`cw-message-avatar ${
                      isCandidate
                        ? "cw-message-avatar--candidate"
                        : isRecruiter
                        ? "cw-message-avatar--recruiter"
                        : "cw-message-avatar--twin"
                    }`}
                  >
                    {isCandidate ? (
                      initials
                    ) : isRecruiter ? (
                      <User size={14} />
                    ) : (
                      <Bot size={14} />
                    )}
                  </div>

                  <div
                    className={`cw-message-card ${
                      isCandidate
                        ? "cw-message-card--candidate"
                        : isRecruiter
                        ? "cw-message-card--recruiter"
                        : "cw-message-card--twin"
                    }`}
                  >
                    <div className="cw-message-header">
                      <span className="cw-message-sender-name">
                        {msg.senderName}
                      </span>
                      <div className="cw-message-meta">
                        <span>{msg.timestamp}</span>
                        {msg.status && (
                          <span className="cw-message-status">
                            {msg.status}
                          </span>
                        )}
                      </div>
                    </div>
                    <div className="cw-message-body">{msg.body}</div>
                  </div>
                </div>
              );
            })}
          </div>
          )}

          {/* D26: real emails, each approved before it is sent (replaces a composer that only pretended to send) */}
          <div style={{ marginTop: "20px" }}>
            <CandidateMessagesPanel
              applicationId={applicationId}
              hasEmail={Boolean(app.email)} onCount={setEmailCount} refreshKey={journeyTick} write={writeAsked} />
          </div>
        </div>
          </div>

          {/* Right column: what happened, or the resume beside the evidence */}
          {showResume ? (
            <div
              className={tab === "Resume" ? "cw-resume-full" : "cw-resume-beside"}
              {...(tab === "Resume" ? panel("Resume") : { role: "region", "aria-label": "Resume" })}
            >
        <OriginalResumeViewer
          applicationId={applicationId}
          candidateName={canonical.displayName}
          candidateEmail={app.email}
          parsedSummary={judgment?.summary?.text}
          source={app.source}
        />
            </div>
          ) : (
          <aside
            className={`cw-timeline-sidebar${tab !== "Requirements" ? " cw-timeline-sidebar--beside" : ""}`}
            aria-label="Candidate activity timeline"
          >
            <div className="cw-timeline-header">
              <div className="cw-timeline-title-wrap">
                <Clock size={15} color="var(--color-text-tertiary)" />
                <h4 className="cw-timeline-title">Activity</h4>
              </div>
              <span className="cw-timeline-count-badge">
                {displayTimeline.length}{" "}
                {displayTimeline.length === 1 ? "event" : "events"}
              </span>
            </div>

            <div className="cw-vtimeline">
              <div className="cw-vtimeline-line" />
              {(showAllActivity ? displayTimeline : displayTimeline.slice(0, 6)).map((item, idx) => (
                <div key={item.id || idx} className={`cw-vtimeline-item${item.actor === "twin" ? " cw-vtimeline-item--twin" : ""}`}>
                  {item.actor === "twin" ? <TwinGlyph className="cw-vtimeline-glyph" /> : <div className={`cw-vtimeline-dot ${item.dotClass || ""}`} />}
                  <div className="cw-vtimeline-content">
                    <div className="cw-vtimeline-top">
                      {sectionFor(item.title) ? (
                        <button
                          type="button" className="cw-vtimeline-event-name cw-vtimeline-open"
                          onClick={() => setTab(sectionFor(item.title)!)}
                        >
                          {item.title}
                        </button>
                      ) : (
                        <span className="cw-vtimeline-event-name">{item.title}</span>
                      )}
                      <span className="cw-vtimeline-time">
                        {/* Said in words too, not by colour alone. */}
                        {item.actor === "twin" && <span className="cw-vtimeline-twin-tag">Your Twin · </span>}
                        {item.time}
                      </span>
                    </div>
                    {item.why && (
                      <div className="cw-vtimeline-desc">{item.why}</div>
                    )}
                  </div>
                </div>
              ))}
            </div>
            {displayTimeline.length > 6 && (
              <button type="button" className="cw-vtimeline-more" onClick={() => setShowAllActivity((v) => !v)} aria-expanded={showAllActivity}>
                {showAllActivity ? "Show fewer" : `Show all ${displayTimeline.length}`}
              </button>
            )}
            {app?.candidate_id && (
              <DataRightsPanel
                candidateId={app.candidate_id}
                personLabel={canonical.displayName}
                onErased={() => void loadData()}
              />
            )}
          </aside>
          )}
        </div>

      {/* D26: decide in one key; after Not progressing, optionally tell the
          candidate. A judgment needs a reason; nothing is sent unless you
          press Send on the exact text shown. */}
      <CandidateActionBar
        applicationId={applicationId}
        candidateName={canonical.displayName}
        onChanged={changed}
        onScheduleInterview={() => { setTab("Interviews"); setScheduleAsked((n) => n + 1); }}
        onWriteEmail={() => { setTab("Messages"); setWriteAsked((n) => n + 1); }}
        onReview={review}
        roleClosed={goal.status === "closed" || goal.status === "achieved"}
        refreshKey={journeyTick}
        nextKind={app?.next_step?.kind ?? null}
        spare={!!app?.same_person?.some((e) => e.same_role && e.going_on)}
      />
    </div>
  );
}

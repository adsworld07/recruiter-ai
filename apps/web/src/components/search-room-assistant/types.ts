/**
 * Search Room Assistant — TypeScript types.
 *
 * These match the backend response schemas exactly.
 */

/* ── Response blocks ──────────────────────────────────── */

export interface TextBlock {
  type: "text";
  content: string;
}

export interface CandidateCardBlock {
  type: "candidate_card";
  candidate_id: string;
  application_id: string;
  name: string;
  summary: string | null;
  stage: string | null;
  core_met: number;
  core_total: number;
  assessments: Array<{ characteristic: string; state: string; label?: string }>;
}

export interface CandidateListBlock {
  type: "candidate_list";
  title: string | null;
  candidates: CandidateCardBlock[];
  total: number;
}

export interface ComparisonColumn {
  candidate_id: string;
  name: string;
  assessments: Record<string, string>;
}

export interface ComparisonTableBlock {
  type: "comparison_table";
  characteristics: string[];
  columns: ComparisonColumn[];
  key_difference: string | null;
}

export interface EvidenceItem {
  evidence_id: string | null;
  text: string;
  state: string;
  source_type: string | null;
  source_locator: Record<string, unknown> | null;
}

export interface EvidenceBlock {
  type: "evidence";
  candidate_name: string | null;
  characteristic_name: string | null;
  items: EvidenceItem[];
}

export interface CharacteristicSummary {
  name: string;
  description: string;
  importance: string;
  why_it_matters: string | null;
}

export interface HiringBarBlock {
  type: "hiring_bar";
  narrative: string | null;
  version: number;
  characteristics: CharacteristicSummary[];
}

export interface StatisticBlock {
  type: "statistic";
  label: string;
  value: number | string;
  detail: string | null;
}

export interface UnknownBlock {
  type: "unknown";
  candidate_name: string | null;
  characteristic_name: string | null;
  explanation: string;
  note: string;
}

export interface RelatedEvidenceBlock {
  type: "related_evidence";
  candidate_name: string | null;
  characteristic_name: string | null;
  explanation: string;
  evidence_items: EvidenceItem[];
}

export interface SourceRef {
  label: string;
  type: string;
  id: string | null;
  version: number | null;
}

export interface SourceListBlock {
  type: "source_list";
  sources: SourceRef[];
}

export interface ErrorBlock {
  type: "error";
  message: string;
  recoverable: boolean;
}

export interface RagAnswerBlock {
  type: "rag_answer";
  candidate_name: string;
  question: string;
  conclusion: string;
  spans: string[];
}

export interface ClarificationBlock {
  type: "clarification";
  message: string;
  suggestions: string[];
  /** The request each suggestion stands for, in the same order. */
  sends?: string[];
}

export interface SourcingQueryItem {
  platform: string;
  platform_name: string;
  query_string: string;
  boolean_expression: string;
  target_url: string;
  search_tips: string[];
  capabilities: string[];
}

export interface SourcingPlanBlock {
  type: "sourcing_plan";
  hiring_goal_id: string;
  role_title: string;
  target_count: number;
  sources: string[];
  queries: SourcingQueryItem[];
  instructions: string[];
  can_launch?: boolean;
}

export interface ActionConfirmationBlock {
  type: "action_confirmation";
  action_type: "update_stage" | "add_note";
  candidate_id: string;
  application_id: string;
  candidate_name: string;
  action_payload: Record<string, any>;
  reasoning: string;
  /** What was done with this card, kept with the chat. */
  outcome?: "recorded" | "dismissed" | null;
}

export interface SourcingCandidateSummary {
  application_id: string;
  candidate_name: string;
  source_platform: string;
  stage: string;
  processing_status: string;
  has_evaluation: boolean;
}

export interface SourcingRunSummaryBlock {
  type: "sourcing_run_summary";
  run_id: string;
  hiring_goal_id: string;
  status: string;
  sources: string[];
  target_count: number;
  imported_count: number;
  completed_evaluations: number;
  processing_count: number;
  failed_count: number;
  recent_candidates?: SourcingCandidateSummary[];
  candidates?: SourcingCandidateSummary[];
  next_step_guidance?: string;
  guidance?: string[];
}

export type ResponseBlock =
  | TextBlock
  | CandidateCardBlock
  | CandidateListBlock
  | ComparisonTableBlock
  | EvidenceBlock
  | HiringBarBlock
  | StatisticBlock
  | UnknownBlock
  | RelatedEvidenceBlock
  | SourceListBlock
  | RagAnswerBlock
  | ActionConfirmationBlock
  | SourcingPlanBlock
  | SourcingRunSummaryBlock
  | ErrorBlock
  | ClarificationBlock;

/* ── API types ────────────────────────────────────────── */

export interface AssistantMessageOut {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
  message_type: "text" | "structured";
  intent: string | null;
  blocks: ResponseBlock[] | null;
  sources: SourceRef[] | null;
  latency_ms: number | null;
  created_at: string;
  /** The recruiter's rating of this answer (chat audit 2.2). */
  feedback_rating?: AnswerRating;
}

export type AnswerRating = "helpful" | "wrong" | null;

export interface ChatResponse {
  conversation_id: string;
  message: AssistantMessageOut;
}

export interface ConversationSummary {
  id: string;
  title: string | null;
  message_count: number;
  created_at: string;
  updated_at: string;
}

export interface ConversationDetail {
  id: string;
  title: string | null;
  hiring_goal_id: string;
  messages: AssistantMessageOut[];
  created_at: string;
}

/* ── SSE event types ─────────────────────────────────── */

export type AssistantStreamEvent =
  | { type: "message.started"; conversation_id?: string }
  | { type: "message.progress"; text: string }
  | { type: "message.text.delta"; text: string }
  | { type: "message.block.created"; block: ResponseBlock }
  | { type: "message.completed"; intent: string; latency_ms: number; conversation_id: string; message_id?: string }
  | { type: "message.error"; message: string; conversation_id?: string; message_id?: string };

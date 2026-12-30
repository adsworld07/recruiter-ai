import type { ResponseBlock } from "../types";
import { CandidateCardBlock } from "./candidate-card";
import { CandidateListBlock } from "./candidate-list";
import { TextBlock } from "./text-block";
import { ErrorBlock } from "./error-block";
import { ClarificationBlock } from "./clarification-block";
import { StatisticBlock } from "./statistic-block";
import { HiringBarBlock } from "./hiring-bar-block";
import { SourceListBlock } from "./source-list-block";
import { EvidenceBlock } from "./evidence-block";
import { UnknownBlock } from "./unknown-block";
import { RelatedEvidenceBlock } from "./related-evidence-block";
import { ComparisonTableBlock } from "./comparison-table-block";
import { RagAnswerBlock } from "./rag-answer-block";
import { SourcingPlanBlock } from "./sourcing-plan-block";
import { SourcingRunSummaryBlock } from "./sourcing-run-summary-block";
import { ActionConfirmationBlock } from "./action-confirmation-block";

export function AssistantBlockRenderer({ blocks, hiringGoalId, messageId, onSend }: {
  blocks: ResponseBlock[];
  hiringGoalId?: string;
  /** The saved message, or null while the reply is still being saved. */
  messageId?: string | null;
  /** Sends a message in this chat, for a choice the assistant offers. */
  onSend?: (text: string) => void;
}) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "16px" }}>
      {blocks.map((block, i) => {
        switch (block.type) {
          case "text":
            return <TextBlock key={i} block={block} />;
          case "candidate_card":
            return <CandidateCardBlock key={i} block={block} />;
          case "candidate_list":
            return <CandidateListBlock key={i} block={block} />;
          case "error":
            return <ErrorBlock key={i} block={block} />;
          case "clarification":
            return <ClarificationBlock key={i} block={block} onSend={onSend} />;
          case "statistic":
            return <StatisticBlock key={i} block={block} />;
          case "hiring_bar":
            return <HiringBarBlock key={i} block={block} />;
          case "source_list":
            return <SourceListBlock key={i} block={block} />;
          case "evidence":
            return <EvidenceBlock key={i} block={block} />;
          case "unknown":
            return <UnknownBlock key={i} block={block} />;
          case "related_evidence":
            return <RelatedEvidenceBlock key={i} block={block} />;
          case "comparison_table":
            return <ComparisonTableBlock key={i} block={block} />;
          case "rag_answer":
            return <RagAnswerBlock key={i} block={block} />;
          case "action_confirmation":
            // G-17: a proposal; only the recruiter's confirmation records a decision.
            return hiringGoalId ? <ActionConfirmationBlock key={i} block={block} hiringGoalId={hiringGoalId} messageId={messageId} index={i} /> : null;
          case "sourcing_plan":
            return <SourcingPlanBlock key={i} block={block} />;
          case "sourcing_run_summary":
            return <SourcingRunSummaryBlock key={i} block={block} />;
          default:
            // A block this version doesn't know yet: say nothing rather than show a debug string.
            return null;
        }
      })}
    </div>
  );
}

import React, { useState } from "react";
import styles from "./recruiter-ai.module.css";
import { Badge } from "../ui/badge";

export interface EvidenceProps extends React.HTMLAttributes<HTMLDivElement> {
  title: string;
  judgment: "Supported" | "Partially Supported" | "Adjacent" | "Unknown" | "Absent" | "Contradicted" | "Not Assessable";
  summary: string;
  quote?: string;
  source?: string;
}

const getJudgmentVariant = (judgment: EvidenceProps["judgment"]) => {
  switch (judgment) {
    case "Supported":
      return "success";
    case "Contradicted":
    case "Absent":
      return "danger";
    case "Partially Supported":
    case "Adjacent":
      return "warning";
    default:
      return "default";
  }
};

export const Evidence = React.forwardRef<HTMLDivElement, EvidenceProps>(
  ({ className = "", title, judgment, summary, quote, source, ...props }, ref) => {
    const [expanded, setExpanded] = useState(false);

    return (
      <div ref={ref} className={`${styles.evidenceBlock} ${className}`} {...props}>
        <div className={styles.evidenceHeader}>
          <h4 className={styles.evidenceTitle}>{title}</h4>
          <Badge variant={getJudgmentVariant(judgment)}>{judgment}</Badge>
        </div>
        <p className={styles.evidenceSummary}>{summary}</p>
        
        {quote && (
          <div>
            <button 
              type="button" 
              onClick={() => setExpanded(!expanded)}
              style={{ background: 'none', border: 'none', padding: 0, color: 'var(--color-text-tertiary)', fontSize: '13px', cursor: 'pointer', textDecoration: 'underline' }}
            >
              {expanded ? "Hide evidence" : "Show evidence"}
            </button>
            
            {expanded && (
              <div className={styles.evidenceDetail}>
                <blockquote className={styles.evidenceQuote}>"{quote}"</blockquote>
                {source && <div className={styles.evidenceSource}>{source}</div>}
              </div>
            )}
          </div>
        )}
      </div>
    );
  }
);

Evidence.displayName = "Evidence";

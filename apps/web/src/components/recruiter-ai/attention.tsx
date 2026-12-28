import React from "react";
import styles from "./recruiter-ai.module.css";

export interface AttentionProps extends React.HTMLAttributes<HTMLDivElement> {
  label?: string;
  message: string;
  reason: string;
  action: React.ReactNode;
}

export const Attention = React.forwardRef<HTMLDivElement, AttentionProps>(
  ({ className = "", label = "Your Twin needs you", message, reason, action, ...props }, ref) => {
    return (
      <div ref={ref} className={`${styles.attentionBlock} ${className}`} {...props}>
        <h4 className={styles.attentionLabel}>{label}</h4>
        <p className={styles.attentionMessage}>{message}</p>
        <p className={styles.attentionReason}>{reason}</p>
        <div className={styles.attentionAction}>{action}</div>
      </div>
    );
  }
);

Attention.displayName = "Attention";

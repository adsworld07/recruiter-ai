import React from "react";
import styles from "./recruiter-ai.module.css";
import { Avatar } from "../ui/avatar";

export interface TwinCommunicationProps extends React.HTMLAttributes<HTMLDivElement> {
  message: React.ReactNode;
  action?: React.ReactNode;
}

export const TwinCommunication = React.forwardRef<HTMLDivElement, TwinCommunicationProps>(
  ({ className = "", message, action, ...props }, ref) => {
    return (
      <div ref={ref} className={`${styles.twinCommunication} ${className}`} {...props}>
        <div className={styles.twinHeader}>
          <Avatar size="small" fallback="TW" />
          <span>Your Twin</span>
        </div>
        <p className={styles.twinMessage}>{message}</p>
        {action && <div className={styles.twinAction}>{action}</div>}
      </div>
    );
  }
);

TwinCommunication.displayName = "TwinCommunication";

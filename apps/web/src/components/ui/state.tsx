import React from "react";
import { AlertCircle } from "lucide-react";
import styles from "./state.module.css";

export interface EmptyStateProps extends React.HTMLAttributes<HTMLDivElement> {
  icon?: React.ReactNode;
  title: string;
  description?: string;
  action?: React.ReactNode;
}

export const EmptyState = React.forwardRef<HTMLDivElement, EmptyStateProps>(
  ({ className = "", icon, title, description, action, ...props }, ref) => {
    return (
      <div ref={ref} className={`${styles.stateContainer} ${className}`} {...props}>
        {icon && <div className={styles.stateIcon}>{icon}</div>}
        <h3 className={styles.stateTitle}>{title}</h3>
        {description && <p className={styles.stateDescription}>{description}</p>}
        {action && <div>{action}</div>}
      </div>
    );
  }
);

EmptyState.displayName = "EmptyState";

export interface LoadingStateProps extends React.HTMLAttributes<HTMLDivElement> {
  text?: string;
}

export const LoadingState = React.forwardRef<HTMLDivElement, LoadingStateProps>(
  ({ className = "", text = "Loading...", ...props }, ref) => {
    return (
      <div ref={ref} role="status" className={`${styles.stateContainer} ${className}`} {...props}>
        {/* The words say it; a label on a plain div is ignored by screen readers (axe: aria-prohibited-attr). */}
        <div className={styles.spinner} aria-hidden="true" />
        {text ? <p className={styles.stateDescription}>{text}</p> : <span className="sr-only">Loading</span>}
      </div>
    );
  }
);

LoadingState.displayName = "LoadingState";

export interface ErrorStateProps extends React.HTMLAttributes<HTMLDivElement> {
  title?: string;
  description?: string;
  action?: React.ReactNode;
}

export const ErrorState = React.forwardRef<HTMLDivElement, ErrorStateProps>(
  ({ className = "", title = "We couldn't complete this yet.", description = "Please try again or contact support if the issue persists.", action, ...props }, ref) => {
    return (
      <div ref={ref} className={`${styles.stateContainer} ${className}`} {...props}>
        <div className={`${styles.stateIcon} ${styles.errorIcon}`}><AlertCircle size={26} aria-hidden="true" /></div>
        <h3 className={styles.stateTitle}>{title}</h3>
        {description && <p className={styles.stateDescription}>{description}</p>}
        {action && <div>{action}</div>}
      </div>
    );
  }
);

ErrorState.displayName = "ErrorState";

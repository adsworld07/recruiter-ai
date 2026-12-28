import React from "react";
import styles from "./recruiter-ai.module.css";

export interface TimelineProps extends React.HTMLAttributes<HTMLDivElement> {
  children: React.ReactNode;
}

export const Timeline = React.forwardRef<HTMLDivElement, TimelineProps>(
  ({ className = "", children, ...props }, ref) => {
    return (
      <div ref={ref} className={`${styles.timeline} ${className}`} {...props}>
        {children}
      </div>
    );
  }
);

Timeline.displayName = "Timeline";

export interface TimelineItemProps extends React.HTMLAttributes<HTMLDivElement> {
  title: string;
  description?: string;
}

export const TimelineItem = React.forwardRef<HTMLDivElement, TimelineItemProps>(
  ({ className = "", title, description, ...props }, ref) => {
    return (
      <div ref={ref} className={`${styles.timelineItem} ${className}`} {...props}>
        <div className={styles.timelineDot} />
        <h5 className={styles.timelineTitle}>{title}</h5>
        {description && <p className={styles.timelineDesc}>{description}</p>}
      </div>
    );
  }
);

TimelineItem.displayName = "TimelineItem";

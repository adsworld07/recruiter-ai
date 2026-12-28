import React from "react";
import styles from "./styles.module.css";

export interface BadgeProps extends React.HTMLAttributes<HTMLSpanElement> {
  variant?: "default" | "success" | "warning" | "danger" | "info";
}

export const Badge = React.forwardRef<HTMLSpanElement, BadgeProps>(
  ({ className = "", variant = "default", children, ...props }, ref) => {
    const classNames = [
      styles.badge,
      variant === "success" && styles.badgeSuccess,
      variant === "warning" && styles.badgeWarning,
      variant === "danger" && styles.badgeDanger,
      variant === "info" && styles.badgeInfo,
      className,
    ].filter(Boolean).join(" ");

    return (
      <span ref={ref} className={classNames} {...props}>
        {children}
      </span>
    );
  }
);

Badge.displayName = "Badge";

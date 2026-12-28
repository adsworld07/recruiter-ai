import React from "react";
import styles from "./layout.module.css";

export interface PageHeaderProps extends Omit<React.HTMLAttributes<HTMLDivElement>, "title"> {
  title: React.ReactNode;
  subtitle?: React.ReactNode;
  actions?: React.ReactNode;
}

export const PageHeader = React.forwardRef<HTMLDivElement, PageHeaderProps>(
  ({ className = "", title, subtitle, actions, ...props }, ref) => {
    return (
      <header ref={ref} className={`${styles.pageHeader} ${className}`} {...props}>
        <div>
          <h1 className={styles.pageHeaderTitle}>{title}</h1>
          {subtitle && <p className={styles.pageHeaderSubtitle}>{subtitle}</p>}
        </div>
        {actions && <div>{actions}</div>}
      </header>
    );
  }
);

PageHeader.displayName = "PageHeader";

import React from "react";
import styles from "./layout.module.css";

export interface SectionProps extends React.HTMLAttributes<HTMLElement> {}

export const Section = React.forwardRef<HTMLElement, SectionProps>(
  ({ className = "", children, ...props }, ref) => {
    return (
      <section ref={ref} className={`${styles.section} ${className}`} {...props}>
        {children}
      </section>
    );
  }
);

Section.displayName = "Section";

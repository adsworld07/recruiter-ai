import React from "react";
import styles from "./styles.module.css";

export interface DividerProps extends React.HTMLAttributes<HTMLHRElement> {
  orientation?: "horizontal" | "vertical";
}

export const Divider = React.forwardRef<HTMLHRElement, DividerProps>(
  ({ className = "", orientation = "horizontal", ...props }, ref) => {
    const classNames = [
      styles.divider,
      orientation === "vertical" && styles.dividerVertical,
      className,
    ].filter(Boolean).join(" ");

    return (
      <hr ref={ref} className={classNames} aria-orientation={orientation} {...props} />
    );
  }
);

Divider.displayName = "Divider";

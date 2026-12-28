import React from "react";
import styles from "./layout.module.css";

export interface StackProps extends React.HTMLAttributes<HTMLDivElement> {
  gap?: number;
  as?: React.ElementType;
}

export const Stack = React.forwardRef<HTMLDivElement, StackProps>(
  ({ className = "", gap = 16, as: Component = "div", style, children, ...props }, ref) => {
    return (
      <Component
        ref={ref}
        className={`${styles.stack} ${className}`}
        style={{ gap: `${gap}px`, ...style }}
        {...props}
      >
        {children}
      </Component>
    );
  }
);

Stack.displayName = "Stack";

export interface RowProps extends React.HTMLAttributes<HTMLDivElement> {
  gap?: number;
  justify?: "flex-start" | "flex-end" | "center" | "space-between" | "space-around";
  align?: "flex-start" | "flex-end" | "center" | "stretch" | "baseline";
  as?: React.ElementType;
}

export const Row = React.forwardRef<HTMLDivElement, RowProps>(
  ({ className = "", gap = 16, justify = "flex-start", align = "center", as: Component = "div", style, children, ...props }, ref) => {
    return (
      <Component
        ref={ref}
        className={`${styles.row} ${className}`}
        style={{ gap: `${gap}px`, justifyContent: justify, alignItems: align, ...style }}
        {...props}
      >
        {children}
      </Component>
    );
  }
);

Row.displayName = "Row";

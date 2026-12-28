import React from "react";
import styles from "./styles.module.css";

export interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: "primary" | "ghost" | "danger";
  size?: "default" | "small";
  fullWidth?: boolean;
}

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className = "", variant = "primary", size = "default", fullWidth, children, ...props }, ref) => {
    const classNames = [
      styles.button,
      variant === "primary" && styles.buttonPrimary,
      variant === "ghost" && styles.buttonGhost,
      variant === "danger" && styles.buttonDanger,
      size === "small" && styles.buttonSmall,
      fullWidth && styles.buttonFull,
      className,
    ].filter(Boolean).join(" ");

    return (
      <button ref={ref} className={classNames} {...props}>
        {children}
      </button>
    );
  }
);

Button.displayName = "Button";

export const IconButton = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className = "", ...props }, ref) => {
    return (
      <button ref={ref} className={`${styles.iconButton} ${className}`} {...props} />
    );
  }
);

IconButton.displayName = "IconButton";

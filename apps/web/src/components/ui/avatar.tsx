import React from "react";
import styles from "./styles.module.css";

export interface AvatarProps extends React.HTMLAttributes<HTMLDivElement> {
  src?: string;
  alt?: string;
  fallback?: string;
  size?: "small" | "medium" | "large";
}

export const Avatar = React.forwardRef<HTMLDivElement, AvatarProps>(
  ({ className = "", src, alt, fallback, size = "medium", ...props }, ref) => {
    const classNames = [
      styles.avatar,
      size === "small" && styles.avatarSmall,
      size === "medium" && styles.avatarMedium,
      size === "large" && styles.avatarLarge,
      className,
    ].filter(Boolean).join(" ");

    return (
      <div ref={ref} className={classNames} {...props}>
        {src ? (
          <img src={src} alt={alt || "Avatar"} />
        ) : (
          <span>{fallback?.substring(0, 2).toUpperCase() || "?"}</span>
        )}
      </div>
    );
  }
);

Avatar.displayName = "Avatar";

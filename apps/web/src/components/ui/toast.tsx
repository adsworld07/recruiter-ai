"use client";

import React, { createContext, useContext, useState, useCallback } from "react";

export interface Toast {
  id: string;
  message: string;
  type?: "success" | "error" | "info";
}

interface ToastContextValue {
  showToast: (message: string, type?: "success" | "error" | "info") => void;
}

const ToastContext = createContext<ToastContextValue | null>(null);

export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);

  const showToast = useCallback((message: string, type: "success" | "error" | "info" = "info") => {
    const id = Math.random().toString(36).substring(2, 9);
    setToasts((prev) => [...prev, { id, message, type }]);
    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 4000);
  }, []);

  return (
    <ToastContext.Provider value={{ showToast }}>
      {children}
      <div
        aria-live="polite"
        aria-atomic="true"
        style={{
          position: "fixed",
          bottom: "84px",
          right: "24px",
          display: "flex",
          flexDirection: "column",
          gap: "8px",
          zIndex: 9999,
          pointerEvents: "none",
        }}
      >
        {toasts.map((toast) => {
          const edge = toast.type === "success" ? "var(--shown)" : toast.type === "error" ? "var(--danger)" : "var(--action)";

          return (
            <div
              key={toast.id}
              role="status"
              style={{
                pointerEvents: "auto",
                background: "var(--panel)",
                border: "1px solid var(--rule)",
                borderLeft: `4px solid ${edge}`,
                color: "var(--text)",
                borderRadius: "var(--round, 6px)",
                padding: "10px 16px",
                fontSize: "14px",
                fontWeight: 500,
                boxShadow: "var(--lift-2)",
                animation: "appear var(--quick)",
                maxWidth: "360px",
                wordBreak: "break-word",
              }}
            >
              {toast.message}
            </div>
          );
        })}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast() {
  const context = useContext(ToastContext);
  if (!context) {
    return {
      showToast: (msg: string) => {
        // Fallback if rendered outside provider
        console.log("[Toast]", msg);
      },
    };
  }
  return context;
}

"use client";

import "./globals.css";

/** Replaces the root layout when it fails, so it brings its own document; it
 * imports the tokens itself (the root layout's styles are not loaded here). */
export default function GlobalError({ retry }: { error: unknown; retry: () => void }) {
  return (
    <html lang="en">
      <body
        style={{
          margin: 0,
          minHeight: "100vh",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          fontFamily: "var(--face)",
          background: "var(--ground)",
          color: "var(--text)",
        }}
      >
        <title>Something went wrong · Recruiter AI</title>
        <main style={{ maxWidth: 420, padding: 24, textAlign: "center" }}>
          <h1 style={{ fontSize: "20px", margin: "0 0 8px" }}>Something went wrong</h1>
          <p style={{ color: "var(--text-2)", margin: "0 0 16px" }}>
            Recruiter AI couldn&apos;t load. Nothing you saved was lost. Try again in a moment.
          </p>
          <button
            type="button"
            onClick={() => retry()}
            style={{
              padding: "8px 16px",
              borderRadius: "var(--round-l)",
              border: "none",
              background: "var(--action)",
              color: "var(--panel)",
              cursor: "pointer",
              font: "inherit",
            }}
          >
            Try again
          </button>
        </main>
      </body>
    </html>
  );
}

"use client";

/**
 * The Chrome extension: a small form in the browser toolbar for adding a person,
 * with their resume, to a role. It never reads the page the recruiter is on.
 */


import styles from "./settings.module.css";
import { BrandLabel } from "@/components/ui/brand-logo";

const STORE_URL = process.env.NEXT_PUBLIC_EXTENSION_STORE_URL || "";
const DOWNLOAD_URL = process.env.NEXT_PUBLIC_EXTENSION_DOWNLOAD_URL || "/downloads/recruiter-ai-assistant.zip";

export function ExtensionPanel() {
  return (
    <div className={styles.panel}>
      <div className={styles.panelHeader}>
        <h2 className={styles.panelTitle}>
          <BrandLabel brand="chrome" size={20}>Chrome extension</BrandLabel>
        </h2>
        <p className={styles.panelDescription}>
          Add someone to a role from the browser toolbar: type their details and attach their resume. It doesn&apos;t read the
          pages you visit, and nobody is contacted.
        </p>
      </div>
      <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", marginBottom: "10px" }}>
        {STORE_URL ? (
          <a className={styles.buttonPrimary} href={STORE_URL} target="_blank" rel="noreferrer" style={{ textDecoration: "none" }}>
            Add to Chrome
          </a>
        ) : (
          <a className={styles.buttonGhost} href={DOWNLOAD_URL} download style={{ textDecoration: "none" }}>
            Download the extension
          </a>
        )}
      </div>
      {!STORE_URL && (
        <ol style={{ margin: 0, paddingLeft: "18px", fontSize: "13px", color: "var(--color-text-secondary)", lineHeight: 1.6 }}>
          <li>Unzip the download.</li>
          <li>
            In Chrome, open <code>chrome://extensions</code> and turn on <strong>Developer mode</strong> (top right).
          </li>
          <li>
            Click <strong>Load unpacked</strong> and choose the unzipped folder.
          </li>
          <li>Pin Recruiter AI from the puzzle icon, then sign in with your Recruiter AI email and password.</li>
        </ol>
      )}
      <p style={{ margin: "10px 0 0", fontSize: "13px", color: "var(--color-text-secondary)" }}>
        Then click the Recruiter AI icon and choose the role once; it is remembered.
      </p>
    </div>
  );
}

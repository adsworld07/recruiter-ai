"use client";

import { useState } from "react";
import { useSearchParams, useRouter } from "next/navigation";
import styles from "./settings.module.css";
import { User, Building2, Bell, Plug, Lock, Sliders, CalendarDays, Sparkles } from "lucide-react";

import ProfileSection from "./profile-section";
import OrganizationSection from "./organization-section";
import NotificationsSection from "./notifications-section";
import IntegrationsSection from "./integrations-section";
import CalendarSection from "./calendar-section";
import SecuritySection from "./security-section";
import PreferencesSection from "./preferences-section";
import AssistantSection from "./assistant-section";

export type SettingsTab =
  | "profile"
  | "organization"
  | "assistant"
  | "notifications"
  | "calendar"
  | "integrations"
  | "security"
  | "preferences";

interface TabItem {
  id: SettingsTab;
  label: string;
  icon: typeof User;
}

const TABS: TabItem[] = [
  { id: "profile", label: "Profile", icon: User },
  { id: "organization", label: "Workspace", icon: Building2 },
  { id: "assistant", label: "Assistant", icon: Sparkles },
  { id: "notifications", label: "Notifications", icon: Bell },
  { id: "calendar", label: "Calendar", icon: CalendarDays },
  { id: "integrations", label: "Integrations", icon: Plug },
  { id: "security", label: "Security", icon: Lock },
  { id: "preferences", label: "Preferences", icon: Sliders },
];

export default function SettingsView() {
  const searchParams = useSearchParams();
  const router = useRouter();
  const asked = searchParams.get("tab");
  // "twin" is what links made before the section was renamed say.
  const initialTab = (asked === "twin" ? "assistant" : asked || "profile") as SettingsTab;
  const [activeTab, setActiveTab] = useState<SettingsTab>(
    TABS.some((t) => t.id === initialTab) ? initialTab : "profile"
  );

  const handleSelectTab = (tab: SettingsTab) => {
    setActiveTab(tab);
    router.replace(`/settings?tab=${tab}`);
  };

  return (
    <div className={styles.container}>
      <header className={`page-header ${styles.header}`}>
        <div>
          <h1>Settings</h1>
          <p className="page-subtitle">
            Your account, your workspace and team, and how Recruiter AI reaches you.
          </p>
        </div>
        <nav className={styles.nav} aria-label="Settings sections">
          {TABS.map((tab) => {
            const isActive = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                className={`${styles.navButton} ${isActive ? styles.navButtonActive : ""}`}
                onClick={() => handleSelectTab(tab.id)}
                aria-current={isActive ? "page" : undefined}
              >
                <span>{tab.label}</span>
              </button>
            );
          })}
        </nav>
      </header>

      <div>

        {/* Tab Content */}
        <section className={styles.content} aria-label={TABS.find((t) => t.id === activeTab)?.label}>
          {activeTab === "profile" && <ProfileSection />}
          {activeTab === "organization" && <OrganizationSection />}
          {activeTab === "assistant" && <AssistantSection />}
          {activeTab === "notifications" && <NotificationsSection />}
          {activeTab === "calendar" && <CalendarSection />}
          {activeTab === "integrations" && <IntegrationsSection />}
          {activeTab === "security" && <SecuritySection />}
          {activeTab === "preferences" && <PreferencesSection />}
        </section>
      </div>
    </div>
  );
}

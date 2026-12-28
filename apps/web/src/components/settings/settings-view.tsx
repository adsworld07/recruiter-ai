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
import TwinSection from "./twin-section";

export type SettingsTab =
  | "profile"
  | "organization"
  | "twin"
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
  { id: "twin", label: "Your Twin", icon: Sparkles },
  { id: "notifications", label: "Notifications", icon: Bell },
  { id: "calendar", label: "Calendar", icon: CalendarDays },
  { id: "integrations", label: "Integrations", icon: Plug },
  { id: "security", label: "Security", icon: Lock },
  { id: "preferences", label: "Preferences", icon: Sliders },
];

export default function SettingsView() {
  const searchParams = useSearchParams();
  const router = useRouter();
  const initialTab = (searchParams.get("tab") as SettingsTab) || "profile";
  const [activeTab, setActiveTab] = useState<SettingsTab>(
    TABS.some((t) => t.id === initialTab) ? initialTab : "profile"
  );

  const handleSelectTab = (tab: SettingsTab) => {
    setActiveTab(tab);
    router.replace(`/settings?tab=${tab}`);
  };

  return (
    <div className={styles.container}>
      <header className={styles.header}>
        <h1 className={styles.title}>Settings</h1>
        <p className={styles.description}>
          Your account, your workspace and team, and how Recruiter AI reaches you.
        </p>
      </header>

      <div className={styles.layout}>
        {/* Secondary Navigation */}
        <nav className={styles.nav} aria-label="Settings sections">
          {TABS.map((tab) => {
            const Icon = tab.icon;
            const isActive = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                className={`${styles.navButton} ${isActive ? styles.navButtonActive : ""}`}
                onClick={() => handleSelectTab(tab.id)}
                aria-current={isActive ? "page" : undefined}
              >
                <Icon size={16} className={styles.navIcon} aria-hidden="true" />
                <span>{tab.label}</span>
              </button>
            );
          })}
        </nav>

        {/* Tab Content */}
        <section className={styles.content} aria-label={TABS.find((t) => t.id === activeTab)?.label}>
          {activeTab === "profile" && <ProfileSection />}
          {activeTab === "organization" && <OrganizationSection />}
          {activeTab === "twin" && <TwinSection />}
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

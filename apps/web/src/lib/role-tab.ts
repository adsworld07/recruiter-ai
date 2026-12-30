export type RoleTab = "assistant" | "candidates";

/** Which tab a role opens on: its candidates, where the work is, unless the link asks for the
 * assistant ("twin" in links made before the tab was renamed). A deep-linked candidate always
 * opens over the list. */
export function landingTab(tabParam: string | null, candidateId: string | null): RoleTab {
  return (tabParam === "assistant" || tabParam === "twin") && !candidateId ? "assistant" : "candidates";
}

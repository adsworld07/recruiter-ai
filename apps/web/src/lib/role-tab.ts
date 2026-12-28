export type RoleTab = "twin" | "candidates";

/** Which tab a role opens on (D41): its candidates, where the work is, unless the
 * link asks for the Twin. A deep-linked candidate always opens over the list. */
export function landingTab(tabParam: string | null, candidateId: string | null): RoleTab {
  return tabParam === "twin" && !candidateId ? "twin" : "candidates";
}

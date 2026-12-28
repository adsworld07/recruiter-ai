import { CheckCircle2, Circle, HelpCircle, MinusCircle, XCircle } from "lucide-react";

/** One meaning per judgment state, everywhere the Twin shows it. A partly shown
 * requirement is never drawn like a shown one. */
export function evidenceStateLabel(state: string | undefined): string {
  switch (state) {
    case "supported":
    case "strong":
      return "shown";
    case "partially_supported":
    case "adjacent":
    case "related":
      return "partly shown";
    case "absent":
    case "contradicted":
      return "not met"; // the panel's word for both (VERDICT.against)
    default:
      return "not settled yet";
  }
}

export function EvidenceStateIcon({ state, size = 14 }: { state: string | undefined; size?: number }) {
  const label = evidenceStateLabel(state);
  const common = { size, "aria-label": label, role: "img" as const };
  if (label === "shown") return <CheckCircle2 {...common} style={{ color: "var(--positive)" }} />;
  if (label === "partly shown") return <Circle {...common} style={{ color: "var(--warning)" }} />;
  if (state === "contradicted") return <XCircle {...common} style={{ color: "var(--negative, var(--color-danger))" }} />;
  if (state === "absent") return <MinusCircle {...common} style={{ color: "var(--text-tertiary)" }} />;
  return <HelpCircle {...common} style={{ color: "var(--text-tertiary)" }} />;
}

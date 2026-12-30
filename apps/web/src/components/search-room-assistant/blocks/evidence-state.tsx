/** One meaning per judgment state, everywhere the assistant shows it. A partly shown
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

const VERDICT_CLASS: Record<string, string> = { shown: "shown", "partly shown": "partly", "not met": "against", "not settled yet": "open" };

/** The square every other screen uses for the same state, with its words beside it. */
export function EvidenceStateMark({ state }: { state: string | undefined }) {
  const label = evidenceStateLabel(state);
  return <span className={`verdict verdict--${VERDICT_CLASS[label]}`}>{label}</span>;
}

/** The square alone, for a row that carries its own words. */
export function EvidenceStateIcon({ state }: { state: string | undefined }) {
  const label = evidenceStateLabel(state);
  return <span role="img" aria-label={label} className={`verdict verdict--${VERDICT_CLASS[label]}`} />;
}

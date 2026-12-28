/** Candidate-facing wording for stored job fields ("full_time" → "Full-time"). */
const LABELS: Record<string, string> = {
  hybrid: "Hybrid",
  remote: "Remote",
  onsite: "On-site",
  on_site: "On-site",
  "on-site": "On-site",
  in_office: "On-site",
  full_time: "Full-time",
  "full-time": "Full-time",
  part_time: "Part-time",
  "part-time": "Part-time",
  contract: "Contract",
  contractor: "Contract",
  internship: "Internship",
  temporary: "Temporary",
  freelance: "Freelance",
};

export function jobLabel(value: string | null | undefined): string {
  if (!value) return "";
  const key = value.trim().toLowerCase();
  if (LABELS[key]) return LABELS[key];
  const spaced = value.trim().replace(/[_-]+/g, " ");
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

/** A plain-text summary for link previews: no markdown bullets, at most `max` characters. */
export function previewText(description: string | null | undefined, max = 200): string {
  const plain = (description || "")
    .replace(/^#+\s*/gm, "")
    .replace(/^[•*-]\s*/gm, "")
    .replace(/\*\*|__/g, "")
    .replace(/\s+/g, " ")
    .trim();
  if (plain.length <= max) return plain;
  const cut = plain.slice(0, max - 1);
  return `${cut.slice(0, cut.lastIndexOf(" ") > 0 ? cut.lastIndexOf(" ") : cut.length)}…`;
}

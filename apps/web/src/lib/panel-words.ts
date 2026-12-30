/**
 * The assistant's chat and the candidate panel name a requirement's state with the
 * same words (partner-ready brief, item 7; D43 and the panel's VERDICT labels):
 * Shown · Partly shown · Not met · Not settled yet.
 *
 * The chat engine checks the model's prose against its own fixed words
 * ("not established", "judged absent", "contradicted"); they are translated
 * here, when an answer is shown, so stored answers read the same way too.
 * Quoted text (a resume line, a client's note) is never changed.
 */
const SWAPS: [RegExp, string][] = [
  // Two ways of not meeting something, one word for both here.
  [/\bjudged absent or contradicted\b/g, "not met"],
  [/\bJudged absent or contradicted\b/g, "Not met"],
  [/\bnot established\b/g, "not settled yet"],
  [/\bNot established\b/g, "Not settled yet"],
  [/\bjudged absent\b/g, "not met"],
  [/\bJudged absent\b/g, "Not met"],
  [/\bjudged against\b/g, "not met"],
  [/\bJudged against\b/g, "Not met"],
  [/\bcontradicted\b/g, "not met"],
  [/\bContradicted\b/g, "Not met"],
  [/^No reliable evidence found in the available resume\.$/, "Nothing on the resume settles this."],
];

/** Quoted runs ("…", “…”) are kept as written. */
const QUOTED = /(“[^”]*”|"[^"\n]*")/g;

export function inPanelWords(text: string): string;
export function inPanelWords(text: string | null | undefined): string | null | undefined;
export function inPanelWords(text: string | null | undefined) {
  if (!text) return text;
  return text
    .split(QUOTED)
    .map((part, i) => (i % 2 === 1 ? part : SWAPS.reduce((s, [rx, to]) => s.replace(rx, to), part)))
    .join("");
}

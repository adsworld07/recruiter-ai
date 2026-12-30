const STRUCTURED_MARKER = "[Structured Answers Provided]:";

/** Splits a stored user turn into the recruiter's own words and their answers to the assistant's questions. */
export function parseUserTurn(content: string): { text: string; answers: { question: string; answer: string }[] } {
  const at = content.indexOf(STRUCTURED_MARKER);
  if (at === -1) return { text: content, answers: [] };
  const text = content.slice(0, at).trim();
  const answers = content
    .slice(at + STRUCTURED_MARKER.length)
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => {
      const m = line.match(/^Decision on '(.*)':\s*(.*)$/);
      return m ? { question: m[1], answer: m[2].trim() } : { question: "", answer: line };
    });
  return { text, answers };
}

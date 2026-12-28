export const TWIN_SUGGESTIONS = [
  "Who are the strongest candidates?",
  "What are we looking for in this role?",
  "Compare my top candidates",
  "Which candidates have unknown experience?",
  "Source candidates on LinkedIn or Naukri",
];

/** Before anyone has been read, only offer questions that have an answer. */
export const TWIN_SUGGESTIONS_NO_CANDIDATES = [
  "What are we looking for in this role?",
  "Source candidates on LinkedIn or Naukri",
];

/** The first thing the conversation shows: one line, then a few ways in. */
export function TwinEmptyState({
  onSuggest,
  hasCandidates = true,
}: {
  onSuggest: (text: string) => void;
  /** False while the role has no candidates yet. */
  hasCandidates?: boolean;
}) {
  const suggestions = hasCandidates ? TWIN_SUGGESTIONS : TWIN_SUGGESTIONS_NO_CANDIDATES;
  return (
    <div className="twin-empty">
      <p className="twin-empty-lead">
        {hasCandidates
          ? "Ask anything about this role. I answer from the resumes I have read and quote what I found."
          : "No one to read yet. I can walk you through the hiring bar, or plan where to find people."}
      </p>
      <div className="twin-suggestions" role="group" aria-label="Suggested questions">
        {suggestions.map((suggestion) => (
          <button key={suggestion} type="button" className="twin-suggestion" onClick={() => onSuggest(suggestion)}>
            {suggestion}
          </button>
        ))}
      </div>
    </div>
  );
}

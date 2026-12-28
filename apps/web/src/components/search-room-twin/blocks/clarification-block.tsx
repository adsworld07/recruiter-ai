import type { ClarificationBlock as ClarificationBlockType } from "../types";

/** A question from the Twin, with the answers it can take. Pressing one sends
 * the whole request it stands for (`sends`), so nothing has to be typed again. */
export function ClarificationBlock({ block, onSend }: { block: ClarificationBlockType; onSend?: (text: string) => void }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
      <p style={{ margin: 0, fontSize: "15px", color: "var(--color-text-primary)", whiteSpace: "pre-wrap" }}>{block.message}</p>
      {block.suggestions.length > 0 && (onSend ? (
        <div className="twin-suggestions" role="group" aria-label="Choose one">
          {block.suggestions.map((suggestion, i) => (
            <button key={suggestion} type="button" className="twin-suggestion" onClick={() => onSend(block.sends?.[i] ?? suggestion)}>
              {suggestion}
            </button>
          ))}
        </div>
      ) : (
        <ul style={{ margin: 0, paddingLeft: "18px", fontSize: "14px", color: "var(--color-text-secondary)" }}>
          {block.suggestions.map((suggestion) => <li key={suggestion}>{suggestion}</li>)}
        </ul>
      ))}
    </div>
  );
}

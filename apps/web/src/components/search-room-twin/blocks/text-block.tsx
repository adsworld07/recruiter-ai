import { Fragment } from "react";
import type { TextBlock as TextBlockType } from "../types";
import { inPanelWords } from "@/lib/panel-words";

/** **bold** spans as <strong>; everything else as plain text (React escapes it). */
export function renderInline(text: string) {
  return text.split(/(\*\*[^*\n]+\*\*)/g).map((part, i) =>
    part.length > 4 && part.startsWith("**") && part.endsWith("**") ? (
      <strong key={i}>{part.slice(2, -2)}</strong>
    ) : (
      <Fragment key={i}>{part}</Fragment>
    )
  );
}

type Part = { kind: "p"; text: string } | { kind: "ul" | "ol"; items: string[] };

/** Splits text into paragraphs and "- " / "1. " list runs, so a list reads as a list. */
function toParts(text: string): Part[] {
  const parts: Part[] = [];
  let para: string[] = [];
  const flush = () => {
    if (para.length) parts.push({ kind: "p", text: para.join("\n") });
    para = [];
  };
  for (const line of text.split("\n")) {
    const bullet = /^\s*[-•]\s+(.*)$/.exec(line);
    const numbered = /^\s*\d{1,2}[.)]\s+(.*)$/.exec(line);
    const item = bullet ?? numbered;
    if (item) {
      const kind = bullet ? "ul" : "ol";
      flush();
      const last = parts[parts.length - 1];
      if (last && last.kind === kind) last.items.push(item[1]);
      else parts.push({ kind, items: [item[1]] });
    } else if (line.trim() === "") {
      flush();
    } else {
      para.push(line);
    }
  }
  flush();
  return parts;
}

export function TextBlock({ block }: { block: TextBlockType }) {
  return (
    <div
      style={{
        fontSize: "15px",
        lineHeight: 1.55,
        color: "var(--text-primary)",
        display: "flex",
        flexDirection: "column",
        gap: "8px",
      }}
    >
      {toParts(inPanelWords(block.content)).map((part, i) => {
        if (part.kind === "p") {
          return (
            <p key={i} style={{ margin: 0, whiteSpace: "pre-wrap" }}>
              {renderInline(part.text)}
            </p>
          );
        }
        const List = part.kind;
        return (
          <List key={i} style={{ margin: 0, paddingLeft: "20px", display: "flex", flexDirection: "column", gap: "4px" }}>
            {part.items.map((item, j) => (
              <li key={j}>{renderInline(item)}</li>
            ))}
          </List>
        );
      })}
    </div>
  );
}

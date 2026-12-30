import type { SourceListBlock as SourceListBlockType } from "../types";

/**
 * What the answer was built from. One quiet line, opened on demand: the
 * provenance is always one click away, but it never repeats a list the answer
 * already shows.
 */
export function SourceListBlock({ block }: { block: SourceListBlockType }) {
  if (block.sources.length === 0) return null;
  const n = block.sources.length;

  return (
    <details className="assistant-sources">
      <summary>
        Based on {n} {n === 1 ? "source" : "sources"}
      </summary>
      <ul>
        {block.sources.map((source, i) => (
          <li key={i} title={`Source: ${source.type}`}>
            {source.label}
          </li>
        ))}
      </ul>
    </details>
  );
}

/// <reference types="@testing-library/jest-dom" />
import { render, screen } from "@testing-library/react";
import { describe, it, expect } from "vitest";
import { AssistantBlockRenderer } from "./renderer";

describe("related evidence in the assistant's answers", () => {
  it("renders the block instead of a debug placeholder", () => {
    const { container } = render(
      <AssistantBlockRenderer
        blocks={[
          {
            type: "related_evidence",
            candidate_name: "Vikram",
            characteristic_name: "Airflow",
            explanation: "Related, not the same: he used Luigi.",
            evidence_items: [{ evidence_id: "e1", text: "Orchestrated ETL with Luigi.", state: "related", source_type: "resume", source_locator: null }],
          },
        ]}
      />,
    );
    expect(screen.getByText("Related to Airflow")).toBeInTheDocument();
    expect(screen.getByText(/Orchestrated ETL with Luigi/)).toBeInTheDocument();
    expect(container.textContent).not.toContain("Unsupported");
  });
});

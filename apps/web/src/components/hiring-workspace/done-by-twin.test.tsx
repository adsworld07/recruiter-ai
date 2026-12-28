/// <reference types="@testing-library/jest-dom" />
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { DoneByTwin } from "./done-by-twin";
import * as api from "@/lib/api";

vi.mock("@/lib/api", () => ({ listDoneByTwin: vi.fn() }));

const row = (over: Partial<api.DoneByTwin>): api.DoneByTwin => ({
  id: "e1", title: "Feedback Requested", text: "Dev was asked for feedback.", at: "2026-12-19T09:00:00Z", actor: "twin",
  application_id: "a1", candidate_name: "Asha", hiring_goal_id: "g1", role_title: "Engineer", ...over,
});

describe("Done by your Twin (Twin tab)", () => {
  it("problem 4: an entry the record says the Twin did is led by the Twin glyph; one it can't attribute has none", async () => {
    vi.mocked(api.listDoneByTwin).mockResolvedValue([row({}), row({ id: "e2", text: "An older entry.", actor: null })]);
    render(<DoneByTwin hiringGoalId="g1" />);
    expect((await screen.findByText("Dev was asked for feedback.")).parentElement!.querySelector(".twin-glyph")).not.toBeNull();
    expect(screen.getByText("Dev was asked for feedback.").parentElement).toHaveClass("done-by-twin-text");
    expect(screen.getByText("An older entry.")).not.toHaveClass("done-by-twin-text");
    expect(screen.getByText("An older entry.").parentElement!.querySelector(".twin-glyph")).toBeNull();
  });
});

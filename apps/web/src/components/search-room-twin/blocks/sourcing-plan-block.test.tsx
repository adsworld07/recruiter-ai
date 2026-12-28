import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { describe, it, expect, vi } from "vitest";
import { SourcingPlanBlock } from "./sourcing-plan-block";
import * as api from "@/lib/api";

vi.mock("@/lib/api", () => ({ createSourcingRun: vi.fn() }));
import type { SourcingPlanBlock as SourcingPlanBlockType } from "../types";

const mockBlock: SourcingPlanBlockType = {
  type: "sourcing_plan",
  hiring_goal_id: "goal-123",
  role_title: "Staff Platform Engineer",
  target_count: 20,
  sources: ["linkedin", "naukri", "github"],
  queries: [
    {
      platform: "linkedin",
      platform_name: "LinkedIn",
      query_string: "Staff Platform Engineer Kubernetes",
      boolean_expression: '"Staff Platform Engineer" AND "Kubernetes"',
      target_url: "https://www.linkedin.com/search/results/people/?keywords=test",
      search_tips: ["Use People filter tab", "Target relevant industries"],
      capabilities: ["query_generation", "assisted_search"],
    },
    {
      platform: "naukri",
      platform_name: "Naukri",
      query_string: "Staff Platform Engineer",
      boolean_expression: '"Staff Platform Engineer"',
      target_url: "https://www.naukri.com/candidates?keywords=test",
      search_tips: ["Filter by 30-day active profiles"],
      capabilities: ["query_generation", "assisted_search"],
    },
  ],
  instructions: [
    "Open search links in new tabs.",
    "Add the people you choose with their resume.",
  ],
  can_launch: true,
};

describe("SourcingPlanBlock Component", () => {
  it("renders role title, target count, and platforms", () => {
    render(<SourcingPlanBlock block={mockBlock} />);

    expect(screen.getByText("Staff Platform Engineer")).toBeDefined();
    expect(screen.getByText("Aiming for 20 candidates")).toBeDefined();
    expect(screen.getByText("LinkedIn")).toBeDefined();
    expect(screen.getByText("Naukri")).toBeDefined();
    expect(screen.getAllByText("You run this").length).toBe(2);
  });

  it("renders boolean query expressions and open search links", () => {
    render(<SourcingPlanBlock block={mockBlock} />);

    expect(screen.getByText('"Staff Platform Engineer" AND "Kubernetes"')).toBeDefined();
    const searchLinks = screen.getAllByRole("link", { name: /Open search/i });
    expect(searchLinks.length).toBe(2);
    expect(searchLinks[0].getAttribute("href")).toBe("https://www.linkedin.com/search/results/people/?keywords=test");
  });

  it("toggles search tips accordion", () => {
    render(<SourcingPlanBlock block={mockBlock} />);

    const tipsButton = screen.getByText("Show search tips (2)");
    expect(tipsButton).toBeDefined();

    fireEvent.click(tipsButton);
    expect(screen.getByText("Use People filter tab")).toBeDefined();
    expect(screen.getByText("Hide search tips")).toBeDefined();
  });

  it("renders the instructions", () => {
    render(<SourcingPlanBlock block={mockBlock} />);

    expect(screen.getByText("Adding people")).toBeDefined();
    expect(screen.getByText("Open search links in new tabs.")).toBeDefined();
    expect(screen.getByText("Add the people you choose with their resume.")).toBeDefined();
  });

  it("starts a session through the real API path (it used to post to /api/recruiter-ai/..., which does not exist)", async () => {
    vi.mocked(api.createSourcingRun).mockResolvedValue({ id: "run-1" } as api.SourcingRunOut);
    render(<SourcingPlanBlock block={mockBlock} />);
    fireEvent.click(screen.getByRole("button", { name: /Track this sourcing run/i }));
    await waitFor(() => expect(screen.getByText(/Tracking this run/)).toBeDefined());
    expect(api.createSourcingRun).toHaveBeenCalledWith("goal-123", { sources: ["linkedin", "naukri", "github"], target_count: 20 });
  });
});

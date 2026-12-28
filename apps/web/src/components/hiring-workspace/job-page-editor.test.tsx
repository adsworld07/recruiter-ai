import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import { JobPageEditor, keepGap, keptGap, newOnlyInHere } from "./job-page-editor";

const goal = {
  id: "g1", public_job: {
    public_title: "Backend Engineer", public_description: "Join us.\n\nAbout the role\n\nBuild payments.\n\nWhat you'll do\n\n• Ship",
    location: "Pune", work_mode: "hybrid", employment_type: "full_time", pay: null,
  },
} as unknown as api.HiringGoalOut;

describe("JobPageEditor (B-03, F-08, F-15)", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("saves what changed and can clear a fact", async () => {
    const save = vi.spyOn(api, "editPublicJob").mockResolvedValue(goal);
    const onSaved = vi.fn();
    render(<JobPageEditor goal={goal} onSaved={onSaved} onCancel={vi.fn()} />);
    expect(screen.getByLabelText("About the role")).toHaveValue("Build payments.");
    fireEvent.change(screen.getByLabelText("About the role"), { target: { value: "Build card payments." } });
    fireEvent.change(screen.getByLabelText("Location"), { target: { value: "" } });
    fireEvent.change(screen.getByLabelText("Pay"), { target: { value: "₹30–40 lakh a year" } });
    fireEvent.click(screen.getByRole("button", { name: "Save job page" }));
    await waitFor(() => expect(onSaved).toHaveBeenCalledWith(goal));
    expect(save).toHaveBeenCalledWith("g1", {
      public_title: "Backend Engineer",
      public_description: "Join us.\n\nAbout the role\n\nBuild card payments.\n\nWhat you'll do\n\n• Ship",
      location: "", work_mode: "hybrid", employment_type: "full_time", pay: "₹30–40 lakh a year",
    });
  });

  it("keeps a work mode it doesn't know", () => {
    render(<JobPageEditor goal={{ ...goal, public_job: { ...goal.public_job!, work_mode: "in_office" } }} onSaved={vi.fn()} onCancel={vi.fn()} />);
    expect(screen.getByLabelText("Work mode")).toHaveValue("in_office");
  });
});

describe("a must-have added after the page went live (finding 89)", () => {
  const must = (...names: string[]) => names.map((name) => ({ name, importance: "must_have" }));
  const page = (requirements: { name: string; importance: string }[], text = "What we're looking for\n\n• Python in production", status = "published") =>
    ({ id: "g1", requirements, public_job: { ...goal.public_job!, status, public_description: text } }) as unknown as api.HiringGoalOut;

  it("is named when applicants can't read about it", () => {
    const before = page(must("Python"));
    expect(newOnlyInHere(before, page(must("Python", "Event streaming")))).toEqual(["Event streaming"]);
    expect(newOnlyInHere(before, page([...must("Python"), { name: "Kafka", importance: "nice_to_have" }]))).toEqual([]);
    expect(newOnlyInHere(before, page(must("Python", "event streaming"), "We use Event Streaming a lot."))).toEqual([]);
    expect(newOnlyInHere(before, page(must("Python", "Event streaming"), "x", "draft"))).toEqual([]);
  });

  it("is already written into the page, to read and save", async () => {
    const save = vi.spyOn(api, "editPublicJob").mockResolvedValue(goal);
    render(<JobPageEditor goal={page(must("Python"))} add={["Event streaming"]} onSaved={vi.fn()} onCancel={vi.fn()} />);
    expect(screen.getByLabelText("What we're looking for")).toHaveValue("• Python in production\n• Event streaming");
    expect(save).not.toHaveBeenCalled();
  });
});

describe("the reminder outlives leaving the page (recruiter run, finding 193)", () => {
  const goal = (names: string[], text = "We build things.") => ({
    id: "g9", requirements: names.map((name) => ({ name, importance: "must_have" })), public_job: { status: "published", public_description: text },
  }) as unknown as api.HiringGoalOut;
  beforeEach(() => window.localStorage.clear());

  it("comes back until it is dealt with", () => {
    keepGap("g9", ["Event streaming"]);
    expect(keptGap(goal(["Python", "Event streaming"]))).toEqual(["Event streaming"]);
    keepGap("g9", []);
    expect(keptGap(goal(["Python", "Event streaming"]))).toEqual([]);
  });

  it("says nothing once the page mentions it, or it is no longer asked for", () => {
    keepGap("g9", ["Event streaming"]);
    expect(keptGap(goal(["Event streaming"], "You know event  streaming well."))).toEqual([]);
    expect(keptGap(goal(["Python"]))).toEqual([]);
  });
});

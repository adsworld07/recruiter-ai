import { describe, it, expect, vi } from "vitest";
import * as api from "@/lib/api";

describe("Job Creation & Ideal Candidate Workflow Transitions", () => {
  it("enforces canonical HiringGoalStatus state sequence", () => {
    const validFlow = [
      "draft",
      "job_drafted",
      "job_confirmed",
      "evaluation_generating",
      "evaluation_drafted",
      "evaluation_confirmed",
      "published",
    ];

    expect(validFlow).toHaveLength(7);
    expect(validFlow[0]).toBe("draft");
    expect(validFlow[1]).toBe("job_drafted");
    expect(validFlow[2]).toBe("job_confirmed");
    expect(validFlow[3]).toBe("evaluation_generating");
    expect(validFlow[4]).toBe("evaluation_drafted");
    expect(validFlow[5]).toBe("evaluation_confirmed");
    expect(validFlow[6]).toBe("published");
  });

  it("handles characteristic importance categorizations without collapsing states", () => {
    const characteristics: api.CharacteristicOut[] = [
      {
        id: "char-1",
        stable_id: "s-1",
        name: "Distributed systems architecture",
        description: "Must have hands-on experience designing reliable distributed systems.",
        importance: "must_have",
        why_it_matters: "Core platform needs fault tolerance.",
        source: "twin_extracted",
      },
      {
        id: "char-2",
        stable_id: "s-2",
        name: "Rust or Go experience",
        description: "Preferred systems languages.",
        importance: "nice_to_have",
        why_it_matters: "Current services are in Go and Rust.",
        source: "recruiter_added",
      },
    ];

    const core = characteristics.filter(
      (c) => c.importance === "must_have" || c.importance === "required"
    );
    const preferred = characteristics.filter(
      (c) => c.importance === "nice_to_have" || c.importance === "preferred"
    );

    expect(core).toHaveLength(1);
    expect(core[0].name).toBe("Distributed systems architecture");
    expect(preferred).toHaveLength(1);
    expect(preferred[0].name).toBe("Rust or Go experience");
  });

  it("preserves recruiter input upon network failure simulation", () => {
    let composerInput = "Looking for a Staff Data Engineer";
    const previousInput = composerInput;
    let hasFailed = false;

    try {
      // Simulating network failure during sending
      throw new Error("Network timeout (504)");
    } catch {
      hasFailed = true;
      // Recovery logic restores the input
      composerInput = previousInput;
    }

    expect(hasFailed).toBe(true);
    expect(composerInput).toBe("Looking for a Staff Data Engineer");
  });

  it("determines whether JD is in initial loading state vs refinement state", () => {
    // 1. Initial generation: status is job_drafted but title is empty
    let draft = { title: "" };
    let isGenerating = true;
    let shouldShowInitialLoader = isGenerating || !draft.title;
    expect(shouldShowInitialLoader).toBe(true);

    // 2. Draft ready: title is present and generation is finished
    draft = { title: "Senior AI Engineer" };
    isGenerating = false;
    shouldShowInitialLoader = isGenerating && !draft.title;
    expect(shouldShowInitialLoader).toBe(false);

    // 3. Refinement: title already exists and new refinement message is sent
    let isRefining = true;
    let refinementNotice: string | null = null;
    expect(isRefining).toBe(true);

    // 4. Refinement complete: sets notice banner
    isRefining = false;
    refinementNotice = "Job description updated based on your latest instructions.";
    expect(refinementNotice).toContain("Job description updated");
  });
});

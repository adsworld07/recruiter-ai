import { describe, expect, it } from "vitest";
import type { PublicJobDraftResult } from "@/lib/api";
import { describeChanges, EMPTY_DRAFT, notCheckedNote, withAssistantText, type JobDraft } from "./job-draft";

/** Recruiter run 2, 4 and 12: what I told the assistant about place and pay reaches
 * the fields, never over something I typed there that I haven't mentioned since. */
const written = {
  title: "Account Executive", about_role: "", why_this_role: "", company_context: "", responsibilities: [], qualifications: [],
  skills: [], nice_to_have: [], changed_sections: [],
} as unknown as PublicJobDraftResult;
const filled: JobDraft = { ...EMPTY_DRAFT, title: "Account Executive", location: "London", workMode: "onsite", pay: "60-75k plus car" };
const said = { location: "London", workMode: "hybrid", employmentType: "", pay: "£60-75k" };

describe("withAssistantText", () => {
  it("what the newest message says replaces the field; the rest stands", () => {
    const after = withAssistantText(filled, said, written, ["work_mode"]);
    expect(after.workMode).toBe("hybrid");
    expect(after.pay).toBe("60-75k plus car");
    expect(withAssistantText(filled, said, written, ["pay"]).pay).toBe("£60-75k");
  });

  it("a fact that could not be read never empties a field", () => {
    expect(withAssistantText(filled, { ...said, pay: "" }, written, ["pay"]).pay).toBe("60-75k plus car");
  });

  it("the changes name the fields too", () => {
    const after = withAssistantText(filled, said, written, ["work_mode", "pay"]);
    expect(describeChanges(filled, after)).toEqual([
      { section: "workMode", label: "Work mode", detail: "Updated" },
      { section: "pay", label: "Pay", detail: 'Changed to "£60-75k"' },
    ]);
  });
});

describe("notCheckedNote", () => {
  const job = { location: "Bengaluru", work_mode: "hybrid", pay: "35-45 lakhs" };

  it("says that place, work mode and pay are not checked on a resume", () => {
    expect(notCheckedNote(job, ["Java", "Payments"])).toBe(
      "I don't check place, work mode or pay on a resume (here: Bengaluru, hybrid, 35-45 lakhs). If someone must be based there or come in, add it as a must-have.");
    expect(notCheckedNote({ location: "Pune", work_mode: null, pay: null }, [])).toContain("(here: Pune)");
  });

  it("is quiet once the place is a must-have, or when there is nothing to say", () => {
    expect(notCheckedNote(job, ["Based in Bengaluru"])).toBeNull();
    expect(notCheckedNote(job, ["In the office 3 days a week"])).toBeNull();
    expect(notCheckedNote({ location: null, work_mode: null, pay: null }, [])).toBeNull();
    expect(notCheckedNote(undefined, [])).toBeNull();
  });
});

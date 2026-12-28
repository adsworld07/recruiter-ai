import { describe, expect, it } from "vitest";
import { inPanelWords } from "./panel-words";

describe("the chat speaks the panel's words", () => {
  it("names requirement states as the candidate panel does", () => {
    expect(inPanelWords("Must-haves shown: SQL databases; not established: Java or Go; contradicted: 5+ years."))
      .toBe("Must-haves shown: SQL databases; not settled yet: Java or Go; not met: 5+ years.");
    expect(inPanelWords("Not established (the resume doesn't say): 7")).toBe("Not settled yet (the resume doesn't say): 7");
    expect(inPanelWords("judged absent")).toBe("not met");
    expect(inPanelWords("No reliable evidence found in the available resume.")).toBe("Nothing on the resume settles this.");
  });

  it("175: says \"not met\" once when both ways of not meeting it are named together", () => {
    expect(inPanelWords("- Judged absent or contradicted: 1: Callum")).toBe("- Not met: 1: Callum");
    expect(inPanelWords("2 of 9 were judged absent or contradicted on Python")).toBe("2 of 9 were not met on Python");
  });

  it("never changes a quote", () => {
    const quoted = 'Their note: "the claim was contradicted by the bank" and “not established yet” stay.';
    expect(inPanelWords(quoted)).toBe(quoted);
    expect(inPanelWords(null)).toBeNull();
  });
});

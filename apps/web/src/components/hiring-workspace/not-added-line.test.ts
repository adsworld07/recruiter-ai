import { describe, expect, it } from "vitest";
import { notAddedLine } from "./candidates-tab";

describe("notAddedLine", () => {
  it("names one file and why, in a sentence", () => {
    expect(notAddedLine(0, [{ filename: "fake.exe", message: "Only PDF and DOCX files are accepted." }]))
      .toBe("fake.exe wasn't added: Only PDF and DOCX files are accepted.");
  });
  it("says what was added before what wasn't, and never writes file(s)", () => {
    const line = notAddedLine(3, [
      { filename: "a.png", message: "Only PDF and DOCX files are accepted." },
      { filename: "b.pdf", message: "Resume must be 10 MB or smaller." },
    ]);
    expect(line).toBe("3 added; I'm reading them now. 2 files weren't added: a.png (Only PDF and DOCX files are accepted); b.pdf (Resume must be 10 MB or smaller).");
    expect(line).not.toMatch(/\(s\)/);
  });
});

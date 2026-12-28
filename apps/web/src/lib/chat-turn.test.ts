import { describe, expect, test } from "vitest";
import { parseUserTurn } from "./chat-turn";

describe("parseUserTurn", () => {
  test("plain text passes through", () => {
    expect(parseUserTurn("Hiring a designer")).toEqual({ text: "Hiring a designer", answers: [] });
  });

  test("structured answers become question/answer pairs, never raw markers", () => {
    const stored =
      "Also remote is fine\n\n\n[Structured Answers Provided]:\nDecision on 'Should Go or Java be strict?': Must have Go or Java experience";
    expect(parseUserTurn(stored)).toEqual({
      text: "Also remote is fine",
      answers: [{ question: "Should Go or Java be strict?", answer: "Must have Go or Java experience" }],
    });
  });
});

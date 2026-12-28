import { expect, it } from "vitest";
import { csvDate, toCsv } from "./csv";

it("opens in Excel with £ and accents intact", () => {
  expect(toCsv([["Name", "Pay"], ["Zoë \"Z\"", "£62,000"]])).toBe('\uFEFF"Name","Pay"\r\n"Zoë ""Z""","£62,000"');
});

it("a name a candidate typed never runs as a formula", () => {
  expect(toCsv([["=HYPERLINK(\"http://x\")", "@cmd", "-2+3", "+91 98765 43210", "-"]]))
    .toBe('\uFEFF"\'=HYPERLINK(""http://x"")","\'@cmd","\'-2+3","+91 98765 43210","-"');
});

it("a date says its year", () => {
  expect(csvDate("2026-12-23T15:12:00")).toBe("2026-12-23 15:12");
  expect(csvDate("nonsense")).toBe("");
});

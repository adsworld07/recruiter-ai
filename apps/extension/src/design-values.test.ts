/** The extension is part of the product, so its colours, corners and motion are the web app's (D87). */
import { readFileSync } from "fs";
import path from "path";
import { describe, expect, it } from "vitest";

const read = (p: string) => readFileSync(path.join(__dirname, p), "utf8");
const values = (css: string) =>
  Object.fromEntries([...css.replace(/\/\*[\s\S]*?\*\//g, "").matchAll(/^\s*--([\w-]+):\s*([^;]+);/gm)].map(([, name, value]) => [name, value.trim()]));

const SHARED = ["paper", "paper-2", "paper-3", "card", "ink", "ink-2", "ink-mid", "ink-3", "line", "line-strong", "line-field",
  "night", "on-night", "on-night-2", "on-night-line", "green", "amber", "amber-tint", "red", "red-tint", "r-1", "r-2", "ease-soft", "dur-1"];
const web = read("../../web/src/app/globals.css");
const app = values(web.slice(web.indexOf(":root")).split("\n}")[0]);

describe.each([
  ["the popup", values(read("popup.css"))],
])("%s", (_, own) => {
  it.each(SHARED)("--%s is the web app's", (name) => {
    expect(app[name]).toBeTruthy();
    expect(own[name]).toBe(app[name]);
  });
});

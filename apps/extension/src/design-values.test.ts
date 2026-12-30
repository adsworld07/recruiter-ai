/** The extension is part of the product, so its colours, corners and motion are the web app's. */
import { readFileSync } from "fs";
import path from "path";
import { describe, expect, it } from "vitest";

const read = (p: string) => readFileSync(path.join(__dirname, p), "utf8");
const values = (css: string) =>
  Object.fromEntries([...css.replace(/\/\*[\s\S]*?\*\//g, "").matchAll(/^\s*--([\w-]+):\s*([^;]+);/gm)].map(([, name, value]) => [name, value.trim()]));

const SHARED = ["ground", "panel", "panel-hover", "well", "text", "text-2", "text-3", "text-off", "rule", "rule-2", "rule-field",
  "action", "action-2", "action-wash", "action-edge", "on-action", "shown", "caution", "caution-wash", "danger", "danger-wash", "marker-line",
  "field-ring", "round-s", "round", "round-l", "quick", "ease"];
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

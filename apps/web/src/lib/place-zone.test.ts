import { describe, expect, it } from "vitest";
import { placeZone, zoneCity } from "./place-zone";

describe("the time zone of the place a role is in", () => {
  it.each([
    ["London", "Europe/London"],
    ["London, UK (hybrid, 3 days in the office)", "Europe/London"],
    ["Bengaluru", "Asia/Kolkata"],
    ["bangalore / remote", "Asia/Kolkata"],
    ["Bengaluru or Pune", "Asia/Kolkata"],
    ["New York City", "America/New_York"],
    ["São Paulo", "America/Sao_Paulo"],
    ["Remote, India", "Asia/Kolkata"],
  ])("%s", (place, zone) => expect(placeZone(place)).toBe(zone));

  it.each(["", null, undefined, "Remote", "London or New York", "United States", "Londonderry Street office"])(
    "doesn't guess for %s", (place) => expect(placeZone(place)).toBeNull());

  it("names a zone by its city", () => {
    expect(zoneCity("America/New_York")).toBe("New York");
    expect(zoneCity("Asia/Kolkata")).toBe("India");
  });
});

import { expect, it } from "vitest";
import { firstName } from "./first-name";

it.each([
  ["Asha Rao", "Asha"], ["S Balaji", "S Balaji"], ["K. Meena", "K. Meena"], ["A.P. Roy", "A.P. Roy"], ["AJ Kumar", "AJ"], ["S", "S"], ["  ", ""], [null, ""],
])("225: %s is called %s, never by an initial alone", (name, called) => expect(firstName(name)).toBe(called));

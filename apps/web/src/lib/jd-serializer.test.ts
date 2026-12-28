import { expect, test, describe } from 'vitest';
import { serializeJD, deserializeJD } from './jd-serializer';

describe('jd-serializer', () => {
  test('serializes empty structure correctly', () => {
    const data = {
      about: "",
      responsibilities: "",
      expectations: "",
      niceToHave: "",
      skills: ""
    };
    expect(serializeJD(data)).toBe("");
  });

  test('serializes populated structure correctly', () => {
    const data = {
      about: "We are a fintech.",
      responsibilities: "• Code\n• Test",
      expectations: "• 5 years",
      niceToHave: "• Startups",
      skills: "React\nNode"
    };
    
    const output = serializeJD(data);
    expect(output).toContain("About the role\n\nWe are a fintech.");
    expect(output).toContain("What you'll do\n\n• Code\n• Test");
    expect(output).toContain("What we're looking for\n\n• 5 years");
    expect(output).toContain("Nice-to-have\n\n• Startups");
    expect(output).toContain("Skills\n\nReact\nNode");
  });

  test('deserializes empty string correctly', () => {
    const data = deserializeJD("");
    expect(data.about).toBe("");
    expect(data.responsibilities).toBe("");
    expect(data.expectations).toBe("");
    expect(data.niceToHave).toBe("");
    expect(data.skills).toBe("");
  });

  test('roundtrips data successfully', () => {
    const original = {
      about: "We are a fintech company doing cool stuff.",
      responsibilities: "• Write backend systems\n• Scale AWS infrastructure",
      expectations: "• 5+ years Go/Python\n• DB expertise",
      niceToHave: "• Fintech experience",
      skills: "Go\nPython\nAWS"
    };

    const serialized = serializeJD(original);
    const deserialized = deserializeJD(serialized);

    expect(deserialized).toEqual(original);
  });

  test('roundtrips all sections including intro and About the Company', () => {
    const original = {
      intro: "Join us as a founding engineer and shape the future of payments.",
      companyContext: "We are an early-stage fintech backed by tier-1 VCs.",
      about: "We are looking for a Senior Backend Engineer to lead service architecture.",
      responsibilities: "• Build fault-tolerant payment APIs\n• Maintain 99.99% uptime",
      expectations: "• Strong Python and distributed systems knowledge",
      niceToHave: "• Previous fintech or PCI compliance experience",
      skills: "Python\nFastAPI\nPostgreSQL\nAWS"
    };

    const serialized = serializeJD(original);
    expect(serialized).toContain("Join us as a founding engineer");
    expect(serialized).toContain("About the Company\n\nWe are an early-stage fintech backed by tier-1 VCs.");
    expect(serialized).toContain("About the role\n\nWe are looking for a Senior Backend Engineer");

    const deserialized = deserializeJD(serialized);
    expect(deserialized).toEqual(original);
    expect(deserialized.companyContext).toBe(original.companyContext);
    expect(deserialized.intro).toBe(original.intro);
  });

  test('does not discard About the Company into unassigned or about buffer', () => {
    const markdown = [
      "Welcome hook paragraph.",
      "",
      "About the Company",
      "",
      "Fintech Corp is building payment rails.",
      "",
      "About the role",
      "",
      "Own backend services.",
      "",
      "What you'll do",
      "",
      "• Write clean code"
    ].join('\n');

    const result = deserializeJD(markdown);
    expect(result.intro).toBe("Welcome hook paragraph.");
    expect(result.companyContext).toBe("Fintech Corp is building payment rails.");
    expect(result.about).toBe("Own backend services.");
    expect(result.responsibilities).toBe("• Write clean code");
  });

  test('handles legacy descriptions without headers gracefully', () => {
    const markdown = "Just a plain old description block.";
    const data = deserializeJD(markdown);
    expect(data.about).toBe(markdown);
    expect(data.responsibilities).toBe("");
  });
  test('reads the nice-to-have section back, saved with or without the hyphen', () => {
    for (const heading of ["Nice-to-have", "Nice " + "to have"]) {
      const md = `About the role\n\nBuild payments.\n\n${heading}\n\n• Startups`;
      expect(deserializeJD(md).niceToHave).toBe("• Startups");
    }
  });
});

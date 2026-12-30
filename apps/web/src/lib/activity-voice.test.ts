import { describe, expect, it } from "vitest";
import { activityTitle, activityWhy } from "./activity-voice";

describe("Activity in the right voice", () => {
  it("says the assistant's stored titles in the first person, old rows included", () => {
    expect(activityTitle("Screening Question Prepared", "twin")).toBe("I drafted a screening question");
    expect(activityTitle("Investigation Started", "twin")).toBe("I started screening");
    expect(activityTitle("Role Fit Assessed", "twin")).toBe("I read them against your requirements");
    expect(activityTitle("Waiting for Recruiter Approval", "twin")).toBe("I'm waiting for your approval");
    expect(activityTitle("Read again after the interview", "twin")).toBe("I read them again after the interview");
    // An older row the record can't attribute, under a title only the assistant writes.
    expect(activityTitle("Profile Understood", null)).toBe("I read their background");
  });

  it("leaves other people's entries in their own words", () => {
    expect(activityTitle("Shortlisted", "recruiter")).toBe("Shortlisted");
    expect(activityTitle("Message Approved", "recruiter")).toBe("Message approved");
    expect(activityTitle("Hiring Manager Said Yes", "client")).toBe("Hiring manager said yes");
    expect(activityTitle("Interview Confirmed", "candidate")).toBe("Interview confirmed");
    // An assistant-shaped title someone else wrote is not put in the assistant's mouth.
    expect(activityTitle("Decision Updated", "recruiter")).toBe("Decision updated");
  });

  it("never voices a title as 'the assistant' and never says a description twice", () => {
    for (const t of ["Screening Question Prepared", "Profile Understood", "Evidence Updated", "Candidate Received", "Hidden Text Ignored"]) {
      expect(activityTitle(t, "twin")).toMatch(/^(I |I'm |Their )/);
    }
    expect(activityWhy("I read their background", "I read their background.")).toBeNull();
    expect(activityWhy("I started screening", "I started screening to settle what the resume leaves unclear.")).toBe(
      "To settle what the resume leaves unclear.");
    expect(activityWhy("I read them against your requirements", "I read them against the confirmed requirements.")).toBeNull();
    expect(activityWhy("I drafted a screening question", "I drafted one question to settle it. Nothing is sent until you approve it."))
      .toBe("I drafted one question to settle it. Nothing is sent until you approve it.");
    expect(activityWhy("Shortlisted", "Nisha Recruiter: Strong Python")).toBe("Nisha Recruiter: Strong Python");
  });
});

it("keeps the name of the person who was written to (finding 59)", () => {
  expect(activityTitle("Replied To Nandini Rao", "recruiter")).toBe("Replied to Nandini Rao");
  expect(activityTitle("Replied To Mina", "recruiter")).toBe("Replied to Mina");
});

/// <reference types="@testing-library/jest-dom" />
import { render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";
import { CandidatePrivacyNotice } from "@/components/candidate-privacy-notice";
import { PublicJobView } from "@/components/public-job-view";

describe("candidate privacy notice (G-15, DPDP)", () => {
  test("names the employer and the candidate's rights", () => {
    render(<CandidatePrivacyNotice employer="Northwind Payments" />);
    const text = screen.getByTestId("candidate-privacy-notice").textContent ?? "";
    expect(text).toContain("Northwind Payments");
    expect(text).toMatch(/a person on the hiring team makes every decision/);
    expect(text).toMatch(/copy of your data, to correct it, or to delete it/);
    expect(text).toMatch(/stored in India/);
    expect(text).toMatch(/If you agree to an interview being recorded, Recruiter AI may also read its transcript/); // D37
  });

  test("falls back to 'the employer' when the name is unknown", () => {
    render(<CandidatePrivacyNotice />);
    expect(screen.getByTestId("candidate-privacy-notice").textContent).toContain("the employer");
  });

  test("appears on the public application form, before submit", () => {
    render(
      <PublicJobView
        job={{ public_title: "Backend Engineer", public_description: "x", slug: "be", organization_name: "Northwind Payments" }}
      />,
    );
    expect(screen.getByTestId("candidate-privacy-notice").textContent).toContain("Northwind Payments");
  });
});

import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import { ComparePeople } from "./compare-people";
import { PayCell, PayLine } from "./pay-line";

afterEach(() => vi.restoreAllMocks());
const pay: api.Pay = {
  current_ctc: { text: "18 LPA", source: "resume", source_label: "From the resume", quote: "Current CTC: 18 LPA" },
  expected_ctc: null, notice_period: null,
};

it("shows what was stated with its quote, and says what was not", () => {
  render(<PayLine applicationId="a1" pay={pay} onSaved={vi.fn()} />);
  expect(screen.getByText("18 LPA").parentElement).toHaveAttribute("title", "From the resume: “Current CTC: 18 LPA”");
  expect(screen.getAllByText("not stated")).toHaveLength(2);
});

it("sends only what the recruiter changed", async () => {
  const set = vi.spyOn(api, "setPay").mockResolvedValue(pay);
  const saved = vi.fn();
  render(<PayLine applicationId="a1" pay={pay} onSaved={saved} />);
  fireEvent.click(screen.getByRole("button", { name: "Edit pay and notice period" }));
  fireEvent.change(screen.getByLabelText("Notice period"), { target: { value: "60 days" } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(set).toHaveBeenCalledWith("a1", { notice_period: "60 days" }));
  expect(saved).toHaveBeenCalled();
});

it("fits the list, and never leaves it blank", () => {
  const { rerender } = render(<PayCell pay={{ ...pay, expected_ctc: { ...pay.current_ctc!, text: "24 LPA" } }} />);
  expect(screen.getByText("Now 18 LPA · Wants 24 LPA")).toBeInTheDocument();
  rerender(<PayCell pay={null} />);
  expect(screen.getByText("Not stated")).toBeInTheDocument();
});

it("is in the side by side view", async () => {
  const person = { requirements: [{ requirement_id: "r1", name: "Python", importance: "must_have", verdict: "open", said: [], ratings: [], resume: [], answers: [] }], recommendations: [] };
  vi.spyOn(api, "comparePeople").mockResolvedValue({ people: [
    { ...person, application_id: "a1", name: "Asha", pay }, { ...person, application_id: "a2", name: "Bo", pay: { current_ctc: null, expected_ctc: null, notice_period: null } },
  ] } as unknown as Awaited<ReturnType<typeof api.comparePeople>>);
  render(<ComparePeople hiringGoalId="g1" ids={["a1", "a2"]} onClose={vi.fn()} onOpen={vi.fn()} />);
  const row = (await screen.findByRole("rowheader", { name: "Current pay" })).closest("tr")!;
  expect(row).toHaveTextContent("18 LPA");
  expect(row).toHaveTextContent("Not stated");
});

it("on a phone card, says the same things on one line", () => {
  const full = { ...pay, expected_ctc: { ...pay.current_ctc!, text: "24 LPA" }, notice_period: { ...pay.current_ctc!, text: "60 days" } };
  const { rerender } = render(<PayCell pay={full} inline />);
  expect(screen.getByText("Now 18 LPA · Wants 24 LPA · Notice: 60 days")).toBeInTheDocument();
  rerender(<PayCell pay={null} inline />);
  expect(screen.getByText("Not stated")).toBeInTheDocument();
});

it("shows pay in any currency, in the words used (D88)", () => {
  const abroad = { ...pay, current_ctc: { ...pay.current_ctc!, text: "£85,000" }, expected_ctc: { ...pay.current_ctc!, text: "€95,000 a year" }, notice_period: null };
  const { container } = render(<><PayLine applicationId="a1" pay={abroad} onSaved={vi.fn()} /><PayCell pay={abroad} /></>);
  expect(screen.getByText("£85,000")).toBeInTheDocument();
  expect(screen.getByText("Now £85,000 · Wants €95,000 a year")).toBeInTheDocument();
  expect(container.textContent).not.toMatch(/CTC/);
});

const loose: api.Pay = { current_ctc: null, expected_ctc: null, notice_period: null,
  mentioned: { text: "Base £52k, OTE £104k", source: "resume", source_label: "From the resume", quote: "Base £52k, OTE £104k" } };

it("pay that doesn't say current or expected is shown, not called missing", () => {
  render(<><PayLine applicationId="a1" pay={loose} onSaved={vi.fn()} /><PayCell pay={loose} /><PayCell pay={loose} inline /></>);
  expect(screen.getByTestId("pay-line")).toHaveTextContent("Pay: Base £52k, OTE £104k (the resume doesn't say if this is current or expected)");
  expect(screen.getByTestId("pay-line")).not.toHaveTextContent("Current pay");
  expect(screen.getAllByText("Says Base £52k, OTE £104k")).toHaveLength(2);
});

it("the examples suit a role paid in lakhs as well as one in pounds", () => {
  render(<PayLine applicationId="a1" pay={null} onSaved={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: "Edit pay and notice period" }));
  expect(screen.getByLabelText("Current pay")).toHaveAttribute("placeholder", "e.g. 26 LPA or £62,000");
});

it("says nothing about pay before the resume is read (finding 20)", () => {
  const { container, rerender } = render(<PayCell pay={null} unread />);
  expect(container).toBeEmptyDOMElement();
  rerender(<PayCell pay={null} />);
  expect(screen.getByText("Not stated")).toBeInTheDocument();
});

import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import PeoplePage from "./candidates/page";

vi.mock("@/components/app-shell", () => ({ default: ({ children }: { children: React.ReactNode }) => <>{children}</> }));
vi.mock("next/link", () => ({ default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => <a href={href} {...rest}>{children}</a> }));

const person = (i: number, over: Partial<api.Person> = {}): api.Person => ({
  candidate_id: `c${i}`, name: `Person ${i}`, email: null, resume_filename: null, quote: null,
  roles: [{ application_id: `a${i}`, hiring_goal_id: "g1", title: "Backend", role_status: "published", phase: "Shortlisted", at: null }], ...over });

describe("People (B-12)", () => {
  beforeEach(() => vi.restoreAllMocks());

  it("one row per person, with every role they are in", async () => {
    vi.spyOn(api, "searchPeople").mockResolvedValue({ total: 1, people: [person(1, { roles: [
      { application_id: "a1", hiring_goal_id: "g1", title: "Backend", role_status: "published", phase: "Shortlisted", at: null },
      { application_id: "a9", hiring_goal_id: "g2", title: "Platform", role_status: "closed", phase: "Not progressing", at: null }] })] });
    render(<PeoplePage />);
    expect(await screen.findByText("Person 1")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Backend.*Shortlisted/ })).toHaveAttribute("href", "/goals/g1?tab=candidates&candidate=a1");
    expect(screen.getByRole("link", { name: /Platform.*Not progressing/ })).toHaveAttribute("href", "/goals/g2?tab=candidates&candidate=a9");
    expect(screen.getByText("1 person")).toBeInTheDocument();
  });

  it("searches resumes and shows the line that matched", async () => {
    const search = vi.spyOn(api, "searchPeople").mockResolvedValueOnce({ total: 2, people: [person(1), person(2)] })
      .mockResolvedValue({ total: 1, people: [person(2, { quote: "Ran Kafka in production" })] });
    render(<PeoplePage />);
    await screen.findByText("Person 1");
    fireEvent.change(screen.getByLabelText("Search people"), { target: { value: "kafka" } });
    expect(await screen.findByText(/Ran Kafka in production/)).toBeInTheDocument();
    expect(search).toHaveBeenLastCalledWith("kafka", 0);
    expect(screen.queryByText("Person 1")).toBeNull();
  });

  it("227: whoever lacks one of the words comes after the exact ones, and it says so", async () => {
    vi.spyOn(api, "searchPeople").mockResolvedValue({ total: 3, people: [person(1), person(2, { near: true }), person(3, { near: true })] });
    render(<PeoplePage />);
    const line = await screen.findByText("All but one of those words:");
    expect(screen.getByText("Person 1").compareDocumentPosition(line)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    expect(line.compareDocumentPosition(screen.getByText("Person 2"))).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
  });

  it("loads more without losing the first page", async () => {
    const search = vi.spyOn(api, "searchPeople").mockResolvedValueOnce({ total: 2, people: [person(1)] }).mockResolvedValue({ total: 2, people: [person(2)] });
    render(<PeoplePage />);
    fireEvent.click(await screen.findByRole("button", { name: "Show more" }));
    expect(await screen.findByText("Person 2")).toBeInTheDocument();
    expect(screen.getByText("Person 1")).toBeInTheDocument();
    expect(search).toHaveBeenLastCalledWith("", 1);
    expect(screen.queryByRole("button", { name: "Show more" })).toBeNull();
  });

  it("an empty workspace says how people get here", async () => {
    vi.spyOn(api, "searchPeople").mockResolvedValue({ total: 0, people: [] });
    vi.spyOn(api, "listHiringGoals").mockResolvedValue([{ id: "g1" }] as never);
    render(<PeoplePage />);
    expect(await screen.findByText("No people yet")).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: "Go to roles" })).toHaveAttribute("href", "/hiring");
  });

  it("with no role yet, the one next step is creating one", async () => {
    vi.spyOn(api, "searchPeople").mockResolvedValue({ total: 0, people: [] });
    vi.spyOn(api, "listHiringGoals").mockResolvedValue([]);
    render(<PeoplePage />);
    expect(await screen.findByRole("link", { name: "Create your first role" })).toHaveAttribute("href", "/goals/new");
    expect(screen.queryByRole("link", { name: "Go to roles" })).toBeNull();
  });

  it("says when nobody has every word and these are the closest", async () => {
    vi.spyOn(api, "searchPeople").mockResolvedValueOnce({ total: 1, people: [person(1)] }).mockResolvedValue({ total: 1, partial: true, people: [person(1)] });
    render(<PeoplePage />);
    await screen.findByText("Person 1");
    fireEvent.change(screen.getByLabelText("Search people"), { target: { value: "payment systems" } });
    expect(await screen.findByText(/Nobody matches all of that/)).toBeInTheDocument();
    expect(screen.getByText("Person 1")).toBeInTheDocument();
  });

  it("says when a name is close to what was typed, not the same (recruiter run, finding 205)", async () => {
    vi.spyOn(api, "searchPeople").mockResolvedValueOnce({ total: 1, people: [person(1)] }).mockResolvedValue({ total: 1, similar: true, people: [person(1)] });
    render(<PeoplePage />);
    await screen.findByText("Person 1");
    fireEvent.change(screen.getByLabelText("Search people"), { target: { value: "Persn" } });
    expect(await screen.findByText("Nobody matches “Persn”. Did you mean:")).toBeInTheDocument();
  });

  it("no match and a failure are different things", async () => {
    vi.spyOn(api, "searchPeople").mockResolvedValueOnce({ total: 1, people: [person(1)] }).mockResolvedValueOnce({ total: 0, people: [] }).mockRejectedValue(new Error("Down"));
    render(<PeoplePage />);
    await screen.findByText("Person 1");
    fireEvent.change(screen.getByLabelText("Search people"), { target: { value: "zzz" } });
    expect(await screen.findByText(/Nobody matches/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Search people"), { target: { value: "zzzz" } });
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("Down"));
  });
});

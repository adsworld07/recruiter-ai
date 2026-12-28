/// <reference types="@testing-library/jest-dom" />
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";
import * as api from "@/lib/api";
import { DataRightsPanel } from "@/components/data-rights-panel";

afterEach(() => vi.restoreAllMocks());

const me = (role: string) =>
  vi.spyOn(api, "me").mockResolvedValue({ user_id: "u", organization_id: "o", email: "a@x.example", name: "A", role });

describe("DataRightsPanel (G-15)", () => {
  test("is hidden from recruiters", async () => {
    me("recruiter");
    const { container } = render(<DataRightsPanel candidateId="c1" personLabel="Maya" />);
    await waitFor(() => expect(api.me).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });

  test("erasure needs ERASE typed, then posts confirm:true", async () => {
    me("admin");
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ emails_stopped: 1 }), { status: 200 }),
    );
    const onErased = vi.fn();
    render(<DataRightsPanel candidateId="c1" personLabel="Maya" onErased={onErased} />);
    fireEvent.click(await screen.findByRole("button", { name: "Data requests" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Erase their data" }));
    const go = screen.getByRole("button", { name: "Erase permanently" });
    expect(go).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Type ERASE to confirm"), { target: { value: "erase" } });
    expect(go).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Type ERASE to confirm"), { target: { value: "ERASE" } });
    fireEvent.click(go);
    await waitFor(() => expect(onErased).toHaveBeenCalled());
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/v1/candidates/c1/erase");
    expect(JSON.parse(String((init as RequestInit).body)).confirm).toBe(true);
    expect(screen.getByRole("status").textContent).toMatch(/1 unsent email\(s\) stopped/);
  });

  test("both actions wait behind one menu, Erase set apart below a divider", async () => {
    me("admin");
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("{}", { status: 200 }));
    window.URL.createObjectURL = vi.fn(() => "blob:x");
    window.URL.revokeObjectURL = vi.fn();
    render(<DataRightsPanel candidateId="c1" personLabel="Maya" />);
    const menu = await screen.findByRole("button", { name: "Data requests" });
    expect(screen.queryByRole("button", { name: /their data/ })).toBeNull();
    fireEvent.click(menu);
    const items = screen.getAllByRole("menuitem").map((i) => i.textContent);
    expect(items).toEqual(["Download their data", "Erase their data"]);
    expect(screen.getByRole("separator")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("menuitem", { name: "Download their data" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith("/api/v1/candidates/c1/export", expect.anything()));
    expect(await screen.findByRole("status")).toHaveTextContent(/Downloaded/);
  });

  test("the whole confirmation is brought into view when it opens", async () => {
    me("admin");
    const seen: string[] = [];
    const before = Element.prototype.scrollIntoView;
    Element.prototype.scrollIntoView = function (this: Element) { seen.push(this.getAttribute("role") ?? ""); };
    try {
      render(<DataRightsPanel candidateId="c1" personLabel="Maya" />);
      fireEvent.click(await screen.findByRole("button", { name: "Data requests" }));
      expect(seen).not.toContain("alertdialog");
      fireEvent.click(screen.getByRole("menuitem", { name: "Erase their data" }));
      await waitFor(() => expect(seen).toContain("alertdialog"));
    } finally {
      Element.prototype.scrollIntoView = before;
    }
  });

  test("cancel closes the confirmation without calling the server", async () => {
    me("admin");
    const fetchMock = vi.spyOn(globalThis, "fetch");
    render(<DataRightsPanel candidateId="c1" personLabel="Maya" />);
    fireEvent.click(await screen.findByRole("button", { name: "Data requests" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Erase their data" }));
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

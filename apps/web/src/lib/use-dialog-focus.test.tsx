import { render, screen, fireEvent } from "@testing-library/react";
import { useRef, useState } from "react";
import { describe, expect, test } from "vitest";
import { useDialogFocus } from "./use-dialog-focus";

function Harness() {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useDialogFocus(ref, open);
  return (
    <div>
      <button onClick={() => setOpen(true)}>Open details</button>
      <button>Behind the dialog</button>
      {open && (
        <div ref={ref} role="dialog" aria-modal="true" aria-label="Details">
          <button>First</button>
          <button onClick={() => setOpen(false)}>Close</button>
        </div>
      )}
    </div>
  );
}

describe("useDialogFocus", () => {
  test("moves focus in, keeps Tab inside, and returns focus on close", () => {
    render(<Harness />);
    const opener = screen.getByRole("button", { name: "Open details" });
    opener.focus();
    fireEvent.click(opener);

    expect(screen.getByRole("button", { name: "First" })).toHaveFocus();

    // Tab from the last control wraps to the first, never to the page behind.
    screen.getByRole("button", { name: "Close" }).focus();
    fireEvent.keyDown(document, { key: "Tab" });
    expect(screen.getByRole("button", { name: "First" })).toHaveFocus();

    // Shift+Tab from the first wraps to the last.
    fireEvent.keyDown(document, { key: "Tab", shiftKey: true });
    expect(screen.getByRole("button", { name: "Close" })).toHaveFocus();

    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(opener).toHaveFocus();
  });
});

function EscHarness() {
  const [open, setOpen] = useState(true);
  const ref = useRef<HTMLDivElement>(null);
  useDialogFocus(ref, open, () => setOpen(false));
  return open ? <div ref={ref} role="dialog" aria-label="Upload"><button>Upload</button></div> : <p>closed</p>;
}

test("closes on Escape when the dialog asks for it", () => {
  render(<EscHarness />);
  fireEvent.keyDown(document, { key: "Escape" });
  expect(screen.getByText("closed")).toBeInTheDocument();
});

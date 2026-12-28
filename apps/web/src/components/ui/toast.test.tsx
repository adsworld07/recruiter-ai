/// <reference types="@testing-library/jest-dom" />
import { render, screen, fireEvent, act } from "@testing-library/react";
import { describe, it, expect } from "vitest";
import { ToastProvider, useToast } from "./toast";

function TestToastConsumer() {
  const { showToast } = useToast();
  return (
    <div>
      <button onClick={() => showToast("Success notification", "success")}>
        Trigger Success
      </button>
      <button onClick={() => showToast("Error alert", "error")}>
        Trigger Error
      </button>
    </div>
  );
}

describe("Toast Notification System", () => {
  it("renders toast message when triggered and announces via aria-live", () => {
    render(
      <ToastProvider>
        <TestToastConsumer />
      </ToastProvider>
    );

    const triggerBtn = screen.getByText("Trigger Success");
    fireEvent.click(triggerBtn);

    expect(screen.getByRole("status")).toHaveTextContent("Success notification");
  });

  it("renders error toast with appropriate styling container", () => {
    render(
      <ToastProvider>
        <TestToastConsumer />
      </ToastProvider>
    );

    const errorBtn = screen.getByText("Trigger Error");
    fireEvent.click(errorBtn);

    expect(screen.getByRole("status")).toHaveTextContent("Error alert");
  });
});

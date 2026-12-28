import { RefObject, useEffect, useRef } from "react";

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/**
 * Modal dialog focus, per the WAI-ARIA dialog pattern: while `active`, focus
 * moves into the dialog, Tab and Shift+Tab stay inside it, and on close focus
 * returns to whatever opened it. Pass `onEscape` to close on Escape (dialogs
 * that already handle Escape themselves leave it out).
 */
export function useDialogFocus(
  ref: RefObject<HTMLElement | null>,
  active: boolean,
  onEscape?: () => void,
) {
  const escapeRef = useRef(onEscape);
  escapeRef.current = onEscape;
  useEffect(() => {
    if (!active) return;
    const opener = document.activeElement as HTMLElement | null;
    const root = ref.current;
    if (!root) return;

    const focusables = () =>
      Array.from(root.querySelectorAll<HTMLElement>(FOCUSABLE)).filter(
        (el) => !el.closest("[hidden], [inert], [aria-hidden='true']"),
      );

    // Prefer an element marked data-autofocus. Content may render a moment
    // later (data loads), so retry until it appears, unless the user has
    // already moved focus themselves.
    let placed: HTMLElement | null = null;
    const first = () => {
      const preferred = root.querySelector<HTMLElement>("[data-autofocus]");
      const userMoved = placed && document.activeElement !== placed && root.contains(document.activeElement);
      if (userMoved) return;
      if (preferred) {
        if (document.activeElement !== preferred) preferred.focus({ preventScroll: true });
        placed = preferred;
        return;
      }
      if (root.contains(document.activeElement)) return;
      placed = focusables()[0] ?? root;
      placed.focus({ preventScroll: true });
    };
    if (!root.hasAttribute("tabindex")) root.setAttribute("tabindex", "-1");
    first();
    const timers = [150, 400, 900, 1600].map((ms) => window.setTimeout(first, ms));

    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && escapeRef.current) {
        e.preventDefault();
        escapeRef.current();
        return;
      }
      if (e.key !== "Tab") return;
      const list = focusables();
      if (list.length === 0) {
        e.preventDefault();
        root.focus();
        return;
      }
      const firstEl = list[0];
      const lastEl = list[list.length - 1];
      if (e.shiftKey && (document.activeElement === firstEl || !root.contains(document.activeElement))) {
        e.preventDefault();
        lastEl.focus();
      } else if (!e.shiftKey && (document.activeElement === lastEl || !root.contains(document.activeElement))) {
        e.preventDefault();
        firstEl.focus();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      timers.forEach((t) => window.clearTimeout(t));
      document.removeEventListener("keydown", onKey);
      if (opener && document.contains(opener)) opener.focus({ preventScroll: true });
    };
  }, [ref, active]);
}

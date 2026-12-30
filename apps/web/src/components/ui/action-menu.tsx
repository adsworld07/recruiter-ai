"use client";

/**
 * Actions that are one press away instead of always on screen. A dropdown on a
 * desktop, a sheet from the bottom on a phone (the same items, the same order).
 *
 * Keyboard: the trigger opens it and focus moves to the first item; arrow keys,
 * Home and End move; Escape or Tab closes it and focus goes back to the trigger.
 * An item with `danger` is set apart below a divider, never beside everyday ones.
 *
 * On a phone the sheet is rendered at the top of its dialog (or the page), so
 * no header's stacking context can put it under the tab bar or Ask the assistant.
 */

import { useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { PHONE_QUERY, useMediaQuery } from "@/hooks/use-media-query";
import styles from "./action-menu.module.css";

/** The items a recruiter can see at this width (phone-only ones are hidden on a desktop). */
const shown = (root: HTMLElement | null) =>
  [...(root?.querySelectorAll<HTMLElement>("[role=menuitem]") ?? [])].filter((el) => getComputedStyle(el).display !== "none");

/** The part of the screen the menu can be seen in: its scrolling pane, or the window. */
function visibleArea(from: HTMLElement): { top: number; bottom: number } {
  for (let el = from.parentElement; el && el !== document.body; el = el.parentElement) {
    if (/auto|scroll|hidden/.test(getComputedStyle(el).overflowY)) {
      const r = el.getBoundingClientRect();
      return { top: Math.max(0, r.top), bottom: Math.min(window.innerHeight, r.bottom) };
    }
  }
  return { top: 0, bottom: window.innerHeight };
}

export interface ActionItem {
  label: string;
  onSelect: () => void;
  /** Destructive or final (Close role, Erase their data): last, below a divider. */
  danger?: boolean;
  /** Shown only on a phone, where the header has no room for it as a button. */
  phoneOnly?: boolean;
}

export function ActionMenu({
  label,
  title,
  items,
  triggerClassName,
  triggerContent,
}: {
  /** The trigger's accessible name, e.g. "More". */
  label: string;
  /** Heading of the sheet on a phone, and the menu's accessible name. */
  title: string;
  items: ActionItem[];
  triggerClassName?: string;
  triggerContent?: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const phone = useMediaQuery(PHONE_QUERY);
  const trigger = useRef<HTMLButtonElement>(null);
  const menuId = useId();
  const [above, setAbove] = useState(false);
  const everyday = items.filter((i) => !i.danger);
  const final = items.filter((i) => i.danger);

  const shut = (refocus: boolean) => {
    setOpen(false);
    if (refocus) trigger.current?.focus();
  };

  // Near the foot of its pane it opens upwards: below, the bar there would cover
  // it and take the click ("Erase their data" pressed "Not progressing").
  useLayoutEffect(() => {
    if (!open || phone || !trigger.current || !menu.current) return;
    const at = trigger.current.getBoundingClientRect();
    const height = menu.current.getBoundingClientRect().height + 6;
    const area = visibleArea(trigger.current);
    setAbove(at.bottom + height > area.bottom && at.top - height >= area.top);
  }, [open, phone]);

  useEffect(() => {
    if (!open) return;
    shown(menu.current)[0]?.focus();
    const outside = (e: MouseEvent) => {
      const t = e.target as Node;
      if (!box.current?.contains(t) && !menu.current?.contains(t)) setOpen(false);
    };
    document.addEventListener("mousedown", outside);
    return () => document.removeEventListener("mousedown", outside);
  }, [open]);

  if (items.length === 0) return null;

  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); shut(true); return; }
    if (e.key === "Tab") { setOpen(false); return; }
    const list = shown(menu.current);
    const at = list.indexOf(document.activeElement as HTMLElement);
    const to = e.key === "ArrowDown" ? (at + 1) % list.length
      : e.key === "ArrowUp" ? (at - 1 + list.length) % list.length
      : e.key === "Home" ? 0 : e.key === "End" ? list.length - 1 : null;
    if (to === null || list.length === 0) return;
    e.preventDefault();
    list[to].focus();
  };

  const item = (i: ActionItem) => (
    <button
      key={i.label}
      type="button"
      role="menuitem"
      tabIndex={-1}
      className={`${styles.item} ${i.danger ? styles.danger : ""} ${i.phoneOnly ? styles.phoneOnly : ""}`}
      onClick={() => { shut(false); i.onSelect(); }}
    >
      {i.label}
    </button>
  );

  return (
    <div ref={box} className={styles.wrap} onKeyDown={open ? onKey : undefined}>
      <button
        ref={trigger}
        type="button"
        className={triggerClassName}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        aria-label={triggerContent ? label : undefined}
        onClick={() => setOpen((v) => !v)}
      >
        {triggerContent ?? label}
      </button>
      {open && (() => {
        const sheet = (
          <>
            <div className={styles.backdrop} aria-hidden="true" onClick={() => setOpen(false)} />
            <div ref={menu} id={menuId} role="menu" aria-label={title} data-side={above ? "above" : "below"} className={styles.menu}>
              <div className={styles.sheetTitle} aria-hidden="true">{title}</div>
              {everyday.map(item)}
              {final.length > 0 && everyday.length > 0 && <div role="separator" className={styles.divider} />}
              {final.map(item)}
            </div>
          </>
        );
        // React events still bubble to the wrapper through the portal, so the
        // keyboard handling above keeps working.
        const host = phone ? (box.current?.closest<HTMLElement>("[role=dialog]") ?? document.body) : null;
        return host ? createPortal(sheet, host) : sheet;
      })()}
    </div>
  );
}

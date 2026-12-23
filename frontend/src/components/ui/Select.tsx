/**
 * @file frontend/src/components/ui/Select.tsx
 * @description A drop-down menu in the app's own style. It is a real
 * <select> (same props, same `onChange`, same role and label), but its list
 * is drawn by the app instead of the system's grey box of WebView2 or
 * WebKitGTK. A click or Space, Enter, Alt+Down, F4 or an arrow opens it; the
 * arrows, Home, End, Page Up/Down and the first letters move in it; Enter,
 * Space or a click choose; Esc, Tab or a click outside close it, and Esc
 * never closes the dialog around it. The list opens below the field, or
 * above it when there is more room there, and never leaves the window. It
 * opens in the top layer (Popover API) where there is one, so no card,
 * dialog or scrolling box cuts it; it follows its field when the page
 * scrolls, and closes once the field is out of sight.
 */
"use client";

import React, { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from "react";

import { cx } from "./cx";
import {
    hasPopover,
    listName,
    nextChoice,
    placeList,
    readEntries,
    type Entry,
    type Place,
} from "./selectList";
import styles from "./select.module.css";

type SelectProps = React.SelectHTMLAttributes<HTMLSelectElement> & {
    ref?: React.Ref<HTMLSelectElement>;
};

const OPEN_KEYS = new Set(["ArrowDown", "ArrowUp", "Enter", " ", "F4"]);

export default function Select({
    ref,
    className,
    disabled,
    onKeyDown,
    onMouseDown,
    onPointerDown,
    onBlur,
    ...rest
}: SelectProps) {
    const field = useRef<HTMLSelectElement | null>(null);
    const list = useRef<HTMLSpanElement>(null);
    const touched = useRef(false);
    const typed = useRef({ text: "", at: 0 });
    const [entries, setEntries] = useState<Entry[] | null>(null);
    const [active, setActive] = useState(-1);
    const [place, setPlace] = useState<Place | null>(null);
    const [name, setName] = useState<string | undefined>(undefined);
    const listId = useId();
    const [chosen, setChosen] = useState("");
    // A field disabled while its list is open closes the list.
    if (disabled && entries !== null) {
        setEntries(null);
        setPlace(null);
    }
    const open = entries !== null;

    const setRef = useCallback(
        (node: HTMLSelectElement | null) => {
            field.current = node;
            if (typeof ref === "function") ref(node);
            else if (ref) (ref as React.RefObject<HTMLSelectElement | null>).current = node;
        },
        [ref]
    );

    const close = useCallback(() => {
        setEntries(null);
        setPlace(null);
        setActive(-1);
    }, []);

    const show = useCallback(() => {
        const select = field.current;
        if (!select || select.disabled) return;
        const found = readEntries(select);
        const current = found.findIndex((entry) => !entry.group && entry.value === select.value);
        setEntries(found);
        setName(listName(select));
        setChosen(select.value);
        setActive(current >= 0 && !found[current].disabled ? current : nextChoice(found, -1, 1));
        setPlace(
            placeList(select.getBoundingClientRect(), found.length, {
                width: window.innerWidth,
                height: window.innerHeight,
            })
        );
    }, []);

    const choose = useCallback(
        (index: number) => {
            const select = field.current;
            const entry = entries?.[index];
            close();
            if (!select || !entry || entry.group || entry.disabled) return;
            if (select.value !== entry.value) {
                select.value = entry.value;
                // React hears the same events as a choice in the system list.
                select.dispatchEvent(new Event("input", { bubbles: true }));
                select.dispatchEvent(new Event("change", { bubbles: true }));
            }
        },
        [entries, close]
    );

    // Into the top layer, so a card, a dialog or a scrolling box cannot cut it.
    useLayoutEffect(() => {
        const node = list.current;
        if (open && node && hasPopover() && !node.matches(":popover-open")) node.showPopover();
    }, [open]);

    useEffect(() => {
        if (!open || active < 0) return;
        const option = list.current?.querySelector<HTMLElement>(`[data-index="${active}"]`);
        option?.scrollIntoView?.({ block: "nearest" });
    }, [open, active]);

    // A click outside closes it. When the page scrolls or the window changes
    // size the list follows its field, and closes once the field is out of sight.
    const rows = entries?.length ?? 0;
    useEffect(() => {
        if (!open) return;
        const outside = (event: Event) => {
            const target = event.target;
            if (
                target instanceof Node &&
                (field.current?.contains(target) || list.current?.contains(target))
            )
                return;
            close();
        };
        const follow = (event: Event) => {
            const target = event.target;
            if (target instanceof Node && list.current?.contains(target)) return;
            const select = field.current;
            if (!select) return;
            const rect = select.getBoundingClientRect();
            const view = { width: window.innerWidth, height: window.innerHeight };
            if (
                rect.bottom < 0 ||
                rect.top > view.height ||
                rect.right < 0 ||
                rect.left > view.width
            )
                close();
            else setPlace(placeList(rect, rows, view));
        };
        document.addEventListener("pointerdown", outside, true);
        window.addEventListener("scroll", follow, true);
        window.addEventListener("resize", follow);
        return () => {
            document.removeEventListener("pointerdown", outside, true);
            window.removeEventListener("scroll", follow, true);
            window.removeEventListener("resize", follow);
        };
    }, [open, rows, close]);

    const toggle = () => {
        field.current?.focus();
        if (open) close();
        else show();
    };

    const typeAhead = (key: string) => {
        if (!entries) return;
        const now = Date.now();
        const text = (now - typed.current.at < 700 ? typed.current.text : "") + key.toLowerCase();
        typed.current = { text, at: now };
        const usable = (entry: Entry) => !entry.group && !entry.disabled;
        const starts = (entry: Entry, prefix: string) =>
            usable(entry) && entry.label.toLowerCase().startsWith(prefix);
        // The same letter again goes round the entries that start with it.
        const repeated = text.length > 1 && [...text].every((letter) => letter === text[0]);
        const prefix = repeated ? text[0] : text;
        const from = repeated || text.length === 1 ? active + 1 : active;
        const order = [...entries.keys()].map((offset) => (from + offset) % entries.length);
        const found = order.find((index) => starts(entries[index], prefix));
        if (found !== undefined) setActive(found);
    };

    const keys = (event: React.KeyboardEvent<HTMLSelectElement>) => {
        onKeyDown?.(event);
        if (event.defaultPrevented || disabled) return;
        const key = event.key;
        if (!open) {
            if (OPEN_KEYS.has(key) || (event.altKey && key === "ArrowDown")) {
                event.preventDefault();
                show();
            }
            return;
        }
        const last = entries.length;
        const moves: Record<string, () => number> = {
            ArrowDown: () => nextChoice(entries, active, 1),
            ArrowUp: () => nextChoice(entries, active, -1),
            PageDown: () => nextChoice(entries, active, 10),
            PageUp: () => nextChoice(entries, active, -10),
            Home: () => nextChoice(entries, -1, 1),
            End: () => nextChoice(entries, last, -1),
        };
        if (event.altKey && key === "ArrowUp") {
            event.preventDefault();
            choose(active);
        } else if (moves[key]) {
            event.preventDefault();
            setActive(moves[key]());
        } else if (key === "Enter" || key === " " || key === "F4") {
            event.preventDefault();
            choose(active);
        } else if (key === "Escape") {
            // The list closes; the dialog around it stays open.
            event.preventDefault();
            event.stopPropagation();
            close();
        } else if (key === "Tab") {
            close();
        } else if (key.length === 1 && !event.ctrlKey && !event.metaKey && !event.altKey) {
            event.preventDefault();
            typeAhead(key);
        }
    };

    const mouseDown = (event: React.MouseEvent<HTMLSelectElement>) => {
        onMouseDown?.(event);
        if (event.defaultPrevented || disabled || event.button !== 0) return;
        // The system list never opens: the app's own opens instead.
        event.preventDefault();
        if (touched.current) {
            touched.current = false;
            return;
        }
        toggle();
    };

    const pointerDown = (event: React.PointerEvent<HTMLSelectElement>) => {
        onPointerDown?.(event);
        if (event.defaultPrevented || disabled || event.pointerType === "mouse") return;
        // A finger or a pen: the phone's own picker never opens either.
        event.preventDefault();
        touched.current = true;
        toggle();
    };

    const blur = (event: React.FocusEvent<HTMLSelectElement>) => {
        onBlur?.(event);
        if (open && !list.current?.contains(event.relatedTarget as Node | null)) close();
    };

    const activeId = open && active >= 0 ? `${listId}-${active}` : undefined;

    return (
        <>
            <select
                ref={setRef}
                className={cx(styles.select, className)}
                disabled={disabled}
                aria-expanded={open}
                aria-controls={open ? listId : undefined}
                aria-activedescendant={activeId}
                data-open={open || undefined}
                onKeyDown={keys}
                onMouseDown={mouseDown}
                onPointerDown={pointerDown}
                onBlur={blur}
                {...rest}
            />
            {open && place && (
                <span
                    ref={list}
                    id={listId}
                    role="listbox"
                    popover={hasPopover() ? "manual" : undefined}
                    aria-label={name}
                    className={styles.list}
                    data-up={place.up || undefined}
                    style={{
                        left: place.left,
                        width: place.width,
                        top: place.top ?? "auto",
                        bottom: place.bottom ?? "auto",
                        maxHeight: place.maxHeight,
                    }}
                    // Focus stays on the field, so the keyboard keeps working.
                    onMouseDown={(event) => event.preventDefault()}
                >
                    {entries.map((entry, index) =>
                        entry.group ? (
                            <span key={`g${index}`} role="presentation" className={styles.group}>
                                {entry.label}
                            </span>
                        ) : (
                            <span
                                key={`o${index}`}
                                id={`${listId}-${index}`}
                                role="option"
                                data-index={index}
                                aria-selected={index === active}
                                aria-disabled={entry.disabled || undefined}
                                data-current={entry.value === chosen || undefined}
                                title={entry.title || undefined}
                                className={styles.option}
                                onPointerMove={() => {
                                    if (!entry.disabled && index !== active) setActive(index);
                                }}
                                onClick={(event) => {
                                    // A label around the field must not take the click as its own.
                                    event.preventDefault();
                                    event.stopPropagation();
                                    if (!entry.disabled) choose(index);
                                }}
                            >
                                <span className={styles.text}>{entry.label}</span>
                            </span>
                        )
                    )}
                </span>
            )}
        </>
    );
}

/**
 * @file frontend/src/components/ui/SuggestInput.tsx
 * @description A text field with suggestions in the app's own style. It
 * replaces <input list> with a <datalist>, whose list the desktop window
 * (WebView2, WebKitGTK) draws as the system's grey box. Anything may still
 * be typed; the suggestions that contain the text show below the field (or
 * above it, when there is more room there) in the same popover as ui/Select.
 * Typing, a click or Down open it; the arrows, Home and End move; Enter or
 * a click take a suggestion; Esc, Tab or a click outside close it, and Esc
 * never closes the dialog around it while the list is open.
 */
"use client";

import React, { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from "react";

import { cx } from "./cx";
import { hasPopover, placeList, type Place } from "./selectList";
import styles from "./select.module.css";

export interface Suggestion {
    value: string;
    /** Shown beside the value, as a <datalist> option's label. */
    label?: string;
}

type Props = Omit<React.InputHTMLAttributes<HTMLInputElement>, "list"> & {
    suggestions: readonly Suggestion[];
    ref?: React.Ref<HTMLInputElement>;
};

/** The suggestions that contain the text, by value or label; all of them for no text. */
export function matching(suggestions: readonly Suggestion[], text: string): Suggestion[] {
    const wanted = text.trim().toLowerCase();
    if (!wanted) return [...suggestions];
    return suggestions.filter(
        (item) =>
            item.value.toLowerCase().includes(wanted) ||
            (item.label ?? "").toLowerCase().includes(wanted)
    );
}

/** Set a React-controlled input's value as typing would, so its onChange runs. */
function typeInto(input: HTMLInputElement, value: string): void {
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set;
    setter?.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
}

export default function SuggestInput({
    ref,
    suggestions,
    className,
    disabled,
    readOnly,
    onKeyDown,
    onMouseDown,
    onBlur,
    onChange,
    ...rest
}: Props) {
    const field = useRef<HTMLInputElement | null>(null);
    const list = useRef<HTMLSpanElement>(null);
    const taking = useRef(false);
    const [shown, setShown] = useState<Suggestion[] | null>(null);
    const [active, setActive] = useState(-1);
    const [place, setPlace] = useState<Place | null>(null);
    const listId = useId();
    const locked = disabled || readOnly;
    if (locked && shown !== null) {
        setShown(null);
        setPlace(null);
    }
    const open = shown !== null;

    const setRef = useCallback(
        (node: HTMLInputElement | null) => {
            field.current = node;
            if (typeof ref === "function") ref(node);
            else if (ref) (ref as React.RefObject<HTMLInputElement | null>).current = node;
        },
        [ref]
    );

    const close = useCallback(() => {
        setShown(null);
        setPlace(null);
        setActive(-1);
    }, []);

    const show = useCallback(
        (text: string, asked = false) => {
            const input = field.current;
            if (!input || input.disabled || input.readOnly) return;
            // Asked for (Down or a click) over a suggestion already taken: all of them.
            const taken = asked && suggestions.some((item) => item.value === text);
            const found = matching(suggestions, taken ? "" : text);
            // Nothing to suggest, or only what is already typed: no list.
            if (found.length === 0 || (!taken && found.length === 1 && found[0].value === text)) {
                close();
                return;
            }
            setShown(found);
            setActive(-1);
            setPlace(
                placeList(input.getBoundingClientRect(), found.length, {
                    width: window.innerWidth,
                    height: window.innerHeight,
                })
            );
        },
        [suggestions, close]
    );

    const take = (index: number) => {
        const input = field.current;
        const item = shown?.[index];
        close();
        if (input && item && input.value !== item.value) {
            // The change a taken suggestion makes does not open the list again.
            taking.current = true;
            typeInto(input, item.value);
            taking.current = false;
        }
    };

    useLayoutEffect(() => {
        const node = list.current;
        if (open && node && hasPopover() && !node.matches(":popover-open")) node.showPopover();
    }, [open]);

    useEffect(() => {
        if (!open || active < 0) return;
        list.current
            ?.querySelector<HTMLElement>(`[data-index="${active}"]`)
            ?.scrollIntoView?.({ block: "nearest" });
    }, [open, active]);

    const rows = shown?.length ?? 0;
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
            const input = field.current;
            if (!input) return;
            const rect = input.getBoundingClientRect();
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

    const keys = (event: React.KeyboardEvent<HTMLInputElement>) => {
        onKeyDown?.(event);
        if (event.defaultPrevented || locked) return;
        const key = event.key;
        if (!open) {
            if (key === "ArrowDown") {
                event.preventDefault();
                show(event.currentTarget.value, true);
            }
            return;
        }
        const last = shown.length - 1;
        const moves: Record<string, () => number> = {
            ArrowDown: () => Math.min(active + 1, last),
            ArrowUp: () => Math.max(active - 1, 0),
            Home: () => 0,
            End: () => last,
        };
        // Home and End move in the list only with Ctrl: alone they move in the text.
        const listKey =
            key === "ArrowDown" ||
            key === "ArrowUp" ||
            ((key === "Home" || key === "End") && event.ctrlKey);
        if (listKey) {
            event.preventDefault();
            setActive(moves[key]());
        } else if (key === "Enter" && active >= 0) {
            event.preventDefault();
            take(active);
        } else if (key === "Escape") {
            // The list closes; the dialog around it stays open.
            event.preventDefault();
            event.stopPropagation();
            close();
        } else if (key === "Tab") {
            close();
        }
    };

    const activeId = open && active >= 0 ? `${listId}-${active}` : undefined;

    return (
        <>
            <input
                ref={setRef}
                role="combobox"
                aria-autocomplete="list"
                aria-expanded={open}
                aria-controls={open ? listId : undefined}
                aria-activedescendant={activeId}
                autoComplete="off"
                className={cx(styles.select, className)}
                data-open={open || undefined}
                disabled={disabled}
                readOnly={readOnly}
                onChange={(event) => {
                    onChange?.(event);
                    if (!taking.current) show(event.target.value);
                }}
                onKeyDown={keys}
                onMouseDown={(event) => {
                    onMouseDown?.(event);
                    if (event.defaultPrevented || event.button !== 0 || locked) return;
                    if (open) close();
                    else show(event.currentTarget.value, true);
                }}
                onBlur={(event) => {
                    onBlur?.(event);
                    if (open && !list.current?.contains(event.relatedTarget as Node | null))
                        close();
                }}
                {...rest}
            />
            {open && place && (
                <span
                    ref={list}
                    id={listId}
                    role="listbox"
                    popover={hasPopover() ? "manual" : undefined}
                    aria-label={rest["aria-label"]}
                    className={styles.list}
                    data-up={place.up || undefined}
                    style={{
                        left: place.left,
                        width: place.width,
                        top: place.top ?? "auto",
                        bottom: place.bottom ?? "auto",
                        maxHeight: place.maxHeight,
                    }}
                    // Focus stays in the field, so typing goes on.
                    onMouseDown={(event) => event.preventDefault()}
                >
                    {shown.map((item, index) => (
                        <span
                            key={item.value}
                            id={`${listId}-${index}`}
                            role="option"
                            data-index={index}
                            aria-selected={index === active}
                            title={item.value}
                            className={styles.option}
                            onPointerMove={() => {
                                if (index !== active) setActive(index);
                            }}
                            onClick={(event) => {
                                // A label around the field must not take the click as its own.
                                event.preventDefault();
                                event.stopPropagation();
                                take(index);
                            }}
                        >
                            <span className={styles.text}>{item.value}</span>
                            {item.label && item.label !== item.value && (
                                <span className={styles.note}>{item.label}</span>
                            )}
                        </span>
                    ))}
                </span>
            )}
        </>
    );
}

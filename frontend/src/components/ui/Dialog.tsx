/**
 * @file frontend/src/components/ui/Dialog.tsx
 * @description A modal question over the page (Z2): a dimmed backdrop and,
 * in the middle, a card with role="dialog". With `onClose`, Esc closes it.
 * Focus moves into the card when it opens (the element marked
 * `data-autofocus`, else the first control), Tab stays inside it, and the
 * focus goes back where it was when it closes. The app's own windows
 * replace the browser's grey alert, confirm and prompt (roadmap point 2).
 */
"use client";

import React, { useEffect, useRef } from "react";

import Card from "./Card";
import { cx } from "./cx";
import styles from "./dialog.module.css";

const FOCUSABLE =
    'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

interface Props extends React.HTMLAttributes<HTMLElement> {
    /** Esc (and the caller's own Cancel) close the dialog. */
    onClose?: () => void;
}

export default function Dialog({ className, onClose, onKeyDown, ...rest }: Props) {
    const card = useRef<HTMLElement>(null);

    useEffect(() => {
        const before = document.activeElement as HTMLElement | null;
        const root = card.current;
        // Respect a control which already took focus.
        if (root && !root.contains(before)) {
            const first =
                root.querySelector<HTMLElement>("[data-autofocus]") ??
                root.querySelector<HTMLElement>(FOCUSABLE) ??
                root;
            first.focus();
        }
        return () => {
            if (before && document.contains(before)) before.focus();
        };
    }, []);

    const keys = (event: React.KeyboardEvent<HTMLElement>) => {
        onKeyDown?.(event);
        if (event.defaultPrevented) {
            return;
        }
        if (event.key === "Escape" && onClose) {
            event.preventDefault();
            event.stopPropagation();
            onClose();
            return;
        }
        if (event.key !== "Tab" || !card.current) {
            return;
        }
        // Tab and Shift+Tab go round the dialog's own controls.
        const controls = [...card.current.querySelectorAll<HTMLElement>(FOCUSABLE)];
        if (controls.length === 0) {
            event.preventDefault();
            return;
        }
        const first = controls[0];
        const last = controls[controls.length - 1];
        if (event.shiftKey && document.activeElement === first) {
            event.preventDefault();
            last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
            event.preventDefault();
            first.focus();
        }
    };

    return (
        <div className={styles.backdrop}>
            <Card
                ref={card}
                role="dialog"
                aria-modal="true"
                tabIndex={-1}
                className={cx(styles.dialog, className)}
                onKeyDown={keys}
                {...rest}
            />
        </div>
    );
}

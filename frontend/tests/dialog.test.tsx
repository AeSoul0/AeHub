/**
 * @file frontend/tests/dialog.test.tsx
 * @description The app's own dialogs (roadmap point 2): Esc, focus kept inside
 * and given back, and no native alert, confirm, prompt or leave-page warning
 * anywhere in the code.
 */
import { fireEvent, render, screen } from "@testing-library/react";
import fs from "node:fs";
import path from "node:path";
import { useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import Button from "@/components/ui/Button";
import ConfirmDialog from "@/components/ui/ConfirmDialog";
import Dialog from "@/components/ui/Dialog";
import { chooseLanguage } from "@/lib/i18n";

beforeEach(() => chooseLanguage("en"));

function Opener({ onConfirm = vi.fn() }: { onConfirm?: () => void }) {
    const [open, setOpen] = useState(false);
    return (
        <>
            <Button onClick={() => setOpen(true)}>Delete</Button>
            {open && (
                <ConfirmDialog
                    title="Delete the note?"
                    confirm="Delete"
                    tone="danger"
                    onCancel={() => setOpen(false)}
                    onConfirm={() => {
                        setOpen(false);
                        onConfirm();
                    }}
                >
                    <p>It cannot be undone.</p>
                </ConfirmDialog>
            )}
        </>
    );
}

describe("ConfirmDialog", () => {
    it("opens on Cancel, closes with Esc and gives the focus back", () => {
        render(<Opener />);
        const opener = screen.getByRole("button", { name: "Delete" });
        opener.focus();
        fireEvent.click(opener);

        const dialog = screen.getByRole("dialog", { name: "Delete the note?" });
        expect(dialog).toHaveAccessibleDescription("It cannot be undone.");
        expect(screen.getByRole("button", { name: "Cancel" })).toHaveFocus();

        fireEvent.keyDown(dialog, { key: "Escape" });
        expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
        expect(opener).toHaveFocus();
    });

    it("keeps Tab inside the dialog, both ways", () => {
        render(<Opener />);
        fireEvent.click(screen.getByRole("button", { name: "Delete" }));
        const dialog = screen.getByRole("dialog");
        const cancel = screen.getByRole("button", { name: "Cancel" });
        const [action] = Array.from(dialog.querySelectorAll("button")).filter(
            (button) => button.textContent === "Delete"
        );

        action.focus();
        fireEvent.keyDown(action, { key: "Tab" });
        expect(cancel).toHaveFocus();
        fireEvent.keyDown(cancel, { key: "Tab", shiftKey: true });
        expect(action).toHaveFocus();
    });

    it("does what it says only on its button", () => {
        const onConfirm = vi.fn();
        render(<Opener onConfirm={onConfirm} />);
        fireEvent.click(screen.getByRole("button", { name: "Delete" }));
        const dialog = screen.getByRole("dialog");
        const action = Array.from(dialog.querySelectorAll("button")).find(
            (button) => button.textContent === "Delete"
        )!;
        fireEvent.click(action);
        expect(onConfirm).toHaveBeenCalledOnce();
        expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });

    it("speaks Italian", () => {
        chooseLanguage("it");
        render(<Opener />);
        fireEvent.click(screen.getByRole("button", { name: "Delete" }));
        expect(screen.getByRole("button", { name: "Annulla" })).toBeInTheDocument();
    });
});

describe("Dialog", () => {
    it("without onClose, Esc leaves it open (a question that needs an answer)", () => {
        render(
            <Dialog aria-label="Notice">
                <button type="button">OK</button>
            </Dialog>
        );
        fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
        expect(screen.getByRole("dialog")).toBeInTheDocument();
        expect(screen.getByRole("button", { name: "OK" })).toHaveFocus();
    });

    it("keeps the focus a control of its own took with autoFocus", () => {
        render(
            <Dialog aria-label="Notice">
                <input aria-label="Never again" type="checkbox" />
                <button type="button" autoFocus>
                    OK
                </button>
            </Dialog>
        );
        expect(screen.getByRole("button", { name: "OK" })).toHaveFocus();
    });
});

// ============================================================================
// NO NATIVE POP-UP LEFT IN THE CODE
// ============================================================================

const ROOT = path.resolve(__dirname, "..", "..");
const NATIVE =
    /\b(?:window\.)?(?:alert|confirm|prompt)\s*\(|\bbeforeunload\b|\bonbeforeunload\b|\bshowModalDialog\b/;

function sources(folder: string, suffixes: string[]): string[] {
    const found: string[] = [];
    for (const entry of fs.readdirSync(folder, { withFileTypes: true })) {
        const full = path.join(folder, entry.name);
        if (entry.isDirectory()) {
            if (entry.name !== "node_modules" && entry.name !== "gen") {
                found.push(...sources(full, suffixes));
            }
        } else if (suffixes.some((suffix) => entry.name.endsWith(suffix))) {
            found.push(full);
        }
    }
    return found;
}

describe("Native pop-ups (roadmap point 2)", () => {
    it("no alert, confirm, prompt or leave-page warning in the frontend or the desktop pages", () => {
        const files = [
            ...sources(path.join(ROOT, "frontend", "src"), [".ts", ".tsx", ".js"]),
            ...sources(path.join(ROOT, "desktop", "ui"), [".js", ".html"]),
        ];
        expect(files.length).toBeGreaterThan(50);
        const offenders = files.flatMap((file) =>
            fs
                .readFileSync(file, "utf-8")
                .split("\n")
                .map((line, index) => ({ line, index }))
                // Comments may name them; code may not call them.
                .filter(({ line }) => NATIVE.test(line) && !/^\s*(\/\/|\*|\/\*)/.test(line))
                .map(({ index }) => `${path.relative(ROOT, file)}:${index + 1}`)
        );
        expect(offenders).toEqual([]);
    });
});

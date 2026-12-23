/**
 * @file frontend/tests/suggestInput.test.tsx
 * @description The text fields with suggestions in the app's own style
 * (ui/SuggestInput), which replace <input list> + <datalist>: typing shows
 * the suggestions that contain the text, the keyboard and a click take one,
 * and anything else may still be typed. Edge cases: no match, only the text
 * already typed, Down or a click over a suggestion already taken (all of
 * them), Enter with nothing highlighted (left to the form), Esc inside a
 * dialog, disabled and read-only fields, labels, and no <datalist> left.
 */
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";

import { fireEvent, render, screen, within } from "@testing-library/react";
import React, { useState } from "react";
import { describe, expect, it, vi } from "vitest";

import Dialog from "@/components/ui/Dialog";
import SuggestInput, { matching, type Suggestion } from "@/components/ui/SuggestInput";

const MODELS: Suggestion[] = [
    { value: "gpt-5.5", label: "GPT 5.5 · 400k" },
    { value: "gpt-5.5-mini" },
    { value: "claude-sonnet-5.5", label: "Claude Sonnet" },
];

function Model({
    initial = "",
    onSubmit = () => {},
    ...rest
}: { initial?: string; onSubmit?: () => void } & Partial<
    React.ComponentProps<typeof SuggestInput>
>) {
    const [value, setValue] = useState(initial);
    return (
        <form
            onSubmit={(event) => {
                event.preventDefault();
                onSubmit();
            }}
        >
            <SuggestInput
                aria-label="Model"
                suggestions={MODELS}
                value={value}
                onChange={(event) => setValue(event.target.value)}
                {...rest}
            />
        </form>
    );
}

const field = () => screen.getByRole("combobox", { name: "Model" }) as HTMLInputElement;
const list = () => screen.queryByRole("listbox");
const names = () =>
    within(screen.getByRole("listbox"))
        .getAllByRole("option")
        .map((option) => option.querySelector("span")?.textContent);
const press = (key: string, extra: Partial<KeyboardEventInit> = {}) =>
    fireEvent.keyDown(field(), { key, ...extra });

describe("SuggestInput", () => {
    it("shows the suggestions that contain the typed text, with their labels", () => {
        render(<Model />);
        expect(field()).toHaveAttribute("aria-autocomplete", "list");
        expect(field()).toHaveAttribute("autocomplete", "off");
        fireEvent.change(field(), { target: { value: "GPT" } });
        expect(list()).toHaveAccessibleName("Model");
        expect(names()).toEqual(["gpt-5.5", "gpt-5.5-mini"]);
        expect(screen.getByText("GPT 5.5 · 400k")).toBeInTheDocument();
        // By label too.
        fireEvent.change(field(), { target: { value: "sonnet" } });
        expect(names()).toEqual(["claude-sonnet-5.5"]);
        // No match: no list, and the text stays as typed.
        fireEvent.change(field(), { target: { value: "llama" } });
        expect(list()).toBeNull();
        expect(field().value).toBe("llama");
    });

    it("takes a suggestion with a click and keeps the focus in the field", () => {
        render(<Model />);
        field().focus();
        fireEvent.change(field(), { target: { value: "claude" } });
        const option = within(screen.getByRole("listbox")).getByRole("option");
        expect(fireEvent.mouseDown(option)).toBe(false);
        fireEvent.click(option);
        expect(field().value).toBe("claude-sonnet-5.5");
        expect(list()).toBeNull();
        expect(field()).toHaveFocus();
    });

    it("works with the keyboard; Enter with nothing highlighted is left to the form", () => {
        render(<Model />);
        press("ArrowDown");
        expect(names()).toHaveLength(3);
        expect(field()).not.toHaveAttribute("aria-activedescendant");
        // Not prevented: the browser submits the form as usual.
        expect(press("Enter")).toBe(true);
        press("ArrowDown");
        press("ArrowDown");
        press("ArrowDown");
        press("ArrowDown"); // stops at the end
        const active = () =>
            within(screen.getByRole("listbox")).getByRole("option", { selected: true });
        expect(active()).toHaveTextContent("claude-sonnet-5.5");
        expect(field()).toHaveAttribute("aria-activedescendant", active().id);
        press("Home", { ctrlKey: true });
        expect(active()).toHaveTextContent("gpt-5.5");
        // Taking "gpt-5.5", which "gpt-5.5-mini" also contains, does not open the list again.
        press("Enter");
        expect(field().value).toBe("gpt-5.5");
        expect(list()).toBeNull();
        press("ArrowDown");
        press("End", { ctrlKey: true });
        press("ArrowUp");
        expect(active()).toHaveTextContent("gpt-5.5-mini");
        // Home alone moves in the text, not in the list.
        press("Home");
        expect(active()).toHaveTextContent("gpt-5.5-mini");
        const enter = fireEvent.keyDown(field(), { key: "Enter" });
        expect(enter).toBe(false);
        expect(field().value).toBe("gpt-5.5-mini");
        expect(list()).toBeNull();
        // Tab closes without taking anything.
        fireEvent.change(field(), { target: { value: "gpt" } });
        press("ArrowDown");
        press("Tab");
        expect(list()).toBeNull();
        expect(field().value).toBe("gpt");
    });

    it("offers all of them again when asked over a suggestion already taken", () => {
        render(<Model initial="gpt-5.5-mini" />);
        // Typing the exact name alone shows no list of one.
        fireEvent.change(field(), { target: { value: "claude-sonnet-5.5" } });
        expect(list()).toBeNull();
        press("ArrowDown");
        expect(names()).toHaveLength(3);
        fireEvent.mouseDown(field(), { button: 0 });
        expect(list()).toBeNull(); // a second click closes it
        fireEvent.mouseDown(field(), { button: 0 });
        expect(names()).toHaveLength(3);
        fireEvent.mouseDown(field(), { button: 2 });
        expect(list()).not.toBeNull();
    });

    it("closes on Esc without closing the dialog, and on a click outside or a blur", () => {
        const closed = vi.fn();
        render(
            <Dialog aria-label="Ask" onClose={closed}>
                <Model />
                <button type="button">elsewhere</button>
            </Dialog>
        );
        press("ArrowDown");
        press("Escape");
        expect(list()).toBeNull();
        expect(closed).not.toHaveBeenCalled();
        press("Escape");
        expect(closed).toHaveBeenCalledTimes(1);
        press("ArrowDown");
        fireEvent.pointerDown(screen.getByRole("button", { name: "elsewhere" }));
        expect(list()).toBeNull();
        press("ArrowDown");
        fireEvent.blur(field(), {
            relatedTarget: screen.getByRole("button", { name: "elsewhere" }),
        });
        expect(list()).toBeNull();
    });

    it("never opens on a disabled or read-only field, and closes when one becomes so", () => {
        const { rerender } = render(<Model disabled />);
        press("ArrowDown");
        fireEvent.mouseDown(field(), { button: 0 });
        expect(list()).toBeNull();
        rerender(<Model readOnly />);
        press("ArrowDown");
        expect(list()).toBeNull();
        rerender(<Model />);
        press("ArrowDown");
        expect(list()).not.toBeNull();
        rerender(<Model disabled />);
        expect(list()).toBeNull();
    });

    it("follows its field when the page scrolls and closes once it is out of sight", () => {
        render(<Model />);
        let top = 100;
        vi.spyOn(field(), "getBoundingClientRect").mockImplementation(
            () =>
                ({ left: 0, top, width: 300, height: 30, right: 300, bottom: top + 30 }) as DOMRect
        );
        press("ArrowDown");
        expect(list()).toHaveStyle({ top: "134px" });
        fireEvent.scroll(list()!);
        top = 50;
        fireEvent.scroll(window);
        expect(list()).toHaveStyle({ top: "84px" });
        top = -100;
        fireEvent.scroll(window);
        expect(list()).toBeNull();
    });

    it("passes a ref and the page's own handlers through", () => {
        const ref = React.createRef<HTMLInputElement>();
        const keyed = vi.fn((event: React.KeyboardEvent) => event.preventDefault());
        let node: HTMLInputElement | null = null;
        render(
            <>
                <SuggestInput ref={ref} aria-label="One" suggestions={MODELS} onKeyDown={keyed} />
                <SuggestInput
                    ref={(element) => void (node = element)}
                    aria-label="Two"
                    suggestions={[]}
                />
            </>
        );
        expect(ref.current).toBe(screen.getByRole("combobox", { name: "One" }));
        expect(node).toBe(screen.getByRole("combobox", { name: "Two" }));
        fireEvent.keyDown(ref.current!, { key: "ArrowDown" });
        expect(keyed).toHaveBeenCalled();
        expect(screen.queryByRole("listbox")).toBeNull();
        // No suggestions at all: never a list.
        fireEvent.keyDown(screen.getByRole("combobox", { name: "Two" }), { key: "ArrowDown" });
        expect(screen.queryByRole("listbox")).toBeNull();
    });

    it("matches by value or label, ignoring case and spaces around", () => {
        expect(matching(MODELS, "  ")).toHaveLength(3);
        expect(matching(MODELS, " MINI ")).toEqual([{ value: "gpt-5.5-mini" }]);
        expect(matching(MODELS, "400k").map((item) => item.value)).toEqual(["gpt-5.5"]);
        expect(matching([], "x")).toEqual([]);
    });
});

describe("No system suggestion list left", () => {
    it("uses ui/SuggestInput instead of <datalist> everywhere", () => {
        const root = join(__dirname, "..", "src");
        const offenders: string[] = [];
        const walk = (folder: string) => {
            for (const name of readdirSync(folder)) {
                const path = join(folder, name);
                if (statSync(path).isDirectory()) walk(path);
                else if (/\.tsx$/.test(name) && !path.endsWith(join("ui", "SuggestInput.tsx"))) {
                    const code = readFileSync(path, "utf-8");
                    if (/<datalist[\s>]|\slist=[{"]/.test(code)) offenders.push(path);
                }
            }
        };
        walk(root);
        expect(offenders).toEqual([]);
    });
});

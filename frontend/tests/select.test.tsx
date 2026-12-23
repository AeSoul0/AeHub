/**
 * @file frontend/tests/select.test.tsx
 * @description The drop-down menus in the app's own style (ui/Select): a
 * click or a key opens the app's list instead of the system's grey one, the
 * keyboard moves and chooses in it, Esc closes it without closing the
 * dialog around it, and the choice reaches `onChange` as before. Edge cases:
 * disabled field and entries, groups, a scrolling page, the same value again, a choice
 * refused by the page, type-ahead, a list near the bottom or the right edge
 * of a small window, and no native <select> left anywhere else.
 */
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";

import { act, fireEvent, render, screen, within } from "@testing-library/react";
import React, { useState } from "react";
import { describe, expect, it, vi } from "vitest";

import Dialog from "@/components/ui/Dialog";
import { Field } from "@/components/ui/Field";
import Select from "@/components/ui/Select";
import { nextChoice, placeList, readEntries, type Entry } from "@/components/ui/selectList";

function Effort({
    onChange = () => {},
    disabled = false,
}: {
    onChange?: (value: string) => void;
    disabled?: boolean;
}) {
    const [value, setValue] = useState("default");
    return (
        <Field>
            How much the models think
            <Select
                value={value}
                disabled={disabled}
                onChange={(event) => {
                    setValue(event.target.value);
                    onChange(event.target.value);
                }}
            >
                <option value="default">each model&apos;s default</option>
                <option value="auto">automatic</option>
                <option value="low">low</option>
                <option value="medium" disabled>
                    medium
                </option>
                <option value="high">high</option>
                <option value="max">maximum</option>
            </Select>
        </Field>
    );
}

const field = () =>
    screen.getByRole("combobox", { name: /How much the models think/ }) as HTMLSelectElement;
const list = () => screen.queryByRole("listbox");
const choices = () => within(screen.getByRole("listbox")).getAllByRole("option");
const choice = (name: string) => within(screen.getByRole("listbox")).getByRole("option", { name });
const active = () => list()?.querySelector('[aria-selected="true"]')?.textContent;
const press = (key: string, extra: Partial<KeyboardEventInit> = {}) =>
    fireEvent.keyDown(field(), { key, ...extra });

describe("Select", () => {
    it("opens the app's list on a click, never the system's, and chooses with a click", () => {
        const changed = vi.fn();
        render(<Effort onChange={changed} />);
        expect(list()).toBeNull();
        const down = fireEvent.mouseDown(field(), { button: 0 });
        expect(down).toBe(false); // the system list was refused
        expect(list()).toHaveAccessibleName("How much the models think");
        expect(field()).toHaveAttribute("aria-expanded", "true");
        expect(field()).toHaveFocus();
        const options = choices();
        expect(options.map((option) => option.textContent)).toEqual([
            "each model's default",
            "automatic",
            "low",
            "medium",
            "high",
            "maximum",
        ]);
        // The current choice is marked and highlighted.
        expect(options[0]).toHaveAttribute("data-current", "true");
        expect(options[0]).toHaveAttribute("aria-selected", "true");
        expect(options[3]).toHaveAttribute("aria-disabled", "true");
        fireEvent.click(choice("high"));
        expect(changed).toHaveBeenCalledWith("high");
        expect(field().value).toBe("high");
        expect(list()).toBeNull();
        expect(field()).toHaveAttribute("aria-expanded", "false");
    });

    it("toggles on a second click, ignores other buttons and closes on a click outside", () => {
        render(
            <>
                <Effort />
                <button type="button">elsewhere</button>
            </>
        );
        fireEvent.mouseDown(field(), { button: 2 });
        expect(list()).toBeNull();
        fireEvent.mouseDown(field(), { button: 0 });
        expect(list()).not.toBeNull();
        fireEvent.mouseDown(field(), { button: 0 });
        expect(list()).toBeNull();
        fireEvent.mouseDown(field(), { button: 0 });
        fireEvent.pointerDown(screen.getByRole("button", { name: "elsewhere" }));
        expect(list()).toBeNull();
    });

    it("opens on a touch without the phone's picker, once", () => {
        render(<Effort />);
        fireEvent.pointerDown(field(), { pointerType: "touch" });
        expect(list()).not.toBeNull();
        // The mouse event the touch also sends does not close it again.
        fireEvent.mouseDown(field(), { button: 0 });
        expect(list()).not.toBeNull();
    });

    it("works with the keyboard alone, skipping disabled entries", () => {
        const changed = vi.fn();
        render(<Effort onChange={changed} />);
        field().focus();
        press("ArrowDown");
        expect(active()).toBe("each model's default");
        press("ArrowDown");
        press("ArrowDown");
        expect(active()).toBe("low");
        press("ArrowDown");
        expect(active()).toBe("high"); // medium is disabled
        press("ArrowUp");
        expect(active()).toBe("low");
        press("End");
        expect(active()).toBe("maximum");
        press("ArrowDown");
        expect(active()).toBe("maximum"); // stops at the end
        press("Home");
        expect(active()).toBe("each model's default");
        press("PageDown");
        expect(active()).toBe("maximum");
        press("PageUp");
        expect(active()).toBe("each model's default");
        press("ArrowDown");
        press("Enter");
        expect(changed).toHaveBeenLastCalledWith("auto");
        expect(list()).toBeNull();
        for (const key of [" ", "F4", "Enter", "ArrowUp"]) {
            press(key);
            expect(list()).not.toBeNull();
            press("Escape");
            expect(list()).toBeNull();
        }
        press("ArrowDown", { altKey: true });
        press("ArrowDown");
        press("ArrowUp", { altKey: true });
        expect(changed).toHaveBeenLastCalledWith("low");
        // Space chooses too; Tab closes without choosing.
        press(" ");
        press("ArrowDown");
        press(" ");
        expect(changed).toHaveBeenLastCalledWith("high");
        press(" ");
        press("ArrowDown");
        press("Tab");
        expect(list()).toBeNull();
        expect(field().value).toBe("high");
        expect(changed).toHaveBeenCalledTimes(3);
    });

    it("jumps to an entry by its first letters, round the same letter", () => {
        render(<Effort />);
        press("ArrowDown");
        press("h");
        expect(active()).toBe("high");
        press("m");
        expect(active()).toBe("high"); // "hm" starts no entry: it stays
        vi.useFakeTimers();
        try {
            vi.advanceTimersByTime(1000);
            press("a");
            expect(active()).toBe("automatic");
            press("a");
            expect(active()).toBe("automatic"); // the only one starting with "a"
        } finally {
            vi.useRealTimers();
        }
        // Ctrl and a letter are not typed.
        press("l", { ctrlKey: true });
        expect(active()).toBe("automatic");
    });

    it("sends no change when the same value is chosen again", () => {
        const changed = vi.fn();
        render(<Effort onChange={changed} />);
        fireEvent.mouseDown(field(), { button: 0 });
        fireEvent.click(choice("each model's default"));
        fireEvent.mouseDown(field(), { button: 0 });
        fireEvent.click(choice("medium"));
        expect(changed).not.toHaveBeenCalled();
        expect(list()).not.toBeNull(); // a disabled entry does not close it
    });

    it("keeps the page's value when the page refuses the choice", () => {
        function Fixed() {
            return (
                <Select aria-label="Fixed" value="a" onChange={() => {}}>
                    <option value="a">A</option>
                    <option value="b">B</option>
                </Select>
            );
        }
        render(<Fixed />);
        const fixed = screen.getByRole("combobox", { name: "Fixed" }) as HTMLSelectElement;
        fireEvent.mouseDown(fixed, { button: 0 });
        fireEvent.click(choice("B"));
        expect(fixed.value).toBe("a");
    });

    it("never opens when disabled, and closes when disabled while open", () => {
        const { rerender } = render(<Effort disabled />);
        fireEvent.mouseDown(field(), { button: 0 });
        press("ArrowDown");
        fireEvent.pointerDown(field(), { pointerType: "touch" });
        expect(list()).toBeNull();
        rerender(<Effort />);
        press("ArrowDown");
        expect(list()).not.toBeNull();
        rerender(<Effort disabled />);
        expect(list()).toBeNull();
    });

    it("closes on Esc without closing the dialog around it", () => {
        const closed = vi.fn();
        render(
            <Dialog aria-label="Ask" onClose={closed}>
                <Effort />
            </Dialog>
        );
        press("ArrowDown");
        press("Escape");
        expect(list()).toBeNull();
        expect(closed).not.toHaveBeenCalled();
        press("Escape");
        expect(closed).toHaveBeenCalledTimes(1);
    });

    it("follows its field when the page scrolls, and closes once the field is out of sight", () => {
        render(<Effort />);
        let top = 100;
        vi.spyOn(field(), "getBoundingClientRect").mockImplementation(
            () =>
                ({ left: 20, top, width: 300, height: 30, right: 320, bottom: top + 30 }) as DOMRect
        );
        press("ArrowDown");
        expect(list()).toHaveStyle({ top: "134px" });
        // The list's own scroll changes nothing.
        fireEvent.scroll(list()!);
        expect(list()).toHaveStyle({ top: "134px" });
        top = 60;
        fireEvent.scroll(window);
        expect(list()).toHaveStyle({ top: "94px" });
        act(() => {
            window.dispatchEvent(new Event("resize"));
        });
        expect(list()).not.toBeNull();
        top = -40;
        fireEvent.scroll(document);
        expect(list()).toBeNull();
        top = 100;
        press("ArrowDown");
        top = window.innerHeight + 5;
        act(() => {
            window.dispatchEvent(new Event("resize"));
        });
        expect(list()).toBeNull();
    });

    it("closes when the focus leaves the field", () => {
        render(
            <>
                <Effort />
                <button type="button">next</button>
            </>
        );
        press("ArrowDown");
        fireEvent.blur(field(), { relatedTarget: screen.getByRole("button", { name: "next" }) });
        expect(list()).toBeNull();
    });

    it("shows the groups of a select as captions, not as choices", () => {
        render(
            <Select aria-label="Provider" defaultValue="openai:gpt">
                <option value="">automatic</option>
                <optgroup label="OpenAI">
                    <option value="openai:gpt">gpt</option>
                </optgroup>
                <optgroup label="Off" disabled>
                    <option value="off:x">x</option>
                </optgroup>
            </Select>
        );
        fireEvent.mouseDown(screen.getByRole("combobox", { name: "Provider" }), { button: 0 });
        expect(screen.getByRole("listbox")).toHaveAccessibleName("Provider");
        expect(choices().map((option) => option.textContent)).toEqual(["automatic", "gpt", "x"]);
        expect(screen.getByText("OpenAI")).not.toHaveAttribute("role", "option");
        expect(choice("x")).toHaveAttribute("aria-disabled", "true");
        expect(choice("gpt")).toHaveAttribute("aria-selected", "true");
    });

    it("passes a ref and its own handlers through", () => {
        const ref = React.createRef<HTMLSelectElement>();
        const keyed = vi.fn((event: React.KeyboardEvent) => event.preventDefault());
        const blurred = vi.fn();
        let node: HTMLSelectElement | null = null;
        const { unmount } = render(
            <>
                <Select ref={ref} aria-label="One" onKeyDown={keyed} onBlur={blurred}>
                    <option>a</option>
                </Select>
                <Select ref={(element) => void (node = element)} aria-label="Two">
                    <option>b</option>
                </Select>
            </>
        );
        expect(ref.current).toBe(screen.getByRole("combobox", { name: "One" }));
        expect(node).toBe(screen.getByRole("combobox", { name: "Two" }));
        fireEvent.keyDown(ref.current!, { key: "ArrowDown" });
        expect(keyed).toHaveBeenCalled();
        expect(screen.queryByRole("listbox")).toBeNull(); // the page's handler took the key
        fireEvent.blur(ref.current!);
        expect(blurred).toHaveBeenCalled();
        unmount();
    });
});

describe("Select helpers", () => {
    const entry = (value: string, extra: Partial<Entry> = {}): Entry => ({
        group: false,
        value,
        label: value,
        title: "",
        disabled: false,
        ...extra,
    });

    it("moves only between usable entries", () => {
        const entries = [
            entry("g", { group: true, disabled: true }),
            entry("a"),
            entry("b", { disabled: true }),
            entry("c"),
        ];
        expect(nextChoice(entries, -1, 1)).toBe(1);
        expect(nextChoice(entries, 1, 1)).toBe(3);
        expect(nextChoice(entries, 3, 1)).toBe(3);
        expect(nextChoice(entries, 3, -1)).toBe(1);
        expect(nextChoice(entries, 1, -1)).toBe(1);
        expect(nextChoice(entries, 4, -10)).toBe(1);
        expect(nextChoice([], -1, 1)).toBe(-1);
    });

    const rect = (left: number, top: number, width: number, height: number) =>
        ({ left, top, width, height, right: left + width, bottom: top + height }) as DOMRect;

    it("opens below the field when there is room", () => {
        const place = placeList(rect(50, 60, 950, 40), 7, { width: 1280, height: 800 });
        expect(place).toMatchObject({ up: false, top: 104, left: 50, width: 950 });
        expect(place.maxHeight).toBe(320);
    });

    it("opens above the field near the bottom of the window", () => {
        const place = placeList(rect(50, 700, 300, 40), 7, { width: 1280, height: 800 });
        expect(place.up).toBe(true);
        expect(place.bottom).toBe(104);
        expect(place.top).toBeUndefined();
    });

    it("stays inside a 360 px window, however wide or far right the field", () => {
        const right = placeList(rect(300, 100, 40, 30), 3, { width: 360, height: 640 });
        expect(right.width).toBe(160);
        expect(right.left + right.width).toBeLessThanOrEqual(352);
        const wide = placeList(rect(-20, 100, 500, 30), 3, { width: 360, height: 640 });
        expect(wide.left).toBe(8);
        expect(wide.width).toBe(344);
    });

    it("keeps at least one row when the window is tiny", () => {
        const place = placeList(rect(0, 0, 100, 30), 9, { width: 200, height: 40 });
        expect(place.maxHeight).toBeGreaterThanOrEqual(50);
    });

    it("reads options and groups from the page", () => {
        const select = document.createElement("select");
        select.innerHTML =
            '<option value="a" title="first">A</option><optgroup label="G" disabled><option value="b">B</option></optgroup>';
        expect(readEntries(select)).toEqual([
            { group: false, value: "a", label: "A", title: "first", disabled: false },
            { group: true, value: "", label: "G", title: "", disabled: true },
            { group: false, value: "b", label: "B", title: "", disabled: true },
        ]);
    });
});

describe("No system drop-down left", () => {
    it("draws every menu of the app with ui/Select", () => {
        const root = join(__dirname, "..", "src");
        const offenders: string[] = [];
        const walk = (folder: string) => {
            for (const name of readdirSync(folder)) {
                const path = join(folder, name);
                if (statSync(path).isDirectory()) walk(path);
                else if (/\.tsx$/.test(name) && !path.endsWith(join("ui", "Select.tsx"))) {
                    if (/<select[\s>]/.test(readFileSync(path, "utf-8"))) offenders.push(path);
                }
            }
        };
        walk(root);
        expect(offenders).toEqual([]);
    });
});

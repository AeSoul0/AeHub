/**
 * @file frontend/src/components/ui/selectList.ts
 * @description What the app's drop-down menu (ui/Select) works out on its
 * own: the entries of a <select> and the name of its list, where the list
 * goes in the window, and the next choice the keyboard moves to.
 */
/** An entry of the list: a choice, or the caption of an <optgroup>. */
export interface Entry {
    group: boolean;
    value: string;
    label: string;
    title: string;
    disabled: boolean;
}

export interface Place {
    left: number;
    width: number;
    top?: number;
    bottom?: number;
    maxHeight: number;
    up: boolean;
}

const MARGIN = 8;
const GAP = 4;
const ROW = 34;
const TALLEST = 320;

/** The entries of a <select>, in order, read from the page as it is now. */
export function readEntries(select: HTMLSelectElement): Entry[] {
    const entries: Entry[] = [];
    const add = (option: HTMLOptionElement, disabled: boolean) =>
        entries.push({
            group: false,
            value: option.value,
            label: option.text,
            title: option.title,
            disabled: disabled || option.disabled,
        });
    for (const child of Array.from(select.children)) {
        if (child instanceof HTMLOptionElement) {
            add(child, false);
        } else if (child instanceof HTMLOptGroupElement) {
            entries.push({ group: true, value: "", label: child.label, title: "", disabled: true });
            for (const option of Array.from(child.querySelectorAll("option")))
                add(option, child.disabled);
        }
    }
    return entries;
}

/** Where the list goes: below the field, or above when there is more room. */
export function placeList(
    field: DOMRect,
    rows: number,
    view: { width: number; height: number }
): Place {
    const wanted = Math.min(rows * ROW + 2 * MARGIN, TALLEST);
    const below = view.height - field.bottom - GAP - MARGIN;
    const above = field.top - GAP - MARGIN;
    const up = below < wanted && above > below;
    const room = Math.max(up ? above : below, ROW + 2 * MARGIN);
    const width = Math.min(Math.max(field.width, 160), view.width - 2 * MARGIN);
    const left = Math.max(MARGIN, Math.min(field.left, view.width - width - MARGIN));
    const maxHeight = Math.min(room, TALLEST);
    return up
        ? { left, width, bottom: view.height - field.top + GAP, maxHeight, up }
        : { left, width, top: field.bottom + GAP, maxHeight, up };
}

/** The next choice from `from`, `step` entries on, skipping captions and disabled ones. */
export function nextChoice(entries: Entry[], from: number, step: number): number {
    const usable = (index: number) =>
        entries[index] && !entries[index].group && !entries[index].disabled;
    const direction = step < 0 ? -1 : 1;
    let found = from;
    let index = from;
    for (let moved = 0; moved < Math.abs(step);) {
        index += direction;
        if (index < 0 || index >= entries.length) break;
        if (usable(index)) {
            found = index;
            moved += 1;
        }
    }
    return found;
}

/** The name of the list: the field's own label, without the choices inside it. */
export function listName(select: HTMLSelectElement): string | undefined {
    const own = select.getAttribute("aria-label") || select.title;
    if (own) return own;
    const label = select.labels?.[0];
    if (!label) return undefined;
    const copy = label.cloneNode(true) as HTMLElement;
    copy.querySelectorAll("select, [role='listbox']").forEach((node) => node.remove());
    return copy.textContent?.trim() || undefined;
}

/** The Popover API (top layer); without it the list is a plain fixed box. */
export function hasPopover(): boolean {
    return (
        typeof HTMLElement !== "undefined" &&
        typeof HTMLElement.prototype.showPopover === "function"
    );
}

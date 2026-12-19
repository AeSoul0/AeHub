/**
 * @file frontend/src/lib/storage.ts
 * @description Browser preferences are optional during server rendering and in private windows.
 */

export function readLocal(key: string): string | null {
    try {
        return window.localStorage.getItem(key);
    } catch {
        return null;
    }
}

export function writeLocal(key: string, value: string | null): void {
    try {
        if (value === null) window.localStorage.removeItem(key);
        else window.localStorage.setItem(key, value);
    } catch {
        // The current page keeps its own state when persistence is unavailable.
    }
}

/** A missing or unrecognized preference keeps the switch's original default. */
export function localSwitch(key: string, defaultOn: boolean) {
    return {
        read: () => (defaultOn ? readLocal(key) !== "off" : readLocal(key) === "on"),
        save: (on: boolean) => writeLocal(key, on ? "on" : "off"),
    };
}

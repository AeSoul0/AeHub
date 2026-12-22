/**
 * @file frontend/tests/canvas.test.tsx
 * @description The two canvases of the Nucleo (Z10): the sphere (Orb) and the
 * sky (StarField), on a 2D context that records what is drawn and with the
 * animation frames run by hand. They draw in every mode, follow
 * prefers-reduced-motion, start the sky only once the page is idle, and stop
 * everything when they leave the page.
 */
import { act, render } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import Orb from "@/components/nucleo/Orb";
import StarField from "@/components/nucleo/StarField";
import type { OrbMode } from "@/lib/nucleo/engine";

interface Recorded {
    calls: { name: string; args: unknown[] }[];
    count: (name: string) => number;
}

/** A 2D context that records each call; gradients take colour stops. */
function fakeCanvas(): Recorded {
    const calls: Recorded["calls"] = [];
    const gradient = { addColorStop: () => undefined };
    const ctx = new Proxy({} as Record<string, unknown>, {
        get(target, name: string) {
            if (name in target) {
                return target[name];
            }
            return (...args: unknown[]) => {
                calls.push({ name, args });
                return name.startsWith("create") ? gradient : undefined;
            };
        },
        set(target, name: string, value) {
            target[name] = value;
            return true;
        },
    });
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(
        () => ctx as unknown as CanvasRenderingContext2D
    );
    // jsdom has no Path2D: the sphere fills its dots by buckets of paths.
    vi.stubGlobal(
        "Path2D",
        class {
            arc() {}
            moveTo() {}
            lineTo() {}
            rect() {}
            closePath() {}
        }
    );
    vi.spyOn(HTMLCanvasElement.prototype, "getBoundingClientRect").mockReturnValue({
        width: 400,
        height: 400,
    } as DOMRect);
    return { calls, count: (name) => calls.filter((call) => call.name === name).length };
}

/** Animation frames, run by hand, 33 ms apart. */
function frames() {
    let queue: FrameRequestCallback[] = [];
    let now = 1000;
    let cancelled = 0;
    vi.spyOn(performance, "now").mockImplementation(() => now);
    vi.stubGlobal("requestAnimationFrame", (callback: FrameRequestCallback) => {
        queue.push(callback);
        return queue.length;
    });
    vi.stubGlobal("cancelAnimationFrame", () => {
        cancelled += 1;
    });
    return {
        run(count: number) {
            for (let i = 0; i < count; i++) {
                now += 33.4;
                const due = queue;
                queue = [];
                due.forEach((callback) => callback(now));
            }
        },
        pending: () => queue.length,
        cancelled: () => cancelled,
    };
}

function motion(reduce: boolean) {
    vi.stubGlobal("matchMedia", (query: string) => ({
        matches: reduce && query.includes("reduce"),
        media: query,
        addEventListener: () => undefined,
        removeEventListener: () => undefined,
    }));
}

function resizeObserver() {
    const observed = { disconnected: 0 };
    vi.stubGlobal(
        "ResizeObserver",
        class {
            observe() {}
            disconnect() {
                observed.disconnected += 1;
            }
        }
    );
    return observed;
}

const MODES: OrbMode[] = ["idle", "listening", "thinking", "tool", "approval", "speaking"];

describe("Orb", () => {
    it("draws every mode, with moons, sparks and the voice level", () => {
        const canvas = fakeCanvas();
        const clock = frames();
        motion(false);
        resizeObserver();
        const level = vi.fn(() => 0.6);

        const { rerender } = render(
            <Orb mode="idle" moons={[]} level={level} spark={{ count: 0, amber: false }} />
        );
        clock.run(3);
        // The dots go into paths by colour and alpha, one fill each.
        expect(canvas.count("fill")).toBeGreaterThan(10);

        MODES.forEach((mode, index) => {
            rerender(
                <Orb
                    mode={mode}
                    moons={index % 2 ? [{ id: "a", label: "research" }] : []}
                    level={level}
                    spark={{ count: index + 1, amber: mode === "approval" }}
                />
            );
            clock.run(20);
        });

        // The level is read only while listening or speaking.
        expect(level).toHaveBeenCalled();
        // A moon writes its label; sparks and the scan draw lines.
        expect(canvas.count("fillText")).toBeGreaterThan(0);
        expect(canvas.count("stroke")).toBeGreaterThan(0);
        expect(canvas.calls.every((call) => call.args.every((arg) => arg !== Infinity))).toBe(true);
    });

    it("stops drawing and watching the size when it leaves the page", () => {
        fakeCanvas();
        const clock = frames();
        motion(true);
        const observer = resizeObserver();

        const { unmount } = render(
            <Orb mode="thinking" moons={[]} level={() => 0} spark={{ count: 0, amber: false }} />
        );
        clock.run(5);
        unmount();

        expect(clock.cancelled()).toBe(1);
        expect(observer.disconnected).toBe(1);
    });

    it("draws nothing without a 2D canvas", () => {
        const clock = frames();
        render(<Orb mode="idle" moons={[]} level={() => 0} spark={{ count: 0, amber: false }} />);
        expect(clock.pending()).toBe(0);
    });
});

describe("StarField", () => {
    function idle() {
        let start: (() => void) | null = null;
        vi.stubGlobal("requestIdleCallback", (callback: () => void) => {
            start = callback;
            return 7;
        });
        const cancelIdle = vi.fn();
        vi.stubGlobal("cancelIdleCallback", cancelIdle);
        return { fire: () => act(() => start?.()), cancelIdle };
    }

    it("waits for the idle page, then draws the stars", () => {
        const canvas = fakeCanvas();
        const clock = frames();
        motion(false);
        const page = idle();

        render(<StarField />);
        clock.run(3);
        // Only the nebula, painted once on its own canvas: no frame yet.
        expect(canvas.count("clearRect")).toBe(0);

        page.fire();
        clock.run(4);
        expect(canvas.count("fillRect") + canvas.count("arc")).toBeGreaterThan(20);
        expect(canvas.count("drawImage")).toBeGreaterThan(0);
    });

    it("keeps the stars still under prefers-reduced-motion, and stops when it leaves", () => {
        const canvas = fakeCanvas();
        const clock = frames();
        motion(true);
        const page = idle();
        const removed = vi.spyOn(window, "removeEventListener");

        const { unmount } = render(<StarField />);
        page.fire();
        clock.run(2);
        const positions = () =>
            canvas.calls
                .filter((call) => call.name === "fillRect" || call.name === "arc")
                .map((call) => call.args.slice(0, 2).join(","));
        const first = positions();
        canvas.calls.length = 0;
        clock.run(30);
        const later = positions();
        // A long run with no drift: the last frame puts every star where the
        // first one did.
        expect(later.slice(-first.length / 2)).toEqual(first.slice(-first.length / 2));

        window.dispatchEvent(new Event("resize"));
        unmount();
        expect(clock.cancelled()).toBe(1);
        expect(page.cancelIdle).toHaveBeenCalledWith(7);
        expect(removed.mock.calls.map(([name]) => name)).toEqual(
            expect.arrayContaining(["resize", "load"])
        );
    });

    it("falls back to a short wait without requestIdleCallback", () => {
        vi.useFakeTimers();
        const canvas = fakeCanvas();
        const clock = frames();
        motion(false);
        vi.stubGlobal("requestIdleCallback", undefined);

        render(<StarField />);
        act(() => {
            vi.advanceTimersByTime(300);
        });
        clock.run(3);
        expect(canvas.count("fillRect") + canvas.count("arc")).toBeGreaterThan(0);
    });
});

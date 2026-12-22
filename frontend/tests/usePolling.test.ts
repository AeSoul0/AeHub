/**
 * @file frontend/tests/usePolling.test.ts
 * @description Progress requests must not overlap or update a stopped job.
 */
import { act, renderHook } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { useJobProgress, usePolling } from "@/lib/usePolling";

afterEach(() => {
    vi.useRealTimers();
});

it("allows only one outstanding read and uses the latest callbacks", async () => {
    vi.useFakeTimers();
    const first = Promise.withResolvers<string>();
    const read = vi.fn().mockReturnValueOnce(first.promise).mockResolvedValue("done");
    const initial = vi.fn();
    const latest = vi.fn();
    const { rerender } = renderHook((update) => usePolling(true, 500, read, update), {
        initialProps: initial,
    });
    await act(() => vi.advanceTimersByTimeAsync(1500));
    expect(read).toHaveBeenCalledTimes(1);
    rerender(latest);
    await act(async () => first.resolve("running"));
    expect(initial).not.toHaveBeenCalled();
    expect(latest).toHaveBeenCalledWith("running");
    await act(() => vi.advanceTimersByTimeAsync(500));
    expect(latest).toHaveBeenLastCalledWith("done");
});

it.each(["resolve", "reject"] as const)(
    "ignores a stale %s after cancellation and retry",
    async (settle) => {
        vi.useFakeTimers();
        const old = Promise.withResolvers<string>();
        const read = vi.fn().mockReturnValueOnce(old.promise).mockResolvedValue("new job");
        const update = vi.fn();
        const error = vi.fn();
        const { rerender } = renderHook(
            (running) => usePolling(running, 500, read, update, error),
            {
                initialProps: true,
            }
        );
        await act(() => vi.advanceTimersByTimeAsync(500));
        rerender(false);
        rerender(true);
        await act(async () => old[settle]("old job"));
        expect(update).not.toHaveBeenCalled();
        expect(error).not.toHaveBeenCalled();
        await act(() => vi.advanceTimersByTimeAsync(500));
        expect(update).toHaveBeenCalledWith("new job");
    }
);

it("keeps a late initial read from replacing a new job and reports completion once per attempt", () => {
    const finished = vi.fn();
    const { result } = renderHook(() => useJobProgress<{ state: string; id: number }>(finished));
    const first = { state: "running", id: 1 };
    const next = { state: "running", id: 2 };
    const done = { state: "done", id: 2 };
    act(() => {
        result.current.begin(next);
        result.current.restore(first);
    });
    expect(result.current.job).toEqual(next);
    act(() => {
        result.current.follow(done);
        result.current.follow(done);
        result.current.follow(next);
    });
    expect(result.current.job).toEqual(done);
    expect(finished).toHaveBeenCalledTimes(1);
    act(() => result.current.begin({ state: "done", id: 3 }));
    expect(finished).toHaveBeenCalledTimes(2);
});

it("does not apply an old cancellation to a new attempt", () => {
    const finished = vi.fn();
    const { result } = renderHook(() => useJobProgress<{ state: string }>(finished));
    act(() => result.current.begin({ state: "running" }));
    const first = result.current.follow;
    act(() => first({ state: "done" }));
    act(() => result.current.begin({ state: "running" }));
    act(() => first({ state: "cancelled" }));
    expect(result.current.job?.state).toBe("running");
    expect(finished).toHaveBeenCalledOnce();
});

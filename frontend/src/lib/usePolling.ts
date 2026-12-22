/**
 * @file frontend/src/lib/usePolling.ts
 * @description Follow background jobs without restarting the timer when callbacks change.
 */
"use client";

import { useCallback, useEffect, useRef, useState } from "react";

/** Async work can finish after the parent has supplied a new callback. */
export function useLatest<T>(value: T) {
    const ref = useRef(value);
    useEffect(() => {
        ref.current = value;
    }, [value]);
    return ref;
}

export function usePolling<T>(
    running: boolean,
    delay: number,
    read: () => Promise<T>,
    update: (next: T) => void,
    onError?: (error: unknown) => void
) {
    const latest = useLatest({ read, update, onError });
    useEffect(() => {
        if (!running) return;
        let active = true;
        let pending = false;
        const timer = setInterval(async () => {
            if (pending) return;
            pending = true;
            try {
                const next = await latest.current.read();
                if (active) latest.current.update(next);
            } catch (error) {
                if (active) latest.current.onError?.(error);
            } finally {
                pending = false;
            }
        }, delay);
        return () => {
            active = false;
            clearInterval(timer);
        };
    }, [running, delay, latest]);
}

/** A start, poll or cancellation can deliver the final result. Notify the parent only once. */
export function useJobProgress<T extends { state: string }>(onFinished: (job: T) => void) {
    const [job, setJob] = useState<T | null>(null);
    const finished = useLatest(onFinished);
    const [attempt, setAttempt] = useState(0);
    const active = useRef(0);

    const apply = useCallback(
        (next: T) => {
            setJob(next);
            if (next.state !== "running") {
                active.current++;
                finished.current(next);
            }
        },
        [finished]
    );

    const begin = useCallback(
        (next: T) => {
            setAttempt(++active.current);
            apply(next);
        },
        [apply]
    );

    // Each pending DELETE keeps its own callback, even after a retry.
    const follow = useCallback(
        (next: T) => {
            if (attempt === active.current) apply(next);
        },
        [apply, attempt]
    );

    // An initial GET may finish after the user has already started another job.
    const restore = useCallback((initial: T) => {
        if (initial.state === "running" && active.current === 0)
            setJob((current) => current ?? initial);
    }, []);

    return { job, begin, follow, restore, dismiss: () => setJob(null) };
}

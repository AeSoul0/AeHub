/**
 * @file frontend/src/lib/useClock.ts
 * @description Clock shared by live runs on the dashboard and in the Nucleo.
 */
"use client";

import { useEffect, useState } from "react";

/** Re-render once a second while a run's clock is running. */
export function useClock(ticking: boolean) {
    const [now, setNow] = useState(() => Date.now());
    useEffect(() => {
        if (!ticking) {
            return;
        }
        const timer = setInterval(() => setNow(Date.now()), 1000);
        return () => clearInterval(timer);
    }, [ticking]);
    return [now, setNow] as const;
}

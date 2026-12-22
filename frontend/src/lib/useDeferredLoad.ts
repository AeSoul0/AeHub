/**
 * @file frontend/src/lib/useDeferredLoad.ts
 * @description Start a stable loader after mount and cancel pending work on dependency changes.
 */
"use client";

import { useEffect } from "react";

export function useDeferredLoad(load: () => unknown, refreshKey?: string | number) {
    useEffect(() => {
        const first = setTimeout(() => void load(), 0);
        return () => clearTimeout(first);
    }, [load, refreshKey]);
}

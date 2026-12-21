/**
 * @file frontend/src/lib/api/useJsonView.ts
 * @description Read one JSON resource and keep its last good value on a failed refresh.
 */
"use client";

import { useCallback, useState } from "react";

import { getJson } from "@/lib/api/client";
import { errorMessage } from "@/lib/errors";
import { useDeferredLoad } from "@/lib/useDeferredLoad";

export function useJsonView<T>(path: string, refreshKey?: string | number) {
    const [view, setView] = useState<T | null>(null);
    const [error, setError] = useState<string | null>(null);

    // Sign-in reconciliation needs the response from this request, not the last render.
    const refresh = useCallback(async () => {
        try {
            const next = await getJson<T>(path);
            setView(next);
            setError(null);
            return next;
        } catch (err) {
            setError(errorMessage(err));
            return null;
        }
    }, [path]);

    useDeferredLoad(refresh, refreshKey);
    return { view, setView, error, setError, refresh };
}

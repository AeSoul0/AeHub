/**
 * @file frontend/src/lib/signInReturn.ts
 * @description Coming back from a sign-in page (ChatGPT, Google, an MCP server).
 *
 * In a browser the sign-in page replaces this one and sends it back with the
 * outcome in the address. In the desktop app it opens in the system browser
 * instead (ADR-020: the app's window shows only ÆHub), so this page stays
 * where it was: once a sign-in has left, every time the window gets the focus
 * back the caller reads the state again.
 */

import { useCallback, useLayoutEffect, useRef, useState } from "react";
import { errorMessage } from "@/lib/errors";
import { useDeferredLoad } from "@/lib/useDeferredLoad";

export function useSignInReturn(onReturn: () => void): () => void {
    const away = useRef(false);

    useLayoutEffect(() => {
        const back = () => {
            if (away.current) {
                onReturn();
            }
        };
        window.addEventListener("focus", back);
        return () => window.removeEventListener("focus", back);
    }, [onReturn]);

    return useCallback(() => {
        away.current = true;
    }, []);
}

interface AccountActions {
    provider: "chatgpt" | "google";
    failed: string;
    load: () => Promise<void>;
    onReturn: (result: string) => string;
    signIn: (origin: string) => Promise<{ url: string }>;
    signOut: () => Promise<string>;
}

/** Keep the redirect, desktop focus and two-click disconnect lifecycle together. */
export function useAccountActions({
    provider,
    failed,
    load,
    onReturn,
    signIn,
    signOut,
}: AccountActions) {
    const [note, setNote] = useState("");
    const [busy, setBusy] = useState(false);
    const [confirm, setConfirm] = useState(false);
    const report = useCallback(
        (error: unknown) => setNote(`${failed} ${errorMessage(error)}`),
        [failed]
    );
    const reload = useCallback(() => {
        setBusy(false);
        void load().catch(report);
    }, [load, report]);
    const signInLeft = useSignInReturn(reload);

    useDeferredLoad(
        useCallback(() => {
            const url = new URL(window.location.href);
            const result = url.searchParams.get(provider);
            if (result) {
                setNote(onReturn(result));
                url.searchParams.delete(provider);
                window.history.replaceState(null, "", url.toString());
            }
            void load().catch(report);
        }, [load, onReturn, provider, report])
    );

    const connect = async () => {
        setBusy(true);
        try {
            const { url } = await signIn(window.location.origin);
            signInLeft();
            window.location.assign(url);
        } catch (error) {
            report(error);
            setBusy(false);
        }
    };

    const disconnect = async () => {
        if (!confirm) {
            setConfirm(true);
            return;
        }
        setBusy(true);
        try {
            setNote(await signOut());
        } catch (error) {
            report(error);
        } finally {
            setConfirm(false);
            reload();
        }
    };

    return { note, busy, confirm, connect, disconnect };
}

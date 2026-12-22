/**
 * @file frontend/src/components/control-plane/AuthGate.tsx
 * @description Session check and login form for the Control Plane (M11).
 *
 * GET /api/auth/verify tells whether the HttpOnly session cookie is valid.
 * Without a session the pages would only show 401 errors, so the gate asks
 * for the access key (AEHUB_SECRET_KEY) and logs in with POST /api/auth/login.
 * The token never reaches page scripts: it lives in the cookie.
 *
 * The check is shared by the tab (lib/session.ts): once a session was seen
 * valid, the next pages open at once and check it again in the background,
 * and the first check gives up after a few seconds with a message and Retry
 * instead of waiting for ever on a busy engine.
 */
"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";

import Button from "@/components/ui/Button";
import { Field } from "@/components/ui/Field";
import { ApiError, postJson } from "@/lib/api/client";
import { catalog, refreshInterface, useText } from "@/lib/i18n";
import {
    SESSION_CHECK_TIMEOUT_MS,
    checkSession,
    rememberSession,
    sessionKnown,
} from "@/lib/session";

import common from "./control.module.css";
import styles from "./shell.module.css";
import { errorMessage } from "@/lib/errors";

const TEXT = catalog("AuthGate.TEXT", {
    en: {
        wrongKey: "Wrong access key.",
        tooMany: "Too many attempts: wait a few minutes.",
        signIn: "Sign in",
        accessKey: "Access key",
        signingIn: "Signing in…",
        checking: "Checking the session…",
        unreachable: "The backend is not reachable.",
        timeout: (seconds: number) =>
            `ÆHub did not answer within ${seconds} seconds: it may still be busy starting a model.`,
        retry: "Retry",
    },
    it: {
        wrongKey: "Chiave di accesso sbagliata.",
        tooMany: "Troppi tentativi: aspetta qualche minuto.",
        signIn: "Entra",
        accessKey: "Chiave di accesso",
        signingIn: "Accesso in corso…",
        checking: "Controllo la sessione…",
        unreachable: "Il backend non risponde.",
        timeout: (seconds: number) =>
            `ÆHub non ha risposto entro ${seconds} secondi: forse sta ancora avviando un modello.`,
        retry: "Riprova",
    },
});

type SessionState = "checking" | "signed-in" | "signed-out" | "unreachable" | "timeout";

export function LoginForm({ onSignedIn }: { onSignedIn: () => void }) {
    const t = useText(TEXT);
    const [key, setKey] = useState("");
    const [error, setError] = useState<string | null>(null);
    const [busy, setBusy] = useState(false);

    const submit = async (event: React.FormEvent) => {
        event.preventDefault();
        setBusy(true);
        setError(null);

        try {
            await postJson("/api/auth/login", { key });
            setKey("");
            rememberSession();
            refreshInterface();
            onSignedIn();
        } catch (err) {
            if (err instanceof ApiError && err.status === 401) {
                setError(t.wrongKey);
            } else if (err instanceof ApiError && err.status === 429) {
                // The backend says how long the key is blocked (Z5, ADR-055).
                setError(err.message.startsWith("HTTP ") ? t.tooMany : err.message);
            } else {
                setError(errorMessage(err));
            }
        } finally {
            setBusy(false);
        }
    };

    return (
        <main className={styles.gate}>
            <form
                onSubmit={submit}
                className={`surface rise ${styles.gateCard}`}
                aria-label={t.signIn}
            >
                <h1 className={styles.mark}>
                    ÆHUB<small>CONTROL PLANE</small>
                </h1>
                <Field htmlFor="access-key">
                    {t.accessKey}
                    <input
                        id="access-key"
                        type="password"
                        autoComplete="current-password"
                        value={key}
                        onChange={(event) => setKey(event.target.value)}
                        required
                    />
                </Field>
                {error && (
                    <p role="alert" className={common.error}>
                        {error}
                    </p>
                )}
                <Button
                    type="submit"
                    disabled={busy || key.length === 0}
                    className={styles.gateButton}
                >
                    {busy ? t.signingIn : t.signIn}
                </Button>
            </form>
        </main>
    );
}

export default function AuthGate({ children }: { children: React.ReactNode }) {
    const t = useText(TEXT);
    // A session this tab already saw valid: the page opens at once.
    const [state, setState] = useState<SessionState>(() =>
        sessionKnown() ? "signed-in" : "checking"
    );
    const mounted = useRef(true);

    const check = useCallback(async () => {
        const known = sessionKnown();
        if (!known) {
            setState("checking");
        }
        const outcome = await checkSession();
        if (!mounted.current) {
            return;
        }
        if (known && outcome !== "signed-out") {
            // Checked again in the background: only an expired session changes the page.
            setState("signed-in");
            return;
        }
        setState(outcome);
    }, []);

    useEffect(() => {
        mounted.current = true;
        const first = setTimeout(check, 0);
        return () => {
            mounted.current = false;
            clearTimeout(first);
        };
    }, [check]);

    if (state === "checking") {
        return (
            <main className={styles.gate}>
                <p className={common.muted} role="status">
                    {t.checking}
                </p>
            </main>
        );
    }

    if (state === "unreachable" || state === "timeout") {
        return (
            <main className={styles.gate}>
                <div className={`surface rise ${styles.gateCard}`}>
                    <p role="alert" className={common.error}>
                        {state === "timeout"
                            ? t.timeout(Math.round(SESSION_CHECK_TIMEOUT_MS / 1000))
                            : t.unreachable}
                    </p>
                    <Button onClick={check}>{t.retry}</Button>
                </div>
            </main>
        );
    }

    if (state === "signed-out") {
        return <LoginForm onSignedIn={check} />;
    }

    return <>{children}</>;
}

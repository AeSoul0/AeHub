/**
 * @file frontend/src/components/control-plane/system/Logs.tsx
 * @description The backend warnings and errors since the last start, newest
 * first, on the SISTEMA page.
 */
"use client";

import { useCallback, useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import { getJson } from "@/lib/api/client";
import type { Schemas } from "@/lib/api/types";
import { type LogEntry } from "@/lib/api/system";
import { useLanguage } from "@/lib/i18n";
import { localTime } from "@/lib/nucleo/runMeters";

import { TEXT, message } from "./systemText";
import { useDeferredLoad } from "@/lib/useDeferredLoad";

export function Logs() {
    const lang = useLanguage();
    const t = TEXT[lang];
    const [logs, setLogs] = useState<LogEntry[] | null>(null);
    const [error, setError] = useState<string | null>(null);

    const load = useCallback(async () => {
        try {
            setLogs((await getJson<Schemas["Logs"]>("/api/system/logs")).logs);
            setError(null);
        } catch (err) {
            setError(message(err));
        }
    }, []);

    useDeferredLoad(load);

    return (
        <Card>
            <div className={styles.row}>
                <p className={styles.muted}>{t.logsHelp}</p>
                <Button variant="link" onClick={() => void load()}>
                    {t.refresh}
                </Button>
            </div>
            {error && <p className={styles.error}>{error}</p>}
            {logs && logs.length === 0 && <p className={styles.muted}>{t.noLogs}</p>}
            {logs && logs.length > 0 && (
                <ul className={styles.lines} aria-label={t.logs}>
                    {logs.map((entry, index) => (
                        <li
                            key={`${entry.at}-${index}`}
                            className={entry.level === "warning" ? styles.warn : styles.error}
                        >
                            <span className={styles.mono}>
                                {localTime(entry.at, lang)} · {entry.logger}
                            </span>{" "}
                            {entry.message}
                        </li>
                    ))}
                </ul>
            )}
        </Card>
    );
}

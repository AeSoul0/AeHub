/**
 * @file frontend/src/components/control-plane/system/Recorder.tsx
 * @description The flight recorder on the SISTEMA page: search the recorded
 * engine events by text, type and run, and export them as JSONL.
 */
"use client";

import React, { useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import DataTable from "@/components/control-plane/DataTable";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import { Field } from "@/components/ui/Field";
import { fetchApi, getJson } from "@/lib/api/client";
import {
    bytesText,
    eventTime,
    recorderQuery,
    type RecorderFilters,
    type RecorderResult,
} from "@/lib/api/system";
import { useLanguage } from "@/lib/i18n";
import { describe } from "@/lib/nucleo/engineLog";

import { TEXT, message } from "./systemText";

export function Recorder() {
    const lang = useLanguage();
    const t = TEXT[lang];
    const [filters, setFilters] = useState<RecorderFilters>({ q: "", event_type: "", run_id: "" });
    const [result, setResult] = useState<RecorderResult | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [busy, setBusy] = useState(false);

    const search = async (event?: React.FormEvent) => {
        event?.preventDefault();
        setBusy(true);
        setError(null);
        try {
            setResult(await getJson<RecorderResult>(`/api/system/events${recorderQuery(filters)}`));
        } catch (err) {
            setError(message(err));
        } finally {
            setBusy(false);
        }
    };

    const exportFile = async () => {
        setError(null);
        try {
            const response = await fetchApi(`/api/system/events/export${recorderQuery(filters)}`);
            if (!response.ok) {
                throw new Error(`HTTP ${response.status}`);
            }
            const disposition = response.headers.get("Content-Disposition") ?? "";
            const name =
                /filename="([^"]+)"/.exec(disposition)?.[1] ?? "aehub-flight-recorder.jsonl";
            const url = URL.createObjectURL(await response.blob());
            const link = document.createElement("a");
            link.href = url;
            link.download = name;
            link.click();
            URL.revokeObjectURL(url);
        } catch (err) {
            setError(`${t.exportFailed} ${message(err)}`);
        }
    };

    return (
        <Card>
            <form
                className={styles.filters}
                onSubmit={(event) => void search(event)}
                aria-label={t.searchRecorder}
            >
                <Field>
                    {t.text}
                    <input
                        value={filters.q}
                        onChange={(event) => setFilters({ ...filters, q: event.target.value })}
                    />
                </Field>
                <Field>
                    {t.eventType}
                    <input
                        placeholder="tool, checker.rejected…"
                        value={filters.event_type}
                        onChange={(event) =>
                            setFilters({ ...filters, event_type: event.target.value })
                        }
                    />
                </Field>
                <Field>
                    {t.run}
                    <input
                        value={filters.run_id}
                        onChange={(event) => setFilters({ ...filters, run_id: event.target.value })}
                    />
                </Field>
                <div className={styles.row}>
                    <Button type="submit" disabled={busy}>
                        {t.search}
                    </Button>
                    <Button variant="link" onClick={() => void exportFile()}>
                        {t.export}
                    </Button>
                </div>
            </form>
            {error && <p className={styles.error}>{error}</p>}
            {result && (
                <>
                    <p className={styles.muted}>
                        {t.found(result.matched)}
                        {result.truncated ? t.newest(result.events.length) : ""}
                        {t.fileOf(bytesText(result.file_bytes, lang))}
                    </p>
                    {result.events.length > 0 && (
                        <DataTable label={t.foundEvents} headings={[t.time, t.event, t.detail]}>
                            <tbody>
                                {result.events.map((event, index) => (
                                    <tr key={`${event.run_id}-${event.timestamp}-${index}`}>
                                        <td className={styles.mono}>
                                            {eventTime(event.timestamp)}
                                        </td>
                                        <td className={styles.mono}>{event.event_type}</td>
                                        <td>{describe(event, lang).detail}</td>
                                    </tr>
                                ))}
                            </tbody>
                        </DataTable>
                    )}
                </>
            )}
        </Card>
    );
}

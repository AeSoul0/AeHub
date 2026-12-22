/**
 * @file frontend/src/components/control-plane/documents/IndexProgress.tsx
 * @description Indexing in the background on the DOCUMENTI page (Z7,
 * ADR-069): the button starts it, a bar shows the files examined out of the
 * total and the file being read, and it can be stopped. The page can be
 * left and opened again: the progress is read from the backend.
 */
"use client";

import { useEffect } from "react";

import styles from "@/components/control-plane/control.module.css";
import { TEXT } from "@/components/control-plane/documents/documentsText";
import Button from "@/components/ui/Button";
import { deleteJson, getJson, postJson } from "@/lib/api/client";
import type { SyncReport } from "@/lib/api/memory";
import type { Schemas } from "@/lib/api/types";
import { useLanguage } from "@/lib/i18n";
import { useJobProgress, useLatest, usePolling } from "@/lib/usePolling";

type Progress = Schemas["IndexProgress"];

const POLL_MS = 1000;

export default function IndexProgress({
    disabled,
    onFinished,
    onError,
}: {
    disabled: boolean;
    onFinished: (report: SyncReport | null, state: Progress["state"]) => void;
    onError: (err: unknown) => void;
}) {
    const t = TEXT[useLanguage()];
    const {
        job: progress,
        begin,
        follow,
        restore,
    } = useJobProgress<Progress>((next) => onFinished(next.report ?? null, next.state));
    const failed = useLatest(onError);
    const running = progress?.state === "running";

    // A job started earlier (another tab, the agent) shows when the page opens.
    useEffect(() => {
        let gone = false;
        getJson<Progress>("/api/documents/index")
            .then((next) => !gone && restore(next))
            .catch(() => undefined);
        return () => {
            gone = true;
        };
    }, [restore]);

    usePolling(running, POLL_MS, () => getJson<Progress>("/api/documents/index"), follow, onError);

    const start = async () => {
        try {
            begin(await postJson<Progress>("/api/documents/index", {}));
        } catch (err) {
            failed.current(err);
        }
    };

    const stop = async () => {
        try {
            follow(await deleteJson<Progress>("/api/documents/index"));
        } catch (err) {
            failed.current(err);
        }
    };

    const total = progress?.total ?? 0;
    const done = progress?.done ?? 0;
    return (
        <>
            {running ? (
                <Button variant="danger" onClick={stop}>
                    {t.stopIndexing}
                </Button>
            ) : (
                <Button variant="go" disabled={disabled} onClick={start}>
                    {t.syncNow}
                </Button>
            )}
            {running && (
                <div className={styles.help} aria-live="polite">
                    <progress
                        value={done}
                        max={Math.max(total, 1)}
                        aria-label={t.indexing(done, total)}
                    />{" "}
                    {t.indexing(done, total)}
                    {progress?.current && (
                        <span className={styles.mono}> · {progress.current}</span>
                    )}
                </div>
            )}
        </>
    );
}

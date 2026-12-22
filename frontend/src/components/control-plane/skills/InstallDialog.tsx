/**
 * @file frontend/src/components/control-plane/skills/InstallDialog.tsx
 * @description The small install window of the skill browser (ADR-110):
 * what is installed, the progress in files and KB with the file being
 * read, the result (new, unchanged, not installed and why), Cancel while it
 * runs, Retry when it did not finish. It follows POST/GET/DELETE
 * /api/skill-hub/install, so it survives the page being opened again.
 */
"use client";

import { useCallback, useId, useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import progressStyles from "@/components/ui/progress.module.css";
import { HUB_TEXT } from "@/components/control-plane/skills/hubText";
import Button from "@/components/ui/Button";
import Dialog from "@/components/ui/Dialog";
import { deleteJson, getJson, postJson } from "@/lib/api/client";
import type { Schemas } from "@/lib/api/types";
import { useText } from "@/lib/i18n";
import { errorMessage } from "@/lib/errors";
import { useDeferredLoad } from "@/lib/useDeferredLoad";
import { useJobProgress, usePolling } from "@/lib/usePolling";

export type InstallJob = Schemas["InstallJob"];

const POLL_MS = 500;

export default function InstallDialog({
    repo,
    plugin,
    skills,
    onFinished,
    onClose,
}: {
    repo: string;
    plugin: string;
    /** How many skills the plugin brings, as the details said. */
    skills: number;
    onFinished: (job: InstallJob) => void;
    onClose: () => void;
}) {
    const t = useText(HUB_TEXT);
    const id = useId();
    const { job, begin, follow } = useJobProgress(onFinished);
    const [error, setError] = useState<string | null>(null);

    const start = useCallback(async () => {
        setError(null);
        try {
            begin(await postJson<InstallJob>("/api/skill-hub/install", { repo, plugin }));
        } catch (err) {
            setError(errorMessage(err));
        }
    }, [repo, plugin, begin]);

    useDeferredLoad(start);

    const running = job?.state === "running";
    usePolling(
        running,
        POLL_MS,
        () => getJson<InstallJob>("/api/skill-hub/install"),
        (next) => {
            setError(null);
            follow(next);
        },
        (err) => setError(errorMessage(err))
    );

    const cancel = async () => {
        try {
            const next = await deleteJson<InstallJob>("/api/skill-hub/install");
            setError(null);
            follow(next);
        } catch (err) {
            setError(errorMessage(err));
        }
    };

    const total = job?.total || skills;
    const ended = job !== null && !running;
    const again = error !== null || (ended && job.state !== "done");

    return (
        <Dialog aria-labelledby={`${id}-title`} onClose={running ? undefined : onClose}>
            <h2 id={`${id}-title`} className={styles.h2}>
                {t.dialogTitle(plugin)}
            </h2>
            <p className={styles.help}>{t.what(total, repo)}</p>
            <div aria-live="polite" className={styles.stack} style={{ gap: 6 }}>
                <span role="status">{job ? t.states[job.state] : t.states.running}</span>
                <progress
                    className={progressStyles.meter}
                    value={job?.done ?? 0}
                    max={Math.max(total, 1)}
                    aria-label={t.progress(job?.done ?? 0, total, job?.bytes ?? 0)}
                />
                <span className={styles.mono}>
                    {t.progress(job?.done ?? 0, total, job?.bytes ?? 0)}
                </span>
                {running && job?.current && (
                    <span className={styles.muted}>
                        {t.downloading} <span className={styles.mono}>{job.current}</span>
                    </span>
                )}
            </div>
            {ended && job.imported.length > 0 && <p>{t.imported(job.imported)}</p>}
            {ended && job.unchanged.length > 0 && (
                <p className={styles.muted}>{t.unchanged(job.unchanged)}</p>
            )}
            {ended && job.failed.length > 0 && (
                <div
                    role="list"
                    aria-label={t.failedTitle}
                    className={styles.stack}
                    style={{ gap: 4 }}
                >
                    {job.failed.map((item) => (
                        <div
                            key={item.path}
                            role="listitem"
                            className={styles.issue}
                            data-tone="warn"
                        >
                            <span className={styles.mono}>{item.path}</span>
                            <span>{item.reason}</span>
                        </div>
                    ))}
                </div>
            )}
            {(error || job?.error) && (
                <p className={styles.error} role="alert">
                    {error ?? job?.error}
                </p>
            )}
            <div className={styles.row}>
                {running ? (
                    <Button variant="danger" onClick={() => void cancel()}>
                        {t.cancel}
                    </Button>
                ) : (
                    <>
                        {again && <Button onClick={() => void start()}>{t.retry}</Button>}
                        <Button onClick={onClose} data-autofocus>
                            {t.close}
                        </Button>
                    </>
                )}
            </div>
        </Dialog>
    );
}

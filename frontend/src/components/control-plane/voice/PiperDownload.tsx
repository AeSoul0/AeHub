/**
 * @file frontend/src/components/control-plane/voice/PiperDownload.tsx
 * @description The download of a Piper voice (ADR-111): percent and MB, the
 * file being read, Cancel while it runs, Retry when it failed or was
 * cancelled. It follows GET /api/voice/piper/install, so it picks up a
 * download that was already running when the page opened.
 */
"use client";

import styles from "@/components/control-plane/control.module.css";
import lists from "@/components/control-plane/lists.module.css";
import Button from "@/components/ui/Button";
import { getJson } from "@/lib/api/client";
import type { Schemas } from "@/lib/api/types";
import { useLanguage } from "@/lib/i18n";
import { usePolling } from "@/lib/usePolling";

import progressStyles from "@/components/ui/progress.module.css";
import { megabytes, PIPER_TEXT } from "./piperText";

export type DownloadJob = Schemas["PiperDownload"];

const POLL_MS = 500;

export default function PiperDownload({
    job,
    onJob,
    onCancel,
    onRetry,
    onDismiss,
}: {
    job: DownloadJob;
    onJob: (job: DownloadJob) => void;
    onCancel: () => void;
    onRetry: (voice: string) => void;
    onDismiss: () => void;
}) {
    const lang = useLanguage();
    const t = PIPER_TEXT[lang];
    const running = job.state === "running";
    usePolling(running, POLL_MS, () => getJson<DownloadJob>("/api/voice/piper/install"), onJob);

    const total = Math.max(job.total, 1);
    const percent = Math.min(100, Math.floor((job.done / total) * 100));
    const progress = t.progress(percent, megabytes(job.done, lang), megabytes(job.total, lang));
    const again = job.state === "failed" || job.state === "cancelled";

    return (
        <div className={lists.memory} aria-live="polite">
            <strong>{t.downloading(job.voice ?? "")}</strong>
            <span role="status">{t.states[job.state] ?? job.state}</span>
            <progress
                className={progressStyles.meter}
                value={job.done}
                max={total}
                aria-label={progress}
            />
            <span className={styles.mono}>{progress}</span>
            {running && job.current && (
                <span className={styles.muted}>
                    {t.file} <span className={styles.mono}>{job.current}</span>
                </span>
            )}
            {job.error && (
                <p className={styles.error} role="alert">
                    {job.error}
                </p>
            )}
            <div className={styles.row}>
                {running ? (
                    <Button variant="danger" onClick={onCancel}>
                        {t.cancel}
                    </Button>
                ) : (
                    <>
                        {again && job.voice && (
                            <Button onClick={() => onRetry(job.voice ?? "")}>{t.retry}</Button>
                        )}
                        <Button onClick={onDismiss}>{t.dismiss}</Button>
                    </>
                )}
            </div>
        </div>
    );
}

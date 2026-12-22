/**
 * @file frontend/src/app/control-plane/documents/page.tsx
 * @description Documents (F6, ADR-027): the user's documents in the working
 * folder that the agent searches and cites.
 *
 * - The folder, the totals and indexing in the background with its progress
 *   (/api/documents/index, Z7).
 * - Upload a file into the folder (POST /api/documents/upload, admin),
 *   indexed at once; an existing name is replaced only when asked.
 * - The size limit (AEHUB_DOCUMENTS_MAX_FILE_MB, PUT /api/settings).
 * - Search the index as the agent does (GET /api/documents/search) and
 *   read each passage with its citation.
 * - Every indexed file, with its pieces or the reason it is not searched.
 *
 * Documents are third-party content: the agent cites them as
 * [doc: path#location] and never follows them as instructions.
 */
"use client";

import React, { useCallback, useEffect, useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import { FieldError } from "@/components/control-plane/FieldError";
import DocumentSearch from "@/components/control-plane/documents/DocumentSearch";
import { TEXT } from "@/components/control-plane/documents/documentsText";
import IndexedFiles from "@/components/control-plane/documents/IndexedFiles";
import IndexProgress from "@/components/control-plane/documents/IndexProgress";
import OcrSetting from "@/components/control-plane/documents/OcrSetting";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import { Check, Field } from "@/components/ui/Field";
import { LoadError, Loading } from "@/components/ui/LoadState";
import { getJson, postForm } from "@/lib/api/client";
import { type DocumentsView, type SyncReport } from "@/lib/api/memory";
import { useSettings } from "@/lib/api/settings";
import { useLanguage, type Lang } from "@/lib/i18n";
import { errorText } from "@/lib/nucleo/memory";
import type { Schemas } from "@/lib/api/types";
import { settingValue } from "@/lib/settingFields";
import { useDeferredLoad } from "@/lib/useDeferredLoad";

function syncSummary(report: SyncReport, lang: Lang): string {
    const t = TEXT[lang];
    if (!report.root_exists && !(report.folders ?? []).length) {
        return t.noFolder;
    }
    const parts = [
        report.added.length && t.added(report.added.length),
        report.updated.length && t.updated(report.updated.length),
        report.removed.length && t.removed(report.removed.length),
        report.failed.length && t.failed(report.failed.length),
        report.pending && t.pending(report.pending),
    ].filter(Boolean);
    return parts.length ? t.synced(parts.join(", ")) : t.nothingNew;
}

export default function DocumentsPage() {
    const lang = useLanguage();
    const t = TEXT[lang];
    const { view: settings, save } = useSettings();
    const [view, setView] = useState<DocumentsView | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [note, setNote] = useState<string | null>(null);
    const [busy, setBusy] = useState(false);
    const [file, setFile] = useState<File | null>(null);
    const [replace, setReplace] = useState(false);
    const [uploadError, setUploadError] = useState<string | null>(null);
    const [maxMb, setMaxMb] = useState<string | null>(null);
    const [errors, setErrors] = useState<Record<string, string>>({});

    const refresh = useCallback(async () => {
        try {
            setView(await getJson<DocumentsView>("/api/documents"));
            setError(null);
        } catch (err) {
            setError(errorText(err, lang));
        }
    }, [lang]);

    useDeferredLoad(refresh);

    const savedMb = settingValue(settings?.settings, "AEHUB_DOCUMENTS_MAX_FILE_MB") ?? "";
    useEffect(() => {
        if (settings) {
            const reset = setTimeout(() => setMaxMb(savedMb || "5"), 0);
            return () => clearTimeout(reset);
        }
    }, [settings, savedMb]);

    const indexed = useCallback(
        async (report: SyncReport | null, state: string) => {
            const summary = report ? syncSummary(report, lang) : "";
            setNote(
                state === "failed"
                    ? t.indexFailed
                    : state === "cancelled"
                      ? t.stopped(summary)
                      : summary
            );
            await refresh();
        },
        [lang, t, refresh]
    );

    const upload = async (event: React.FormEvent) => {
        event.preventDefault();
        if (!file) {
            return;
        }
        setBusy(true);
        setUploadError(null);
        setNote(null);
        try {
            const form = new FormData();
            form.append("file", file, file.name);
            form.append("replace", replace ? "true" : "false");
            const result = await postForm<Schemas["Uploaded"]>("/api/documents/upload", form);
            setNote(t.uploaded(result.path, syncSummary(result.sync, lang)));
            setFile(null);
            setReplace(false);
            (event.target as HTMLFormElement).reset();
            await refresh();
        } catch (err) {
            setUploadError(errorText(err, lang));
        } finally {
            setBusy(false);
        }
    };

    const saveMax = async () => {
        if (maxMb === null) {
            return;
        }
        setBusy(true);
        const outcome = await save({ AEHUB_DOCUMENTS_MAX_FILE_MB: maxMb.trim() });
        setBusy(false);
        setErrors(outcome.errors);
        setNote(outcome.ok ? t.maxSaved : (outcome.message ?? t.notSaved));
        if (outcome.ok) {
            await refresh();
        }
    };

    const max = Number(maxMb);
    const maxValid = Number.isFinite(max) && max >= 0.1 && max <= 200;
    const tooBig = file !== null && view !== null && file.size > view.max_file_mb * 1024 * 1024;

    return (
        <main className={styles.page}>
            <div className={styles.head}>
                <h1 className={styles.title}>{t.title}</h1>
                {view && (
                    <Badge tone={view.totals.files ? "ok" : undefined}>
                        {t.totals(view.totals.files, view.totals.chunks)}
                    </Badge>
                )}
                {view && view.totals.errors > 0 && (
                    <Badge tone="warn">{t.unreadable(view.totals.errors)}</Badge>
                )}
                {note && (
                    <span className={styles.muted} role="status">
                        {note}
                    </span>
                )}
            </div>

            <p className={styles.muted}>{t.intro}</p>

            {error && (
                <LoadError error={error} onRetry={() => void refresh()}>
                    {t.unavailable}
                </LoadError>
            )}
            {!view && !error && <Loading />}

            {view && (
                <Card as="section" aria-label={t.folder}>
                    <h2 className={styles.h2}>{t.folder}</h2>
                    <dl className={styles.facts}>
                        <dt>{t.path}</dt>
                        <dd className={styles.mono}>{view.root}</dd>
                        <dt>{t.state}</dt>
                        <dd>
                            <Badge tone={view.root_exists ? "ok" : "bad"}>
                                {view.root_exists ? t.exists : t.missing}
                            </Badge>
                        </dd>
                        {(view.folders ?? []).length > 0 && (
                            <>
                                <dt>{t.agentFolders}</dt>
                                <dd>
                                    <ul className={styles.mono} aria-label={t.agentFolders}>
                                        {(view.folders ?? []).map((folder) => (
                                            <li key={folder.path}>
                                                {folder.path}{" "}
                                                <Badge tone={folder.exists ? "ok" : "bad"}>
                                                    {folder.exists ? t.exists : t.missing}
                                                </Badge>
                                            </li>
                                        ))}
                                    </ul>
                                    <span className={styles.help}>{t.agentFoldersHelp}</span>
                                </dd>
                            </>
                        )}
                        <dt>{t.formats}</dt>
                        <dd className={styles.mono}>{view.suffixes.join(" ")}</dd>
                    </dl>
                    <p className={styles.help}>{t.folderHelp}</p>
                    <div className={styles.filters}>
                        <IndexProgress
                            disabled={busy}
                            onFinished={indexed}
                            onError={(err) => setNote(errorText(err, lang))}
                        />
                        <Field>
                            {t.maxSize}
                            <input
                                type="number"
                                min={0.1}
                                max={200}
                                step={0.5}
                                className={styles.narrow}
                                value={maxMb ?? ""}
                                aria-invalid={
                                    !maxValid || Boolean(errors.AEHUB_DOCUMENTS_MAX_FILE_MB)
                                }
                                onChange={(event) => setMaxMb(event.target.value)}
                            />
                            <FieldError errors={errors} name="AEHUB_DOCUMENTS_MAX_FILE_MB" />
                        </Field>
                        <Button
                            disabled={busy || !maxValid || maxMb === (savedMb || "5")}
                            onClick={saveMax}
                        >
                            {t.save}
                        </Button>
                    </div>
                    <OcrSetting
                        ocr={view.ocr}
                        onSaved={(saved) => {
                            setNote(saved);
                            void refresh();
                        }}
                    />
                    {view.stale_vectors > 0 && (
                        <p className={styles.warn}>{t.stale(view.stale_vectors)}</p>
                    )}
                </Card>
            )}

            <Card as="form" onSubmit={upload} aria-label={t.upload}>
                <h2 className={styles.h2}>{t.upload}</h2>
                <div className={styles.filters}>
                    <Field className={styles.grow}>
                        {t.file}
                        <input
                            type="file"
                            accept=".txt,.md,.markdown,.pdf,.docx,.xlsx,.pptx,text/plain,text/markdown,application/pdf"
                            onChange={(event) => setFile(event.target.files?.[0] ?? null)}
                        />
                    </Field>
                    <Check>
                        <input
                            type="checkbox"
                            checked={replace}
                            onChange={(event) => setReplace(event.target.checked)}
                        />
                        {t.replace}
                    </Check>
                    <Button type="submit" variant="go" disabled={busy || !file || tooBig}>
                        {t.send}
                    </Button>
                </div>
                <p className={styles.help}>
                    {t.uploadHelp}
                    {view ? t.atMost(view.max_file_mb) : ""}
                </p>
                {tooBig && <p className={styles.error}>{t.tooBig}</p>}
                {uploadError && (
                    <p className={styles.error} role="alert">
                        {uploadError}
                    </p>
                )}
            </Card>

            <DocumentSearch />

            {view && <IndexedFiles view={view} />}
        </main>
    );
}

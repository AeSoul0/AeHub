/**
 * @file frontend/src/components/nucleo/DraftsPanel.tsx
 * @description The Nucleo's FILES tab (roadmap point 12, ADR-112): the
 * drafts Aurora made in this conversation, each with its preview, Save to
 * computer and Delete (asked in the app's own dialog).
 *
 * In the desktop app Save to computer asks the engine to copy the draft into
 * Downloads or a folder the agents may use (never over a file); in a browser
 * reaching a server, the browser downloads it. useDrafts reads the list again
 * whenever the conversation changes or gets a new line.
 */
"use client";

import { useCallback, useEffect, useState } from "react";

import ConfirmDialog from "@/components/ui/ConfirmDialog";
import { deleteJson, fetchApi, getJson, postJson } from "@/lib/api/client";
import type { Schemas } from "@/lib/api/types";
import { useLanguage } from "@/lib/i18n";
import { formatBytes } from "@/lib/nucleo/voice";
import { errorMessage } from "@/lib/errors";
import { useDeferredLoad } from "@/lib/useDeferredLoad";

import DraftPreview, { draftScope } from "./DraftPreview";
import styles from "./drafts.module.css";
import stream from "./stream.module.css";
import { DRAFTS_TEXT } from "./draftsText";
import Select from "@/components/ui/Select";

type DraftList = Schemas["DraftList"];
type Draft = Schemas["DraftView"];

/** The drafts of the conversation, read again on each new line of it. */
export function useDrafts(conversation: string, version: number) {
    const [found, setFound] = useState<DraftList | null>(null);
    const [error, setError] = useState<string | null>(null);

    const reload = useCallback(async () => {
        try {
            const id = draftScope(conversation);
            setFound(await getJson<DraftList>(`/api/conversations/${id}/drafts`));
            setError(null);
        } catch (failure) {
            setError(errorMessage(failure));
        }
    }, [conversation]);

    useDeferredLoad(reload, version);

    return { found, error, reload };
}

export default function DraftsPanel({
    conversation,
    found,
    error,
    reload,
}: {
    conversation: string;
    found: DraftList | null;
    error: string | null;
    reload: () => Promise<void>;
}) {
    const lang = useLanguage();
    const t = DRAFTS_TEXT[lang];
    const [desktop, setDesktop] = useState(false);
    const [open, setOpen] = useState<string | null>(null);
    const [folder, setFolder] = useState("");
    const [notes, setNotes] = useState<Record<string, string>>({});
    const [removing, setRemoving] = useState<Draft | null>(null);
    const [status, setStatus] = useState<string | null>(null);

    useEffect(() => {
        let active = true;
        getJson<Schemas["DesktopStatus"]>("/api/desktop")
            .then((status) => active && setDesktop(Boolean(status.desktop)))
            .catch(() => undefined);
        return () => {
            active = false;
        };
    }, []);

    const note = (name: string, text: string) => setNotes((all) => ({ ...all, [name]: text }));

    const save = async (draft: Draft) => {
        const id = draftScope(conversation);
        const name = encodeURIComponent(draft.name);
        try {
            if (desktop) {
                const saved = await postJson<Schemas["SavedDraft"]>(
                    `/api/conversations/${id}/drafts/${name}/save`,
                    folder ? { folder } : {}
                );
                note(draft.name, t.saved(saved.path));
                return;
            }
            const response = await fetchApi(`/api/conversations/${id}/drafts/${name}`);
            if (!response.ok) {
                throw new Error(`HTTP ${response.status}`);
            }
            const url = URL.createObjectURL(await response.blob());
            const link = document.createElement("a");
            link.href = url;
            link.download = draft.name;
            link.click();
            URL.revokeObjectURL(url);
            note(draft.name, t.downloaded(draft.name));
        } catch (failure) {
            note(draft.name, `${t.notSaved} ${errorMessage(failure)}`);
        }
    };

    const remove = async (draft: Draft) => {
        setRemoving(null);
        const id = draftScope(conversation);
        try {
            await deleteJson(`/api/conversations/${id}/drafts/${encodeURIComponent(draft.name)}`);
            note(draft.name, "");
            setStatus(t.removed(draft.name));
            await reload();
        } catch (failure) {
            note(draft.name, `${errorMessage(failure)}`);
        }
    };

    const drafts = Array.isArray(found?.drafts) ? found.drafts : [];
    return (
        <div className={styles.panel}>
            <p className={styles.help}>{t.help}</p>
            {error && (
                <p className={styles.error} role="alert">
                    {t.failed} {error}
                </p>
            )}
            {desktop && found && (found.folders?.length ?? 0) > 0 && (
                <label className={`${styles.actions} ${styles.note}`}>
                    {t.saveIn}
                    <Select value={folder} onChange={(event) => setFolder(event.target.value)}>
                        <option value="">{t.downloads(found.downloads)}</option>
                        {found.folders.map((path) => (
                            <option key={path} value={path}>
                                {path}
                            </option>
                        ))}
                    </Select>
                </label>
            )}
            {status && (
                <p className={styles.note} role="status">
                    {status}
                </p>
            )}
            <ul className={stream.panelList} aria-label={t.list}>
                {found === null && !error ? (
                    <li className={styles.note}>{t.loading}</li>
                ) : drafts.length === 0 && !error ? (
                    <li className={styles.note}>{t.none}</li>
                ) : (
                    drafts.map((draft) => (
                        <li key={draft.name} className={styles.card}>
                            <span className={styles.name}>{draft.name}</span>
                            <span className={styles.meta}>
                                {t.kinds[draft.kind] ?? draft.kind} ·{" "}
                                {formatBytes(draft.size, lang)}
                            </span>
                            <div className={styles.actions}>
                                <button
                                    type="button"
                                    aria-expanded={open === draft.name}
                                    onClick={() => setOpen(open === draft.name ? null : draft.name)}
                                >
                                    {open === draft.name ? t.hide : t.preview}
                                </button>
                                <button
                                    type="button"
                                    aria-label={t.saveLabel(draft.name)}
                                    onClick={() => void save(draft)}
                                >
                                    {t.save}
                                </button>
                                <button
                                    type="button"
                                    className={styles.danger}
                                    aria-label={t.removeLabel(draft.name)}
                                    onClick={() => setRemoving(draft)}
                                >
                                    {t.remove}
                                </button>
                            </div>
                            {open === draft.name && (
                                <DraftPreview
                                    conversation={conversation}
                                    name={draft.name}
                                    kind={draft.kind}
                                />
                            )}
                            {notes[draft.name] && (
                                <p className={styles.note} role="status">
                                    {notes[draft.name]}
                                </p>
                            )}
                        </li>
                    ))
                )}
            </ul>
            {removing && (
                <ConfirmDialog
                    title={t.removeTitle(removing.name)}
                    confirm={t.remove}
                    tone="danger"
                    onConfirm={() => void remove(removing)}
                    onCancel={() => setRemoving(null)}
                >
                    <p>{t.removeBody}</p>
                </ConfirmDialog>
            )}
        </div>
    );
}

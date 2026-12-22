/**
 * @file frontend/src/components/nucleo/FolderBrowser.tsx
 * @description The folders view of the Nucleo's attachment popup: the
 * allowed folders, then their sub-folders and the files a command can attach
 * (GET /api/documents/browse), without the system's file dialog.
 */
"use client";

import { useEffect, useState } from "react";

import { getJson } from "@/lib/api/client";
import { formatSize, type BrowseView } from "@/lib/api/memory";
import { useText } from "@/lib/i18n";
import type { DiskAttachment } from "@/lib/nucleo/attachments";

import styles from "./attachments.module.css";
import { TEXT } from "./nucleoText";

interface Props {
    selected: ReadonlySet<string>;
    onSelect: (file: DiskAttachment) => void;
}

export default function FolderBrowser({ selected, onSelect }: Props) {
    const t = useText(TEXT);
    // "" is the list of the allowed folders.
    const [path, setPath] = useState("");
    const [view, setView] = useState<{ path: string; folder: BrowseView | null }>();

    useEffect(() => {
        const request = new AbortController();
        getJson<BrowseView>("/api/documents/browse", { params: { path }, signal: request.signal })
            .then((folder) => {
                if (!request.signal.aborted) setView({ path, folder });
            })
            .catch(() => {
                if (!request.signal.aborted) setView({ path, folder: null });
            });
        return () => request.abort();
    }, [path]);

    const current = view?.path === path ? view : undefined;
    const folder = current?.folder;
    const title = folder?.path ?? t.allowedFolders;

    return (
        <div className={styles.folders}>
            <div className={styles.crumb}>
                <button
                    type="button"
                    aria-label={t.folderUp}
                    title={t.folderUp}
                    disabled={!path}
                    onClick={() => setPath(folder?.parent ?? "")}
                >
                    <svg viewBox="0 0 24 24" aria-hidden="true">
                        <path d="M15 6l-6 6 6 6" />
                    </svg>
                </button>
                <span title={title}>{title}</span>
            </div>
            {!current ? (
                <p role="status">{t.loadingFolder}</p>
            ) : !folder ? (
                <p role="status">{t.folderFailed}</p>
            ) : folder.folders.length + folder.files.length === 0 ? (
                <p role="status">{t.emptyFolder}</p>
            ) : (
                <ul aria-label={title}>
                    {folder.folders.map((entry) => (
                        <li key={entry.path}>
                            <button
                                type="button"
                                title={entry.path}
                                onClick={() => setPath(entry.path)}
                            >
                                <span>
                                    <svg viewBox="0 0 24 24" aria-hidden="true">
                                        <path d="M3 7h6l2 2h10v10H3z" />
                                    </svg>
                                    {entry.name}
                                </span>
                            </button>
                        </li>
                    ))}
                    {folder.files.map((entry) => (
                        <li key={entry.path}>
                            <button
                                type="button"
                                title={entry.path}
                                disabled={selected.has(entry.path)}
                                onClick={() =>
                                    onSelect({
                                        path: entry.path,
                                        size: entry.size ?? 0,
                                        disk: true,
                                    })
                                }
                            >
                                <span>{entry.name}</span>
                                <small>{formatSize(entry.size ?? 0)}</small>
                            </button>
                        </li>
                    ))}
                </ul>
            )}
            {folder?.truncated && <p>{t.folderTruncated}</p>}
        </div>
    );
}

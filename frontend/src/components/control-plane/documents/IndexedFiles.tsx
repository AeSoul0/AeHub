/**
 * @file frontend/src/components/control-plane/documents/IndexedFiles.tsx
 * @description The indexed files on the DOCUMENTI page: each with its size,
 * its pieces, whether it can be searched or why not, and when it was indexed.
 */
"use client";

import styles from "@/components/control-plane/control.module.css";
import DataTable from "@/components/control-plane/DataTable";
import { TEXT } from "@/components/control-plane/documents/documentsText";
import Badge from "@/components/ui/Badge";
import { formatSize, type DocumentsView } from "@/lib/api/memory";
import { localeOf, useLanguage } from "@/lib/i18n";
import { formatTime } from "@/lib/time";

export default function IndexedFiles({ view }: { view: DocumentsView }) {
    const lang = useLanguage();
    const t = TEXT[lang];
    return (
        <section className={styles.section} aria-label={t.indexed}>
            <h2 className={styles.h2}>
                {t.indexed} <span>{view.files.length}</span>
            </h2>
            {view.files.length ? (
                <DataTable headings={[t.file, t.size, t.pieces, t.state, t.indexedAt]}>
                    <tbody>
                        {view.files.map((entry) => (
                            <tr key={entry.path}>
                                <td className={`${styles.mono} ${styles.task}`}>{entry.path}</td>
                                <td className={styles.num}>{formatSize(entry.size)}</td>
                                <td className={styles.num}>{entry.chunks}</td>
                                <td className={styles.outcome}>
                                    {entry.error ? (
                                        <span className={styles.error}>{entry.error}</span>
                                    ) : (
                                        <Badge tone="ok">{t.searchable}</Badge>
                                    )}
                                </td>
                                <td className={styles.num}>
                                    {formatTime(entry.indexed_at, localeOf(lang))}
                                </td>
                            </tr>
                        ))}
                    </tbody>
                </DataTable>
            ) : (
                <p className={styles.muted}>{t.noFiles}</p>
            )}
        </section>
    );
}

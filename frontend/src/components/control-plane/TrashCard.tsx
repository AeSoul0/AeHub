/**
 * @file frontend/src/components/control-plane/TrashCard.tsx
 * @description ÆHub's trash on the STRUMENTI page (N5): what delete_path
 * removed, restorable for AEHUB_TRASH_DAYS days. Restore puts an item back
 * where it was (never over a file that is there now); the owner can also
 * remove one for good or empty the trash.
 */
"use client";

import { useCallback, useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import { deleteJson, getJson, postJson } from "@/lib/api/client";
import { formatSize } from "@/lib/api/memory";
import type { Schemas } from "@/lib/api/types";
import { catalog, useLanguage } from "@/lib/i18n";
import { timeOf } from "@/lib/time";
import { errorMessage } from "@/lib/errors";
import { useDeferredLoad } from "@/lib/useDeferredLoad";

export type TrashItem = Schemas["TrashItem"];

const TEXT = catalog("TrashCard.TEXT", {
    en: {
        title: "Trash",
        help: (days: number) =>
            `What the agents delete comes here, out of their reach, and stays for ${days} days. Deleting by voice needs "yes, delete".`,
        empty: "The trash is empty.",
        restore: "Restore",
        remove: "Delete for good",
        emptyAll: "Empty the trash",
        confirmAll: "Click again to empty it",
        restored: (path: string) => `Restored: ${path}`,
        removed: "Deleted for good.",
        emptied: (count: number) => `${count} items deleted for good.`,
        failed: "Not done:",
        folder: "folder",
        deleted: (when: string) => `deleted ${when}`,
    },
    it: {
        title: "Cestino",
        help: (days: number) =>
            `Quello che gli agenti eliminano finisce qui, fuori dalla loro portata, e resta ${days} giorni. A voce per eliminare serve «sì, elimina».`,
        empty: "Il cestino è vuoto.",
        restore: "Ripristina",
        remove: "Elimina per sempre",
        emptyAll: "Svuota il cestino",
        confirmAll: "Clicca ancora per svuotarlo",
        restored: (path: string) => `Ripristinato: ${path}`,
        removed: "Eliminato per sempre.",
        emptied: (count: number) => `${count} elementi eliminati per sempre.`,
        failed: "Non fatto:",
        folder: "cartella",
        deleted: (when: string) => `eliminato ${when}`,
    },
});

export default function TrashCard() {
    const lang = useLanguage();
    const t = TEXT[lang];
    const [view, setView] = useState<Schemas["Trash"] | null>(null);
    const [note, setNote] = useState("");
    const [busy, setBusy] = useState(false);
    const [confirm, setConfirm] = useState(false);

    const load = useCallback(async () => {
        try {
            setView(await getJson<Schemas["Trash"]>("/api/tools/trash"));
        } catch (error) {
            setNote(`${TEXT[lang].failed} ${errorMessage(error)}`);
        }
    }, [lang]);

    useDeferredLoad(load);

    const act = async (work: () => Promise<string>) => {
        setBusy(true);
        try {
            setNote(await work());
        } catch (error) {
            setNote(`${t.failed} ${errorMessage(error)}`);
        } finally {
            setBusy(false);
            setConfirm(false);
            void load();
        }
    };

    const items = view?.items ?? [];
    return (
        <Card as="section" aria-label={t.title}>
            <h2 className={styles.h2}>{t.title}</h2>
            <p className={styles.help}>{t.help(view?.days ?? 30)}</p>
            {items.length === 0 ? (
                <p className={styles.help}>{t.empty}</p>
            ) : (
                <ul className={styles.lines} aria-label={t.title}>
                    {items.map((item) => (
                        <li key={item.id}>
                            <span className={styles.mono}>
                                {item.original}
                                {item.kind === "folder" ? ` (${t.folder})` : ""}
                            </span>
                            <b>
                                {formatSize(item.size)} ·{" "}
                                {t.deleted(timeOf(item.deleted_at).toLocaleString(lang))}
                            </b>
                            <span className={styles.row}>
                                <Button
                                    variant="go"
                                    disabled={busy}
                                    onClick={() =>
                                        void act(async () => {
                                            const done = await postJson<Schemas["Restored"]>(
                                                `/api/tools/trash/${encodeURIComponent(item.id)}/restore`,
                                                {}
                                            );
                                            return t.restored(done.restored);
                                        })
                                    }
                                >
                                    {t.restore}
                                </Button>
                                <Button
                                    disabled={busy}
                                    onClick={() =>
                                        void act(async () => {
                                            await deleteJson(
                                                `/api/tools/trash/${encodeURIComponent(item.id)}`
                                            );
                                            return t.removed;
                                        })
                                    }
                                >
                                    {t.remove}
                                </Button>
                            </span>
                        </li>
                    ))}
                </ul>
            )}
            {items.length > 0 && (
                <Button
                    disabled={busy}
                    onClick={() => {
                        if (!confirm) {
                            setConfirm(true);
                            return;
                        }
                        void act(async () =>
                            t.emptied(
                                (await deleteJson<Schemas["TrashEmptied"]>("/api/tools/trash"))
                                    .removed
                            )
                        );
                    }}
                >
                    {confirm ? t.confirmAll : t.emptyAll}
                </Button>
            )}
            {note && (
                <p className={styles.help} role="status">
                    {note}
                </p>
            )}
        </Card>
    );
}

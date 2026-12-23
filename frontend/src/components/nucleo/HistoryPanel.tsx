/**
 * @file frontend/src/components/nucleo/HistoryPanel.tsx
 * @description The Nucleo's past conversations (N6): search them, open one
 * to go on with it, or start a new one.
 *
 * A conversation is a session of the engine: its recent turns and summary
 * are what the agents remember of it. Opening one shows its turns in the
 * conversation pane, and the next command goes on in it. While commands are
 * still running the conversation cannot change: their answers belong to the
 * one they were sent in.
 *
 * Each conversation can be deleted, or the whole history at once, after a
 * question in the app's own dialog: the engine deletes its commands and
 * answers, what the agents remember of it and its drafts. While commands are
 * running nothing is deleted.
 */
"use client";

import { useEffect, useState } from "react";

import ConfirmDialog from "@/components/ui/ConfirmDialog";
import { deleteJson, getJson } from "@/lib/api/client";
import { conversationSegment } from "@/lib/nucleo/conversationPath";
import { catalog, useLanguage } from "@/lib/i18n";

import styles from "./stream.module.css";
import own from "./history.module.css";
import type { Schemas } from "@/lib/api/types";
import { timeOf } from "@/lib/time";
import { errorMessage } from "@/lib/errors";

export type ConversationSummary = Schemas["ConversationSummary"];
export type ConversationTurn = Schemas["ConversationTurn"];
type Deleted = Schemas["ConversationsDeleted"];

const TEXT = catalog("HistoryPanel.TEXT", {
    en: {
        search: "Search the conversations",
        placeholder: "search commands and answers…",
        fresh: "New conversation",
        busy: "Wait for the running commands to end.",
        none: "No conversation yet.",
        noMatch: "No conversation matches.",
        loading: "Loading…",
        failed: "Not loaded:",
        turns: (count: number) => (count === 1 ? "1 command" : `${count} commands`),
        current: "current",
        matched: "found in:",
        list: "Past conversations",
        remove: "Delete",
        removeLabel: (title: string) => `Delete the conversation: ${title}`,
        removeTitle: "Delete this conversation?",
        removeBody: (title: string) =>
            `“${title}”: its commands and answers, what the agents remember of it and its drafts are deleted. This cannot be undone.`,
        removed: "Conversation deleted.",
        clear: "Clear history",
        clearTitle: "Clear the whole chat history?",
        clearBody:
            "Every conversation is deleted: the commands and answers, what the agents remember of them and their drafts. The memories on the Memory page stay. This cannot be undone.",
        cleared: (count: number) =>
            count === 1
                ? "History cleared: 1 conversation deleted."
                : `History cleared: ${count} conversations deleted.`,
        notRemoved: "Not deleted:",
    },
    it: {
        search: "Cerca nelle conversazioni",
        placeholder: "cerca nei comandi e nelle risposte…",
        fresh: "Nuova conversazione",
        busy: "Aspetta che finiscano i comandi in corso.",
        none: "Ancora nessuna conversazione.",
        noMatch: "Nessuna conversazione corrisponde.",
        loading: "Caricamento…",
        failed: "Non caricate:",
        turns: (count: number) => (count === 1 ? "1 comando" : `${count} comandi`),
        current: "attuale",
        matched: "trovato in:",
        list: "Conversazioni passate",
        remove: "Elimina",
        removeLabel: (title: string) => `Elimina la conversazione: ${title}`,
        removeTitle: "Eliminare questa conversazione?",
        removeBody: (title: string) =>
            `«${title}»: vengono eliminati i comandi e le risposte, ciò che gli agenti ne ricordano e le sue bozze. Non si può annullare.`,
        removed: "Conversazione eliminata.",
        clear: "Cancella cronologia",
        clearTitle: "Cancellare tutta la cronologia della chat?",
        clearBody:
            "Vengono eliminate tutte le conversazioni: i comandi e le risposte, ciò che gli agenti ne ricordano e le loro bozze. I ricordi della pagina Memoria restano. Non si può annullare.",
        cleared: (count: number) =>
            count === 1
                ? "Cronologia cancellata: 1 conversazione eliminata."
                : `Cronologia cancellata: ${count} conversazioni eliminate.`,
        notRemoved: "Non eliminata:",
    },
});

export default function HistoryPanel({
    current,
    busy,
    onOpen,
    onNew,
    onDeleted,
}: {
    /** The id of the conversation the next command goes on in. */
    current: string;
    /** Commands are running: the conversation cannot change now. */
    busy: boolean;
    onOpen: (id: string) => void;
    onNew: () => void;
    /** A conversation was deleted (its id), or the whole history (null). */
    onDeleted: (id: string | null) => void;
}) {
    const lang = useLanguage();
    const t = TEXT[lang];
    const [query, setQuery] = useState("");
    const [found, setFound] = useState<ConversationSummary[] | null>(null);
    const [error, setError] = useState("");
    // What is asked before deleting: one conversation, or all ("all").
    const [asking, setAsking] = useState<ConversationSummary | "all" | null>(null);
    const [status, setStatus] = useState("");
    const [loads, setLoads] = useState(0);

    // A short pause after typing, so a search is not sent at every key.
    useEffect(() => {
        let gone = false;
        const timer = setTimeout(
            async () => {
                try {
                    const params = query.trim() ? `?q=${encodeURIComponent(query.trim())}` : "";
                    const view = await getJson<Schemas["ConversationList"]>(
                        `/api/conversations${params}`
                    );
                    if (!gone) {
                        setFound(view.conversations);
                        setError("");
                    }
                } catch (failure) {
                    if (!gone) {
                        setError(errorMessage(failure));
                    }
                }
            },
            query ? 250 : 0
        );
        return () => {
            gone = true;
            clearTimeout(timer);
        };
    }, [query, loads]);

    const remove = async (target: ConversationSummary | "all") => {
        setAsking(null);
        try {
            const done =
                target === "all"
                    ? await deleteJson<Deleted>("/api/conversations")
                    : await deleteJson<Deleted>(
                          `/api/conversations/${conversationSegment(target.id)}`
                      );
            setStatus(target === "all" ? t.cleared(done.conversations) : t.removed);
            onDeleted(target === "all" ? null : target.id);
        } catch (failure) {
            setStatus(`${t.notRemoved} ${errorMessage(failure)}`);
        }
        setLoads((count) => count + 1);
    };

    return (
        <div className={styles.history}>
            <div className={styles.historyBar}>
                <input
                    type="search"
                    aria-label={t.search}
                    placeholder={t.placeholder}
                    value={query}
                    onChange={(event) => setQuery(event.target.value)}
                />
                <button
                    type="button"
                    onClick={onNew}
                    disabled={busy}
                    title={busy ? t.busy : undefined}
                >
                    {t.fresh}
                </button>
            </div>
            {busy && (
                <p className={styles.empty} role="status">
                    {t.busy}
                </p>
            )}
            {status && (
                <p className={own.status} role="status">
                    {status}
                </p>
            )}
            {error && (
                <p className={styles.empty} role="alert">
                    {t.failed} {error}
                </p>
            )}
            <ul className={styles.panelList} aria-label={t.list}>
                {found === null && !error ? (
                    <li className={styles.empty}>{t.loading}</li>
                ) : found && found.length === 0 ? (
                    <li className={styles.empty}>{query.trim() ? t.noMatch : t.none}</li>
                ) : (
                    (found ?? []).map((item) => (
                        <li key={item.id || "_"} className={own.row}>
                            <button
                                type="button"
                                className={styles.historyItem}
                                aria-current={item.id === current ? "true" : undefined}
                                disabled={busy}
                                onClick={() => onOpen(item.id)}
                            >
                                <span className={styles.historyTitle}>{item.title}</span>
                                <span className={styles.who}>
                                    {t.turns(item.turns)}
                                    {item.updated_at
                                        ? ` · ${timeOf(item.updated_at).toLocaleString(lang)}`
                                        : ""}
                                    {item.id === current ? ` · ${t.current}` : ""}
                                </span>
                                {item.match && item.match !== item.title && (
                                    <span className={styles.historyMatch}>
                                        {t.matched} {item.match}
                                    </span>
                                )}
                            </button>
                            <button
                                type="button"
                                className={own.remove}
                                aria-label={t.removeLabel(item.title)}
                                title={busy ? t.busy : t.remove}
                                disabled={busy}
                                onClick={() => setAsking(item)}
                            >
                                ✕
                            </button>
                        </li>
                    ))
                )}
            </ul>
            {found && found.length > 0 && !query.trim() && (
                <button
                    type="button"
                    className={own.clear}
                    disabled={busy}
                    title={busy ? t.busy : undefined}
                    onClick={() => setAsking("all")}
                >
                    {t.clear}
                </button>
            )}
            {asking && (
                <ConfirmDialog
                    title={asking === "all" ? t.clearTitle : t.removeTitle}
                    confirm={asking === "all" ? t.clear : t.remove}
                    tone="danger"
                    onConfirm={() => void remove(asking)}
                    onCancel={() => setAsking(null)}
                >
                    <p>{asking === "all" ? t.clearBody : t.removeBody(asking.title)}</p>
                </ConfirmDialog>
            )}
        </div>
    );
}

/**
 * @file frontend/src/components/nucleo/QueueTray.tsx
 * @description The queue of messages written while Aurora works (roadmap
 * point 5), above the command bar: each message with its files, to edit,
 * move up or down, send now as a note to the running answer, or remove; the
 * whole queue to send all at once as one message, pause, resume or empty.
 * Shown only while something is queued.
 */
"use client";

import { useState } from "react";

import { attachmentNames, type QueuedMessage } from "@/lib/nucleo/queue";
import { catalog, useText } from "@/lib/i18n";

import styles from "./queue.module.css";

export const QUEUE_TEXT = catalog("QueueTray.QUEUE_TEXT", {
    en: {
        title: (count: number) => `Queued · ${count}`,
        label: "Queued messages",
        paused: "Paused: nothing goes until you resume.",
        waiting: "They go one after the other, when the answer being written ends.",
        resume: "Resume",
        pause: "Pause",
        sendAll: "Send all at once",
        clear: "Empty the queue",
        edit: "Edit",
        save: "Save",
        cancel: "Cancel",
        up: "Move up",
        down: "Move down",
        remove: "Remove",
        steer: "Send now as a note",
        editLabel: (index: number) => `Queued message ${index}`,
    },
    it: {
        title: (count: number) => `In coda · ${count}`,
        label: "Messaggi in coda",
        paused: "In pausa: non parte niente finché non riprendi.",
        waiting: "Partono uno dopo l'altro, quando finisce la risposta in corso.",
        resume: "Riprendi",
        pause: "Pausa",
        sendAll: "Invia tutto insieme",
        clear: "Svuota la coda",
        edit: "Modifica",
        save: "Salva",
        cancel: "Annulla",
        up: "Sposta su",
        down: "Sposta giù",
        remove: "Rimuovi",
        steer: "Invia ora come nota",
        editLabel: (index: number) => `Messaggio in coda ${index}`,
    },
});

interface Props {
    items: QueuedMessage[];
    paused: boolean;
    /** An answer is being written: a message can go to it as a note. */
    running: boolean;
    onEdit: (id: string, text: string) => void;
    onRemove: (id: string) => void;
    onMove: (id: string, step: -1 | 1) => void;
    onSteer: (id: string) => void;
    onSendAll: () => void;
    onPause: () => void;
    onResume: () => void;
    onClear: () => void;
}

export default function QueueTray(props: Props) {
    const t = useText(QUEUE_TEXT);
    const [editing, setEditing] = useState<{ id: string; text: string } | null>(null);
    const { items, paused } = props;
    if (!items.length) return null;

    return (
        <section className={styles.tray} aria-label={t.label} data-paused={paused || undefined}>
            <header className={styles.head}>
                <strong>{t.title(items.length)}</strong>
                <span className={styles.hint} role="status">
                    {paused ? t.paused : t.waiting}
                </span>
                <span className={styles.actions}>
                    {paused ? (
                        <button type="button" onClick={props.onResume}>
                            {t.resume}
                        </button>
                    ) : (
                        <button type="button" onClick={props.onPause}>
                            {t.pause}
                        </button>
                    )}
                    {items.length > 1 && (
                        <button type="button" onClick={props.onSendAll}>
                            {t.sendAll}
                        </button>
                    )}
                    <button type="button" onClick={props.onClear}>
                        {t.clear}
                    </button>
                </span>
            </header>
            <ol className={styles.list}>
                {items.map((item, index) => {
                    const files = attachmentNames(item);
                    const open = editing?.id === item.id;
                    return (
                        <li key={item.id} className={styles.item}>
                            {open ? (
                                <form
                                    className={styles.editor}
                                    onSubmit={(event) => {
                                        event.preventDefault();
                                        if (editing.text.trim())
                                            props.onEdit(item.id, editing.text.trim());
                                        setEditing(null);
                                    }}
                                >
                                    <textarea
                                        aria-label={t.editLabel(index + 1)}
                                        value={editing.text}
                                        rows={2}
                                        autoFocus
                                        onChange={(event) =>
                                            setEditing({ id: item.id, text: event.target.value })
                                        }
                                        onKeyDown={(event) => {
                                            if (event.key === "Escape") setEditing(null);
                                        }}
                                    />
                                    <span className={styles.actions}>
                                        <button type="submit">{t.save}</button>
                                        <button type="button" onClick={() => setEditing(null)}>
                                            {t.cancel}
                                        </button>
                                    </span>
                                </form>
                            ) : (
                                <>
                                    <span className={styles.text}>
                                        {item.text}
                                        {files && (
                                            <small className={styles.files}>📎 {files}</small>
                                        )}
                                    </span>
                                    <span className={styles.actions}>
                                        {props.running && !item.attachments.length && (
                                            <button
                                                type="button"
                                                onClick={() => props.onSteer(item.id)}
                                            >
                                                {t.steer}
                                            </button>
                                        )}
                                        <button
                                            type="button"
                                            onClick={() =>
                                                setEditing({ id: item.id, text: item.text })
                                            }
                                        >
                                            {t.edit}
                                        </button>
                                        <button
                                            type="button"
                                            aria-label={`${t.up}: ${index + 1}`}
                                            title={t.up}
                                            disabled={index === 0}
                                            onClick={() => props.onMove(item.id, -1)}
                                        >
                                            ↑
                                        </button>
                                        <button
                                            type="button"
                                            aria-label={`${t.down}: ${index + 1}`}
                                            title={t.down}
                                            disabled={index === items.length - 1}
                                            onClick={() => props.onMove(item.id, 1)}
                                        >
                                            ↓
                                        </button>
                                        <button
                                            type="button"
                                            aria-label={`${t.remove}: ${index + 1}`}
                                            title={t.remove}
                                            onClick={() => props.onRemove(item.id)}
                                        >
                                            ×
                                        </button>
                                    </span>
                                </>
                            )}
                        </li>
                    );
                })}
            </ol>
        </section>
    );
}

/**
 * @file frontend/src/components/control-plane/MemoryList.tsx
 * @description The memories of the user (M11, rewritten in F6): kind,
 * source and trust of each, edited in place, vouched for, or forgotten.
 *
 * An untrusted memory was written while a run held content from the web,
 * files or MCP: it is recalled as data, never as an instruction. "I trust it"
 * makes it the user's own, so a preference or rule reaches every run; the
 * backend checks the text and writes the change to the audit first.
 */
import { useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import forms from "@/components/control-plane/forms.module.css";
import lists from "@/components/control-plane/lists.module.css";
import { TrustBadge } from "@/components/control-plane/RunDetailView";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import { Field } from "@/components/ui/Field";
import type { Memory, MemoryChanges, MemoryKind } from "@/lib/api/memory";
import { catalog, localeOf, useLanguage } from "@/lib/i18n";
import { KIND_TEXT, kindLabel, sourceText } from "@/lib/nucleo/memory";
import { formatTime } from "@/lib/time";
import Select from "@/components/ui/Select";

const TEXT = catalog("MemoryList.TEXT", {
    en: {
        memoryText: "Text of the memory",
        kind: "Kind",
        save: "Save",
        cancel: "Cancel",
        edit: "Edit",
        trustTitle:
            "It becomes your memory: if it is a preference or a rule, it goes into every run.",
        trust: "I trust it",
        confirmForget: "Confirm: forget",
        forgetLabel: (kind: string, id: string) => `Forget ${kind} ${id}`,
        forget: "Forget",
        none: "No memories here.",
    },
    it: {
        memoryText: "Testo del ricordo",
        kind: "Tipo",
        save: "Salva",
        cancel: "Annulla",
        edit: "Modifica",
        trustTitle: "Diventa un tuo ricordo: se è una preferenza o una regola, entra in ogni run.",
        trust: "Mi fido",
        confirmForget: "Conferma: dimentica",
        forgetLabel: (kind: string, id: string) => `Dimentica ${kind} ${id}`,
        forget: "Dimentica",
        none: "Nessun ricordo qui.",
    },
});

const EDIT_KINDS: MemoryKind[] = ["fact", "preference", "rule", "episode"];

function MemoryItem({
    memory,
    busy,
    onSave,
    onForget,
}: {
    memory: Memory;
    busy: boolean;
    onSave: (memory: Memory, changes: MemoryChanges) => Promise<boolean>;
    onForget: (memory: Memory) => void;
}) {
    const lang = useLanguage();
    const t = TEXT[lang];
    const [editing, setEditing] = useState(false);
    const [text, setText] = useState(memory.content);
    const [kind, setKind] = useState<MemoryKind>(memory.kind as MemoryKind);
    const [confirming, setConfirming] = useState(false);

    const save = async () => {
        const changes: MemoryChanges = {};
        if (text.trim() !== memory.content) {
            changes.content = text.trim();
        }
        if (kind !== memory.kind) {
            changes.kind = kind;
        }
        if (Object.keys(changes).length === 0 || (await onSave(memory, changes))) {
            setEditing(false);
        }
    };

    return (
        <li className={lists.memory} data-trusted={memory.trusted}>
            <div className={styles.row}>
                <Badge>{kindLabel(memory.kind, lang)}</Badge>
                <TrustBadge trusted={memory.trusted} />
                <span className={forms.source}>
                    {[
                        sourceText(memory.source, lang),
                        memory.created_at
                            ? formatTime(memory.created_at, localeOf(lang), { year: "numeric" })
                            : "",
                    ]
                        .filter(Boolean)
                        .join(" · ")}
                </span>
            </div>

            {editing ? (
                <div className={styles.stack} style={{ gap: 8 }}>
                    <textarea
                        className={forms.input}
                        value={text}
                        rows={3}
                        maxLength={1200}
                        aria-label={t.memoryText}
                        onChange={(event) => setText(event.target.value)}
                    />
                    <div className={styles.row}>
                        <Field>
                            {t.kind}
                            <Select
                                value={kind}
                                onChange={(event) => setKind(event.target.value as MemoryKind)}
                            >
                                {EDIT_KINDS.map((item) => (
                                    <option key={item} value={item}>
                                        {KIND_TEXT[lang][item].label}
                                    </option>
                                ))}
                            </Select>
                        </Field>
                        <Button variant="go" disabled={busy || !text.trim()} onClick={save}>
                            {t.save}
                        </Button>
                        <Button
                            onClick={() => {
                                setEditing(false);
                                setText(memory.content);
                                setKind(memory.kind as MemoryKind);
                            }}
                        >
                            {t.cancel}
                        </Button>
                    </div>
                </div>
            ) : (
                <p className={lists.memoryText}>{memory.content}</p>
            )}

            {!editing && (
                <div className={styles.row}>
                    <Button variant="link" disabled={busy} onClick={() => setEditing(true)}>
                        {t.edit}
                    </Button>
                    {!memory.trusted && (
                        <Button
                            variant="link"
                            disabled={busy}
                            title={t.trustTitle}
                            onClick={() => void onSave(memory, { trusted: true })}
                        >
                            {t.trust}
                        </Button>
                    )}
                    {confirming ? (
                        <>
                            <Button
                                variant="danger"
                                disabled={busy}
                                onClick={() => onForget(memory)}
                            >
                                {t.confirmForget}
                            </Button>
                            <Button variant="link" onClick={() => setConfirming(false)}>
                                {t.cancel}
                            </Button>
                        </>
                    ) : (
                        <Button
                            variant="link"
                            disabled={busy}
                            aria-label={t.forgetLabel(kindLabel(memory.kind, lang), memory.id)}
                            onClick={() => setConfirming(true)}
                        >
                            {t.forget}
                        </Button>
                    )}
                </div>
            )}
        </li>
    );
}

export default function MemoryList({
    memories,
    busy = false,
    onSave,
    onForget,
}: {
    memories: Memory[];
    busy?: boolean;
    onSave: (memory: Memory, changes: MemoryChanges) => Promise<boolean>;
    onForget: (memory: Memory) => void;
}) {
    const lang = useLanguage();
    if (memories.length === 0) {
        return <p className={styles.muted}>{TEXT[lang].none}</p>;
    }

    return (
        <ul className={styles.plain} style={{ display: "grid", gap: 10 }}>
            {memories.map((memory) => (
                <MemoryItem
                    key={`${memory.id}-${memory.content}-${memory.kind}-${memory.trusted}`}
                    memory={memory}
                    busy={busy}
                    onSave={onSave}
                    onForget={onForget}
                />
            ))}
        </ul>
    );
}

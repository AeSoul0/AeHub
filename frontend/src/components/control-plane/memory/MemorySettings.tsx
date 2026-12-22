/**
 * @file frontend/src/components/control-plane/memory/MemorySettings.tsx
 * @description How the memory works, on the MEMORIA page: long-term memory
 * on or off, the similarity a memory needs to be recalled, the embedder and
 * its model, saved through PUT /api/settings (no restart); and the
 * embeddings computed again after a model change.
 */
"use client";

import { useEffect, useMemo, useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import { FieldError } from "@/components/control-plane/FieldError";
import { TEXT } from "@/components/control-plane/memory/memoryText";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import { Check, Field, Toggle } from "@/components/ui/Field";
import { memoryOn, type MemoryView } from "@/lib/api/memory";
import { useSettings } from "@/lib/api/settings";
import { useLanguage } from "@/lib/i18n";
import { EMBEDDERS } from "@/lib/nucleo/memory";
import { settingValue } from "@/lib/settingFields";

interface MemoryForm {
    enabled: boolean;
    similarity: string;
    embedder: string;
    model: string;
}

interface Props {
    busy: boolean;
    onBusy: (busy: boolean) => void;
    onNote: (note: string) => void;
    /** Read the memory again, after a save. */
    refresh: () => Promise<void>;
    /** Compute the embeddings again (POST /api/memory/reembed). */
    reembed: () => void;
    status: MemoryView["status"] | undefined;
}

export default function MemorySettings({ busy, onBusy, onNote, refresh, reembed, status }: Props) {
    const lang = useLanguage();
    const t = TEXT[lang];
    const { view: settings, save } = useSettings();
    const [form, setForm] = useState<MemoryForm | null>(null);
    const [errors, setErrors] = useState<Record<string, string>>({});

    const saved = useMemo<MemoryForm | null>(() => {
        if (!settings) {
            return null;
        }
        const value = (name: string) => settingValue(settings.settings, name) ?? "";
        return {
            enabled: memoryOn(value("AEHUB_MEMORY_ENABLED")),
            similarity: value("AEHUB_MEMORY_MIN_SIMILARITY") || "0.25",
            embedder: value("AEHUB_EMBEDDER") || "sentence-transformers",
            model: value("AEHUB_EMBEDDING_MODEL") || "all-MiniLM-L6-v2",
        };
    }, [settings]);

    useEffect(() => {
        if (saved) {
            const reset = setTimeout(() => setForm(saved), 0);
            return () => clearTimeout(reset);
        }
    }, [saved]);

    const similarity = Number(form?.similarity);
    const similarityValid = Number.isFinite(similarity) && similarity > 0 && similarity <= 1;
    const modelValid =
        !form ||
        form.embedder !== "sentence-transformers" ||
        /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}(\/[A-Za-z0-9._-]{1,96})?(@[0-9a-f]{7,40})?$/.test(
            form.model
        );
    const dirty =
        form !== null &&
        saved !== null &&
        (form.enabled !== saved.enabled ||
            form.similarity !== saved.similarity ||
            form.embedder !== saved.embedder ||
            form.model !== saved.model);

    const saveSettings = async () => {
        if (!form || !saved) {
            return;
        }
        const changes: Record<string, string> = {};
        if (form.enabled !== saved.enabled) {
            changes.AEHUB_MEMORY_ENABLED = form.enabled ? "on" : "off";
        }
        if (form.similarity !== saved.similarity) {
            changes.AEHUB_MEMORY_MIN_SIMILARITY = String(similarity);
        }
        if (form.embedder !== saved.embedder) {
            changes.AEHUB_EMBEDDER = form.embedder;
        }
        if (form.model !== saved.model) {
            changes.AEHUB_EMBEDDING_MODEL = form.model.trim();
        }
        onBusy(true);
        const outcome = await save(changes);
        onBusy(false);
        setErrors(outcome.errors);
        onNote(outcome.ok ? t.settingsSaved : (outcome.message ?? t.notSaved));
        if (outcome.ok) {
            await refresh();
        }
    };

    if (!form) {
        return null;
    }

    return (
        <Card as="section" aria-label={t.how}>
            <h2 className={styles.h2}>{t.how}</h2>
            <div className={styles.filters}>
                <Check>
                    <Toggle
                        as="span"
                        checked={form.enabled}
                        aria-label={t.longTerm}
                        onChange={(event) => setForm({ ...form, enabled: event.target.checked })}
                    />
                    {form.enabled ? t.on : t.off}
                    <FieldError errors={errors} name="AEHUB_MEMORY_ENABLED" />
                </Check>
                <Field>
                    {t.similarity}
                    <input
                        type="number"
                        min={0.05}
                        max={1}
                        step={0.05}
                        className={styles.narrow}
                        value={form.similarity}
                        aria-invalid={
                            !similarityValid || Boolean(errors.AEHUB_MEMORY_MIN_SIMILARITY)
                        }
                        onChange={(event) => setForm({ ...form, similarity: event.target.value })}
                    />
                    <FieldError errors={errors} name="AEHUB_MEMORY_MIN_SIMILARITY" />
                </Field>
            </div>
            <p className={styles.help}>{t.help}</p>

            <div className={styles.row} role="radiogroup" aria-label="Embedding">
                {Object.entries(EMBEDDERS[lang]).map(([name, info]) => (
                    <Check key={name}>
                        <input
                            type="radio"
                            name="embedder"
                            checked={form.embedder === name}
                            onChange={() => setForm({ ...form, embedder: name })}
                        />
                        {info.label}
                    </Check>
                ))}
            </div>
            <FieldError errors={errors} name="AEHUB_EMBEDDER" />
            <p className={styles.help}>{EMBEDDERS[lang][form.embedder]?.help}</p>
            {form.embedder === "sentence-transformers" && (
                <Field className={styles.grow} style={{ maxWidth: 420 }}>
                    {t.model}
                    <input
                        value={form.model}
                        spellCheck={false}
                        list="embedding-models"
                        aria-invalid={!modelValid || Boolean(errors.AEHUB_EMBEDDING_MODEL)}
                        onChange={(event) => setForm({ ...form, model: event.target.value })}
                    />
                    <FieldError errors={errors} name="AEHUB_EMBEDDING_MODEL" />
                    <datalist id="embedding-models">
                        <option value="all-MiniLM-L6-v2" />
                        <option value="paraphrase-multilingual-MiniLM-L12-v2" />
                    </datalist>
                </Field>
            )}
            {form.embedder === "sentence-transformers" && (
                <p className={styles.help}>{t.modelHelp}</p>
            )}

            <div className={styles.row}>
                <Button
                    variant="go"
                    disabled={busy || !dirty || !similarityValid || !modelValid}
                    onClick={saveSettings}
                >
                    {t.save}
                </Button>
                {dirty && <Button onClick={() => saved && setForm(saved)}>{t.cancel}</Button>}
            </div>

            {status && status.stale_vectors > 0 && (
                <div className={styles.issue} data-tone="warn">
                    <span>{t.stale(status.stale_vectors)}</span>
                    <Button variant="link" disabled={busy} onClick={reembed}>
                        {t.recompute}
                    </Button>
                </div>
            )}
        </Card>
    );
}

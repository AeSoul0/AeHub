/**
 * @file frontend/src/components/control-plane/home/DeviceForm.tsx
 * @description The form of a home device on the CASA page: its name, kind,
 * MQTT topics and whether its actions ask for an approval, to add a device or
 * change one.
 */
"use client";

import React, { useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import { TEXT } from "@/components/control-plane/home/homeText";
import Button from "@/components/ui/Button";
import { Field } from "@/components/ui/Field";
import {
    deviceId,
    topicHint,
    type DeviceEntry,
    type DeviceFormat,
    type DeviceType,
} from "@/lib/api/home";
import { useLanguage } from "@/lib/i18n";
import { FORMAT_LABEL, TYPE_LABEL } from "@/lib/nucleo/home";
import Select from "@/components/ui/Select";

const EMPTY: DeviceEntry = { id: "", name: "", type: "light", topic: "", format: "zigbee2mqtt" };

export default function DeviceForm({
    editing,
    busy,
    error,
    onSave,
    onCancel,
}: {
    editing: DeviceEntry | null;
    busy: boolean;
    error: string | null;
    onSave: (entry: DeviceEntry) => void;
    onCancel: () => void;
}) {
    const lang = useLanguage();
    const t = TEXT[lang];
    const [form, setForm] = useState<DeviceEntry>(editing ?? EMPTY);
    const id = editing ? editing.id : deviceId(form.name);
    const set = (change: Partial<DeviceEntry>) => setForm((current) => ({ ...current, ...change }));

    const submit = (event: React.FormEvent) => {
        event.preventDefault();
        onSave({ ...form, id, name: form.name.trim(), topic: form.topic.trim() });
    };

    return (
        <form onSubmit={submit} className={styles.stack} aria-label={t.device}>
            <div className={styles.filters}>
                <Field className={styles.grow}>
                    {t.name}
                    <input
                        value={form.name}
                        maxLength={100}
                        placeholder={t.namePlaceholder}
                        onChange={(event) => set({ name: event.target.value })}
                    />
                </Field>
                <Field>
                    {t.type}
                    <Select
                        value={form.type}
                        onChange={(event) => {
                            const type = event.target.value as DeviceType;
                            // Tasmota drives lights only.
                            set(type === "lock" ? { type, format: "zigbee2mqtt" } : { type });
                        }}
                    >
                        {(Object.keys(TYPE_LABEL[lang]) as DeviceType[]).map((type) => (
                            <option key={type} value={type}>
                                {TYPE_LABEL[lang][type]}
                            </option>
                        ))}
                    </Select>
                </Field>
                <Field>
                    {t.format}
                    <Select
                        value={form.format}
                        disabled={form.type === "lock"}
                        onChange={(event) => set({ format: event.target.value as DeviceFormat })}
                    >
                        {(Object.keys(FORMAT_LABEL) as DeviceFormat[]).map((format) => (
                            <option key={format} value={format}>
                                {FORMAT_LABEL[format]}
                            </option>
                        ))}
                    </Select>
                </Field>
            </div>
            <Field>
                {t.topic}
                <input
                    value={form.topic}
                    maxLength={256}
                    placeholder={topicHint(form.format, id)}
                    spellCheck={false}
                    onChange={(event) => set({ topic: event.target.value })}
                />
            </Field>
            {id && (
                <p className={styles.help}>
                    {t.agentCalls} <code className={styles.mono}>{id}</code>
                    {t.agentCallsRest}
                </p>
            )}
            {error && (
                <p className={styles.error} role="alert">
                    {error}
                </p>
            )}
            <div className={styles.row}>
                <Button type="submit" variant="go" disabled={busy || !id || !form.topic.trim()}>
                    {editing ? t.saveDevice : t.add}
                </Button>
                {editing && <Button onClick={onCancel}>{t.cancel}</Button>}
            </div>
        </form>
    );
}

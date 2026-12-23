/**
 * @file frontend/src/components/control-plane/SettingsForm.tsx
 * @description Editable settings (M12, restyled in F4): each field shows
 * where its value comes from; Save sends only what changed, Reset goes back
 * to the environment or the default. The backend validates the whole batch.
 * A choice shows its options in words ("on" is "on" / "attivo", "xhigh" is
 * "very high"); the value saved stays the same (roadmap point 14). A number
 * written with a decimal comma ("0,9", as on an Italian keyboard) is sent
 * with a point, the only form the backend reads.
 */
import { useState } from "react";

import base from "@/components/control-plane/control.module.css";
import styles from "@/components/control-plane/forms.module.css";
import Button from "@/components/ui/Button";
import type { SettingChanges, SettingField } from "@/lib/api/settings";
import { catalog, useLanguage } from "@/lib/i18n";
import { SOURCE_LABELS } from "@/lib/nucleo/models";
import { settingText } from "@/lib/nucleo/settingText";
import Select from "@/components/ui/Select";

const TEXT = catalog("SettingsForm.TEXT", {
    en: {
        save: "Save",
        reset: "reset",
        resetLabel: (label: string) => `Reset ${label}`,
        byRules: "by rules (recommended)",
        modelDefault: "each model's default",
        options: {
            on: "on",
            off: "off",
            auto: "automatic",
            low: "low",
            medium: "medium",
            high: "high",
            xhigh: "very high",
            max: "maximum",
            architect: "Architect",
            research: "Research",
            fast_worker: "Fast Worker",
            triage: "Triage",
        } as Record<string, string>,
    },
    it: {
        save: "Salva",
        reset: "ripristina",
        resetLabel: (label: string) => `Ripristina ${label}`,
        byRules: "per regole (consigliato)",
        modelDefault: "predefinito di ogni modello",
        options: {
            on: "attivo",
            off: "spento",
            auto: "automatico",
            low: "basso",
            medium: "medio",
            high: "alto",
            xhigh: "molto alto",
            max: "massimo",
            architect: "Architect",
            research: "Research",
            fast_worker: "Fast Worker",
            triage: "Triage",
        },
    },
});

/** "0,9" → "0.9" for a number or a share; anything else as typed. */
export function decimalPoint(field: Pick<SettingField, "kind">, value: string): string {
    if (field.kind !== "number" && field.kind !== "ratio") return value;
    return /^\s*-?\d+,\d+\s*$/.test(value) ? value.trim().replace(",", ".") : value;
}

export default function SettingsForm({
    fields,
    errors,
    busy,
    onSave,
    submitLabel,
}: {
    fields: SettingField[];
    errors: Record<string, string>;
    busy: boolean;
    onSave: (changes: SettingChanges) => void;
    submitLabel?: string;
}) {
    const lang = useLanguage();
    const t = TEXT[lang];
    const choiceEmpty: Record<string, string> = {
        AEHUB_FORCE_ROLE: t.byRules,
        AEHUB_MODEL_EFFORT: t.modelDefault,
    };
    const [draft, setDraft] = useState<Record<string, string>>(() =>
        Object.fromEntries(fields.map((field) => [field.name, field.value]))
    );

    const typed = (field: SettingField) => decimalPoint(field, draft[field.name] ?? "");
    const changes: SettingChanges = Object.fromEntries(
        fields
            .filter((field) => typed(field) !== field.value)
            .map((field) => [field.name, typed(field)])
    );

    const set = (name: string, value: string) =>
        setDraft((current) => ({ ...current, [name]: value }));

    return (
        <form
            onSubmit={(event) => {
                event.preventDefault();
                onSave(changes);
            }}
            className={styles.form}
        >
            {fields.map((field) => {
                const id = `setting-${field.name}`;
                const { label, help } = settingText(field, lang);
                const multiline =
                    field.kind === "roles" || field.kind === "prices" || field.kind === "apps";
                const common = {
                    id,
                    value: draft[field.name] ?? "",
                    "aria-invalid": Boolean(errors[field.name]),
                    "aria-describedby": `${id}-help`,
                    className: styles.input,
                };

                return (
                    <div key={field.name} className={styles.setting}>
                        <div className={styles.settingHead}>
                            <label htmlFor={id} className={styles.settingLabel}>
                                {label}
                            </label>
                            <span className={styles.source}>
                                {SOURCE_LABELS[lang][field.source]}
                            </span>
                            {field.source === "database" && (
                                <Button
                                    onClick={() => onSave({ [field.name]: null })}
                                    disabled={busy}
                                    variant="link"
                                    aria-label={t.resetLabel(label)}
                                >
                                    {t.reset}
                                </Button>
                            )}
                        </div>
                        {field.kind === "choice" ? (
                            <Select
                                {...common}
                                onChange={(event) => set(field.name, event.target.value)}
                            >
                                {field.default === "" && (
                                    <option value="">{choiceEmpty[field.name] ?? "—"}</option>
                                )}
                                {field.options.map((option) => (
                                    <option key={option} value={option}>
                                        {t.options[option] ?? option}
                                    </option>
                                ))}
                            </Select>
                        ) : multiline ? (
                            <textarea
                                {...common}
                                rows={4}
                                onChange={(event) => set(field.name, event.target.value)}
                            />
                        ) : (
                            <input
                                {...common}
                                inputMode={
                                    field.kind === "text" || field.kind === "price_pair"
                                        ? undefined
                                        : "decimal"
                                }
                                placeholder={field.default}
                                spellCheck={false}
                                onChange={(event) => set(field.name, event.target.value)}
                            />
                        )}
                        <p id={`${id}-help`} className={base.help}>
                            {help}
                        </p>
                        {errors[field.name] && (
                            <p className={base.error} role="alert">
                                {errors[field.name]}
                            </p>
                        )}
                    </div>
                );
            })}
            <div className={base.row}>
                <Button
                    type="submit"
                    disabled={busy || Object.keys(changes).length === 0}
                    variant="go"
                >
                    {submitLabel ?? t.save}
                </Button>
            </div>
        </form>
    );
}

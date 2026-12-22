/**
 * @file frontend/src/components/control-plane/SettingsAdvanced.tsx
 * @description The Advanced part of SETTINGS (roadmap point 14): the
 * technical settings, closed by default, each group with a line on what it
 * is for and its own Save. Their automatic values work for most people.
 */

import styles from "@/components/control-plane/control.module.css";
import SettingsForm from "@/components/control-plane/SettingsForm";
import { TEXT } from "@/components/control-plane/settingsPageText";
import { ADVANCED, pick, unplaced } from "@/components/control-plane/settingsSections";
import Card from "@/components/ui/Card";
import type { SettingChanges, SettingField } from "@/lib/api/settings";
import { useText } from "@/lib/i18n";

export default function SettingsAdvanced({
    fields,
    version,
    errors,
    busy,
    onSave,
}: {
    fields: SettingField[];
    version: string;
    errors: Record<string, string>;
    busy: boolean;
    onSave: (changes: SettingChanges) => void;
}) {
    const t = useText(TEXT);
    const parts: { key: string; title: string; help: string; names: readonly string[] }[] = [
        { key: "models", title: t.advModels, help: t.advModelsHelp, names: ADVANCED.models },
        { key: "safety", title: t.advSafety, help: t.advSafetyHelp, names: ADVANCED.safety },
        { key: "memory", title: t.advMemory, help: t.advMemoryHelp, names: ADVANCED.memory },
        { key: "failing", title: t.advFailing, help: t.advFailingHelp, names: ADVANCED.failing },
        { key: "json", title: t.advJson, help: t.advJsonHelp, names: ADVANCED.json },
    ];
    const other = unplaced(fields);

    return (
        <Card as="details" id="advanced" className={styles.details}>
            <summary>{t.advanced}</summary>
            <p className={styles.help}>{t.advancedHelp}</p>
            <div className={styles.stack}>
                {parts.map((part) => (
                    <section key={part.key} aria-label={part.title} className={styles.section}>
                        <h3 className={styles.h2}>{part.title}</h3>
                        <p className={styles.help}>{part.help}</p>
                        <SettingsForm
                            key={`${part.key}-${version}`}
                            fields={pick(fields, part.names)}
                            errors={errors}
                            busy={busy}
                            onSave={onSave}
                        />
                    </section>
                ))}
                {other.length > 0 && (
                    <section aria-label={t.advOther} className={styles.section}>
                        <h3 className={styles.h2}>{t.advOther}</h3>
                        <SettingsForm
                            key={`other-${version}`}
                            fields={other}
                            errors={errors}
                            busy={busy}
                            onSave={onSave}
                        />
                    </section>
                )}
            </div>
        </Card>
    );
}

/**
 * @file frontend/src/components/control-plane/voice/VoiceSettings.tsx
 * @description The first sections of the VOCE form: the voice on or off and
 * how long its models stay in memory, the wake word and its sensitivity
 * (N2, ADR-041), and the speech recognition model and language.
 */
"use client";

import styles from "@/components/control-plane/control.module.css";
import Card from "@/components/ui/Card";
import { Field } from "@/components/ui/Field";
import { useLanguage } from "@/lib/i18n";
import {
    LANGUAGES,
    sttModels,
    WAKE_SENSITIVITIES,
    WAKE_WORDS,
    type VoiceForm,
    type VoiceStatus,
} from "@/lib/nucleo/voice";

import { FieldError } from "@/components/control-plane/FieldError";
import { TEXT, WAKE_LABELS } from "./voiceText";
import Select from "@/components/ui/Select";

export interface SectionProps {
    form: VoiceForm;
    set: (name: keyof VoiceForm, value: string) => void;
    errors: Record<string, string>;
    status: VoiceStatus | null;
}

export default function VoiceSettings({ form, set, errors, status }: SectionProps) {
    const lang = useLanguage();
    const t = TEXT[lang];
    const models = sttModels(lang);
    const sttInfo = models[form.AEHUB_STT_MODEL];
    return (
        <>
            <Card as="section">
                <h2 className={styles.h2}>{t.power}</h2>
                <div className={styles.filters}>
                    <Field>
                        {t.voice}
                        <Select
                            value={form.AEHUB_VOICE || "local"}
                            onChange={(event) => set("AEHUB_VOICE", event.target.value)}
                        >
                            <option value="local">{t.voiceOn}</option>
                            <option value="off">{t.voiceOff}</option>
                        </Select>
                    </Field>
                    <Field>
                        {t.idle}
                        <input
                            type="number"
                            min={0}
                            max={1440}
                            value={form.AEHUB_VOICE_IDLE_MINUTES}
                            onChange={(event) =>
                                set("AEHUB_VOICE_IDLE_MINUTES", event.target.value)
                            }
                        />
                    </Field>
                </div>
                <p className={styles.help}>{t.idleHelp}</p>
                <FieldError errors={errors} name="AEHUB_VOICE" />
                <FieldError errors={errors} name="AEHUB_VOICE_IDLE_MINUTES" />
            </Card>

            <Card as="section">
                <h2 className={styles.h2}>{t.wake}</h2>
                <div className={styles.filters}>
                    <Field>
                        {t.wakeWord}
                        <Select
                            value={form.AEHUB_WAKE_WORD || "off"}
                            onChange={(event) => set("AEHUB_WAKE_WORD", event.target.value)}
                        >
                            {WAKE_WORDS.map((word) => (
                                <option key={word} value={word}>
                                    {word === "off"
                                        ? t.wakeOff
                                        : word === "aurora"
                                          ? t.wakeOwn
                                          : WAKE_LABELS[word]}
                                </option>
                            ))}
                        </Select>
                    </Field>
                    <Field>
                        {t.sensitivity}
                        <Select
                            value={form.AEHUB_WAKE_SENSITIVITY || "medium"}
                            disabled={(form.AEHUB_WAKE_WORD || "off") === "off"}
                            onChange={(event) => set("AEHUB_WAKE_SENSITIVITY", event.target.value)}
                        >
                            {WAKE_SENSITIVITIES.map((level) => (
                                <option key={level} value={level}>
                                    {t.sensitivities[level]}
                                </option>
                            ))}
                        </Select>
                    </Field>
                </div>
                <p className={styles.help}>{t.wakeHelp}</p>
                {form.AEHUB_WAKE_WORD === "aurora" && status && (
                    <p className={status.wake.downloaded.aurora ? styles.help : styles.warn}>
                        {t.wakeOwnHelp(status.wake.own_model_path)}
                        {!status.wake.downloaded.aurora && ` ${t.wakeOwnMissing}`}
                    </p>
                )}
                {(form.AEHUB_WAKE_WORD || "off") !== "off" && form.AEHUB_VOICE === "off" && (
                    <p className={styles.warn}>{t.wakeNeedsVoice}</p>
                )}
                <FieldError errors={errors} name="AEHUB_WAKE_WORD" />
                <FieldError errors={errors} name="AEHUB_WAKE_SENSITIVITY" />
            </Card>

            <Card as="section">
                <h2 className={styles.h2}>{t.bargeIn}</h2>
                <div className={styles.filters}>
                    <Field>
                        {t.bargeIn}
                        <Select
                            value={form.AEHUB_BARGE_IN || "on"}
                            onChange={(event) => set("AEHUB_BARGE_IN", event.target.value)}
                        >
                            <option value="on">{t.bargeInOn}</option>
                            <option value="off">{t.bargeInOff}</option>
                        </Select>
                    </Field>
                </div>
                <p className={styles.help}>{t.bargeInHelp}</p>
                <FieldError errors={errors} name="AEHUB_BARGE_IN" />
            </Card>

            <Card as="section">
                <h2 className={styles.h2}>{t.recognition}</h2>
                <div className={styles.filters}>
                    <Field>
                        {t.model}
                        <Select
                            value={form.AEHUB_STT_MODEL}
                            onChange={(event) => set("AEHUB_STT_MODEL", event.target.value)}
                        >
                            {Object.entries(models).map(([name, info]) => (
                                <option key={name} value={name}>
                                    {name} · {info.label}
                                </option>
                            ))}
                        </Select>
                    </Field>
                    <Field>
                        {t.language}
                        <Select
                            value={form.AEHUB_STT_LANGUAGE}
                            onChange={(event) => set("AEHUB_STT_LANGUAGE", event.target.value)}
                        >
                            {Object.entries(LANGUAGES[lang]).map(([code, label]) => (
                                <option key={code} value={code}>
                                    {label}
                                </option>
                            ))}
                        </Select>
                    </Field>
                </div>
                {sttInfo && (
                    <p className={styles.muted}>{t.sttInfo(sttInfo.download, sttInfo.ram)}</p>
                )}
                <FieldError errors={errors} name="AEHUB_STT_MODEL" />
                <FieldError errors={errors} name="AEHUB_STT_LANGUAGE" />
            </Card>
        </>
    );
}

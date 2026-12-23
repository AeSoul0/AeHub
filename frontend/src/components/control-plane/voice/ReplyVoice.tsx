/**
 * @file frontend/src/components/control-plane/voice/ReplyVoice.tsx
 * @description The voice of the replies on the VOCE page: Piper on this
 * computer, with the language its voice speaks, or a cloud voice (ADR-038):
 * SpaceXAI, with its voice, language and price, or ElevenLabs, with its
 * voices read from the account and its model. A cloud voice needs its key;
 * Piper stays as the fallback.
 */
"use client";

import { useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import { Check, Field } from "@/components/ui/Field";
import { getJson } from "@/lib/api/client";
import { LANGUAGE_NAMES, useLanguage } from "@/lib/i18n";
import {
    ELEVENLABS_MODELS,
    PIPER_VOICES,
    piperLanguage,
    SPACEXAI_LANGUAGES,
    SPACEXAI_VOICES,
    spacexaiMonthlyCost,
    type CloudVoice,
} from "@/lib/nucleo/voice";

import { FieldError } from "@/components/control-plane/FieldError";
import { KeyField } from "./VoiceParts";
import type { SectionProps } from "./VoiceSettings";
import { message, TEXT } from "./voiceText";
import type { Schemas } from "@/lib/api/types";
import Select from "@/components/ui/Select";

interface Props extends SectionProps {
    desktop: boolean;
    busy: boolean;
    onBusy: (busy: boolean) => void;
    onNote: (note: string) => void;
    refreshStatus: () => Promise<void>;
}

export default function ReplyVoice({ form, set, errors, status, ...keys }: Props) {
    const lang = useLanguage();
    const t = TEXT[lang];
    const names = LANGUAGE_NAMES[lang];
    const [cloudVoices, setCloudVoices] = useState<CloudVoice[] | null>(null);
    const [cloudError, setCloudError] = useState<string | null>(null);

    const loadCloudVoices = async () => {
        setCloudError(null);
        try {
            const result = await getJson<Schemas["CloudVoices"]>("/api/voice/elevenlabs/voices");
            setCloudVoices(result.voices);
        } catch (err) {
            setCloudVoices(null);
            setCloudError(message(err));
        }
    };

    const voiceLanguage = piperLanguage(form.AEHUB_TTS_VOICE);
    const eleven = form.AEHUB_TTS_ENGINE === "elevenlabs";
    const spacex = form.AEHUB_TTS_ENGINE === "spacexai";
    const cloud = eleven || spacex;
    const perMillion = status?.tts.spacexai_usd_per_million_chars ?? 15;
    const money = (value: number) =>
        value.toLocaleString(lang === "it" ? "it-IT" : "en-US", {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2,
        });
    const keyField = (
        name: "ELEVENLABS_API_KEY" | "XAI_API_KEY",
        label: string,
        isSet: boolean
    ) => (
        <KeyField
            name={name}
            label={label}
            isSet={isSet}
            desktop={keys.desktop}
            busy={keys.busy}
            onBusy={keys.onBusy}
            onNote={keys.onNote}
            onSaved={keys.refreshStatus}
        />
    );

    return (
        <Card as="section">
            <h2 className={styles.h2}>{t.replyVoice}</h2>
            <div className={styles.row} role="radiogroup" aria-label={t.engine}>
                <Check>
                    <input
                        type="radio"
                        name="engine"
                        checked={!cloud}
                        onChange={() => set("AEHUB_TTS_ENGINE", "piper")}
                    />
                    {t.piper}
                </Check>
                <Check>
                    <input
                        type="radio"
                        name="engine"
                        checked={eleven}
                        onChange={() => set("AEHUB_TTS_ENGINE", "elevenlabs")}
                    />
                    {t.elevenlabs}
                </Check>
                <Check>
                    <input
                        type="radio"
                        name="engine"
                        checked={spacex}
                        onChange={() => set("AEHUB_TTS_ENGINE", "spacexai")}
                    />
                    {t.spacexai}
                </Check>
            </div>
            <FieldError errors={errors} name="AEHUB_TTS_ENGINE" />

            <div className={styles.filters}>
                <Field className={styles.grow}>
                    {cloud ? t.piperFallback : t.piperVoice}
                    <input
                        list="piper-voices"
                        value={form.AEHUB_TTS_VOICE}
                        onChange={(event) => set("AEHUB_TTS_VOICE", event.target.value)}
                        spellCheck={false}
                    />
                    <datalist id="piper-voices">
                        {PIPER_VOICES.map((name) => (
                            <option key={name} value={name} />
                        ))}
                    </datalist>
                </Field>
            </div>
            {!cloud && (
                <p className={styles.muted}>
                    {voiceLanguage
                        ? t.speaks(names[voiceLanguage] ?? voiceLanguage)
                        : t.speaksUnknown}
                </p>
            )}
            <FieldError errors={errors} name="AEHUB_TTS_VOICE" />

            {spacex && (
                <div className={styles.stack}>
                    <p className={styles.warn}>
                        {t.spacexaiWarning(status?.tts.max_cloud_chars ?? 2500)}
                    </p>
                    {keyField("XAI_API_KEY", t.spacexaiKey, Boolean(status?.tts.spacexai_key))}
                    <div className={styles.filters}>
                        <Field className={styles.grow}>
                            {t.spacexaiVoice}
                            <Select
                                value={form.AEHUB_SPACEXAI_VOICE || "eve"}
                                onChange={(event) =>
                                    set("AEHUB_SPACEXAI_VOICE", event.target.value)
                                }
                            >
                                {Object.entries(SPACEXAI_VOICES[lang]).map(([name, label]) => (
                                    <option key={name} value={name}>
                                        {label}
                                    </option>
                                ))}
                            </Select>
                        </Field>
                        <Field>
                            {t.spacexaiLanguage}
                            <Select
                                value={form.AEHUB_SPACEXAI_LANGUAGE || "it"}
                                onChange={(event) =>
                                    set("AEHUB_SPACEXAI_LANGUAGE", event.target.value)
                                }
                            >
                                {SPACEXAI_LANGUAGES.map((code) => (
                                    <option key={code} value={code}>
                                        {names[code] ?? code} ({code})
                                    </option>
                                ))}
                            </Select>
                        </Field>
                    </div>
                    <p className={styles.muted}>
                        {t.speaks(
                            names[form.AEHUB_SPACEXAI_LANGUAGE] ?? form.AEHUB_SPACEXAI_LANGUAGE
                        )}
                    </p>
                    <p className={styles.muted}>
                        {t.spacexaiPrice(
                            money(perMillion),
                            money(spacexaiMonthlyCost(10, 500, perMillion)),
                            money(spacexaiMonthlyCost(100, 500, perMillion))
                        )}
                    </p>
                    <FieldError errors={errors} name="AEHUB_SPACEXAI_VOICE" />
                    <FieldError errors={errors} name="AEHUB_SPACEXAI_LANGUAGE" />
                </div>
            )}

            {eleven && (
                <div className={styles.stack}>
                    <p className={styles.warn}>
                        {t.cloudWarning(status?.tts.max_cloud_chars ?? 2500)}
                    </p>
                    {keyField("ELEVENLABS_API_KEY", t.apiKey, Boolean(status?.tts.elevenlabs_key))}

                    <div className={styles.filters}>
                        <Field className={styles.grow}>
                            {t.cloudVoice}
                            {cloudVoices ? (
                                <Select
                                    value={form.AEHUB_ELEVENLABS_VOICE}
                                    onChange={(event) =>
                                        set("AEHUB_ELEVENLABS_VOICE", event.target.value)
                                    }
                                >
                                    <option value="">{t.chooseVoice}</option>
                                    {cloudVoices.map((voice) => (
                                        <option key={voice.id} value={voice.id}>
                                            {voice.name}
                                            {voice.labels ? ` · ${voice.labels}` : ""}
                                        </option>
                                    ))}
                                </Select>
                            ) : (
                                <input
                                    value={form.AEHUB_ELEVENLABS_VOICE}
                                    placeholder={t.voiceId}
                                    onChange={(event) =>
                                        set("AEHUB_ELEVENLABS_VOICE", event.target.value)
                                    }
                                    spellCheck={false}
                                />
                            )}
                        </Field>
                        <Button onClick={loadCloudVoices} disabled={!status?.tts.elevenlabs_key}>
                            {t.loadVoices}
                        </Button>
                        <Field>
                            {t.model}
                            <Select
                                value={form.AEHUB_ELEVENLABS_MODEL}
                                onChange={(event) =>
                                    set("AEHUB_ELEVENLABS_MODEL", event.target.value)
                                }
                            >
                                {Object.entries(ELEVENLABS_MODELS[lang]).map(([name, label]) => (
                                    <option key={name} value={name}>
                                        {label}
                                    </option>
                                ))}
                                {!(form.AEHUB_ELEVENLABS_MODEL in ELEVENLABS_MODELS[lang]) && (
                                    <option value={form.AEHUB_ELEVENLABS_MODEL}>
                                        {form.AEHUB_ELEVENLABS_MODEL}
                                    </option>
                                )}
                            </Select>
                        </Field>
                    </div>
                    {cloudError && <p className={styles.error}>{cloudError}</p>}
                    <FieldError errors={errors} name="AEHUB_ELEVENLABS_VOICE" />
                    <FieldError errors={errors} name="AEHUB_ELEVENLABS_MODEL" />
                </div>
            )}
        </Card>
    );
}

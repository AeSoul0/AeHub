/**
 * @file frontend/src/components/control-plane/voice/VoiceExtras.tsx
 * @description The last sections of the VOCE page: a preview of the saved
 * voice in its language (ADR-034, POST /api/voice/speak with preview=true),
 * and the speech models already on disk.
 */
"use client";

import { useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import { Field } from "@/components/ui/Field";
import { postJson } from "@/lib/api/client";
import type { Schemas } from "@/lib/api/types";
import { useLanguage, useText } from "@/lib/i18n";
import { playReply } from "@/lib/nucleo/audio";
import { formatBytes, type VoiceStatus } from "@/lib/nucleo/voice";

import { message, TEXT } from "./voiceText";

interface PreviewProps {
    /** The sample sentence in the language of the chosen voice. */
    sample: string;
    /** Unsaved changes: the preview speaks with the saved voice, so save first. */
    dirty: boolean;
    status: VoiceStatus | null;
    refreshStatus: () => Promise<void>;
}

export function PreviewCard({ sample, dirty, status, refreshStatus }: PreviewProps) {
    const t = useText(TEXT);
    // null: the sample sentence in the language of the chosen voice.
    const [previewText, setPreviewText] = useState<string | null>(null);
    const [previewing, setPreviewing] = useState(false);
    const [previewError, setPreviewError] = useState<string | null>(null);

    const preview = async () => {
        setPreviewing(true);
        setPreviewError(null);
        try {
            const spoken = await postJson<Schemas["SpokenPiece"]>("/api/voice/speak", {
                text: (previewText ?? "").trim() || sample,
                preview: true,
            });
            if (spoken.audio_base64) {
                await playReply(spoken.audio_base64, () => undefined);
            }
            void refreshStatus();
        } catch (err) {
            setPreviewError(message(err));
        } finally {
            setPreviewing(false);
        }
    };

    return (
        <Card as="section">
            <h2 className={styles.h2}>{t.preview}</h2>
            <div className={styles.filters}>
                <Field className={styles.grow}>
                    {t.sentence}
                    <input
                        value={previewText ?? sample}
                        maxLength={300}
                        onChange={(event) => setPreviewText(event.target.value)}
                    />
                </Field>
                <Button onClick={preview} disabled={previewing || dirty || !status?.enabled}>
                    {previewing ? t.speaking : t.listen}
                </Button>
            </div>
            <p className={styles.muted}>{dirty ? t.saveFirst : t.firstTime}</p>
            {previewError && (
                <p className={styles.error} role="alert">
                    {previewError}
                </p>
            )}
        </Card>
    );
}

/** The models on disk; `failed` when the backend did not say, so «none» is not claimed. */
export function DownloadedCard({
    status,
    failed = false,
}: {
    status: VoiceStatus | null;
    failed?: boolean;
}) {
    const lang = useLanguage();
    const t = TEXT[lang];
    return (
        <Card as="section">
            <h2 className={styles.h2}>{t.downloaded}</h2>
            {status && (status.downloaded.whisper.length || status.downloaded.piper.length) ? (
                <ul className={styles.lines}>
                    {status.downloaded.whisper.map((model) => (
                        <li key={`w-${model.name}`}>
                            <span>
                                {t.recognitionModel} · {model.name}
                            </span>
                            <b>{formatBytes(model.bytes, lang)}</b>
                        </li>
                    ))}
                    {status.downloaded.piper.map((model) => (
                        <li key={`p-${model.name}`}>
                            <span>
                                {t.piperModel} · {model.name}
                            </span>
                            <b>{formatBytes(model.bytes, lang)}</b>
                        </li>
                    ))}
                </ul>
            ) : (
                <p className={styles.muted}>{failed ? t.notKnown : t.none}</p>
            )}
        </Card>
    );
}

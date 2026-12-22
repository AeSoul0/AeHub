/**
 * @file frontend/src/app/control-plane/voice/page.tsx
 * @description Voice (F3, ADR-021, ADR-024): speech recognition model and
 * language, the voice of the replies (Piper on this computer or, optional,
 * ElevenLabs or SpaceXAI, ADR-038) and the language it speaks, a preview in that language
 * (ADR-034), the wake word (N2, ADR-041), the Piper voice browser (ADR-111) and
 * the speech models already on disk.
 *
 * Reads GET /api/voice and the "voice" group of GET /api/settings; saves
 * through PUT /api/settings (applied to the next sentence, no restart). The
 * ElevenLabs and SpaceXAI keys go to the OS keyring (PUT /api/desktop/secrets) and is
 *
 * Z2: each section is its own component in components/control-plane/voice/.
 */
"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import { useKeyStore } from "@/components/control-plane/DesktopKeys";
import SectionLinks from "@/components/control-plane/SectionLinks";
import PiperVoices from "@/components/control-plane/voice/PiperVoices";
import ReplyVoice from "@/components/control-plane/voice/ReplyVoice";
import { DownloadedCard, PreviewCard } from "@/components/control-plane/voice/VoiceExtras";
import { StatusBadge } from "@/components/control-plane/voice/VoiceParts";
import VoiceSettings from "@/components/control-plane/voice/VoiceSettings";
import { message, TEXT } from "@/components/control-plane/voice/voiceText";
import Button from "@/components/ui/Button";
import { LoadError } from "@/components/ui/LoadState";
import { getJson } from "@/lib/api/client";
import { useSettings } from "@/lib/api/settings";
import { useLanguage } from "@/lib/i18n";
import { issueText } from "@/lib/nucleo/models";
import {
    piperLanguage,
    previewText as sampleSentence,
    voiceChanges,
    voiceForm,
    type VoiceForm,
    type VoiceStatus,
} from "@/lib/nucleo/voice";
import SettingsLoadState from "@/components/control-plane/SettingsLoadState";
import { useDeferredLoad } from "@/lib/useDeferredLoad";

export default function VoicePage() {
    const lang = useLanguage();
    const t = TEXT[lang];
    const { view, error, refresh, save } = useSettings();
    const desktop = useKeyStore();
    const [status, setStatus] = useState<VoiceStatus | null>(null);
    // Why the state of the voice could not be read: said, never hidden.
    const [statusError, setStatusError] = useState<string | null>(null);
    const [form, setForm] = useState<VoiceForm | null>(null);
    const [errors, setErrors] = useState<Record<string, string>>({});
    const [note, setNote] = useState<string | null>(null);
    const [busy, setBusy] = useState(false);

    const saved = useMemo(() => (view ? voiceForm(view.settings) : null), [view]);
    const changes = useMemo(() => (saved && form ? voiceChanges(saved, form) : {}), [saved, form]);
    const dirty = Object.keys(changes).length > 0;

    const refreshStatus = useCallback(async () => {
        try {
            setStatus(await getJson<VoiceStatus>("/api/voice"));
            setStatusError(null);
        } catch (err) {
            setStatus(null);
            setStatusError(message(err));
        }
    }, []);

    useDeferredLoad(refreshStatus);

    // The form starts from the saved values, and again after each save.
    useEffect(() => {
        if (saved) {
            const reset = setTimeout(() => setForm(saved), 0);
            return () => clearTimeout(reset);
        }
    }, [saved]);

    const set = (name: keyof VoiceForm, value: string) => {
        setForm((current) => (current ? { ...current, [name]: value } : current));
        setNote(null);
    };

    const submit = async (event: React.FormEvent) => {
        event.preventDefault();
        if (!dirty) {
            return;
        }
        setBusy(true);
        const outcome = await save(changes);
        setBusy(false);
        setErrors(outcome.errors);
        setNote(outcome.ok ? t.saved : (outcome.message ?? t.notSaved));
        if (outcome.ok) {
            void refreshStatus();
        }
    };

    const sample = sampleSentence(
        form?.AEHUB_TTS_ENGINE === "elevenlabs"
            ? null
            : form?.AEHUB_TTS_ENGINE === "spacexai"
              ? form.AEHUB_SPACEXAI_LANGUAGE
              : form
                ? piperLanguage(form.AEHUB_TTS_VOICE)
                : null,
        lang
    );

    if (error || !view || !form) {
        return (
            <SettingsLoadState
                error={error}
                refresh={refresh}
                loading={t.loading}
                unavailable={t.unavailable}
            />
        );
    }

    const voiceIssues = view.issues.filter((issue) => issue.code.startsWith("voice"));
    const sections = { form, set, errors, status };

    return (
        <main className={styles.page}>
            <div className={styles.head}>
                <h1 className={styles.title}>{t.title}</h1>
                <StatusBadge status={status} />
            </div>

            <SectionLinks
                links={{
                    recognition: t.recognition,
                    "reply-voice": t.engine,
                    "piper-voices": t.piperVoices,
                    preview: t.preview,
                    "voice-models": t.downloaded,
                }}
            />

            {statusError && (
                <LoadError error={statusError} onRetry={() => void refreshStatus()}>
                    {t.statusUnavailable}
                </LoadError>
            )}

            {voiceIssues.map((issue) => (
                <p
                    key={issue.code}
                    className={issue.severity === "error" ? styles.error : styles.warn}
                >
                    {issueText(issue, lang)}
                </p>
            ))}

            <form onSubmit={submit} className={styles.stack} aria-label={t.form}>
                <div id="recognition" className={styles.stack}>
                    <VoiceSettings {...sections} />
                </div>

                <div id="reply-voice" className={styles.stack}>
                    <ReplyVoice
                        {...sections}
                        desktop={desktop}
                        busy={busy}
                        onBusy={setBusy}
                        onNote={setNote}
                        refreshStatus={refreshStatus}
                    />
                </div>

                <div className={styles.row}>
                    <Button type="submit" variant="go" disabled={busy || !dirty}>
                        {t.save}
                    </Button>
                    {dirty && <Button onClick={() => saved && setForm(saved)}>{t.cancel}</Button>}
                    {note && (
                        <span className={styles.muted} role="status">
                            {note}
                        </span>
                    )}
                </div>
            </form>

            <div id="piper-voices">
                <PiperVoices
                    chosen={form.AEHUB_TTS_VOICE}
                    saved={status?.tts.piper_voice}
                    onPick={(voice) => set("AEHUB_TTS_VOICE", voice)}
                    onChanged={() => void refreshStatus()}
                />
            </div>

            <div className={styles.grid}>
                <div id="preview">
                    <PreviewCard
                        sample={sample}
                        dirty={dirty}
                        status={status}
                        refreshStatus={refreshStatus}
                    />
                </div>
                <div id="voice-models">
                    <DownloadedCard status={status} failed={statusError !== null} />
                </div>
            </div>
        </main>
    );
}

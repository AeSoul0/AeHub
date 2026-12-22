/**
 * @file frontend/src/components/control-plane/voice/VoiceParts.tsx
 * @description The pieces the sections of the VOCE page share: the state of
 * the voice, the error of one setting, and the key of a cloud voice. The key
 * goes to the OS keyring (PUT /api/desktop/secrets) and is never shown
 * again; outside the desktop app it is added with the launcher.
 */
"use client";

import { useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import { Field } from "@/components/ui/Field";
import { ApiError, putJson } from "@/lib/api/client";
import { useText } from "@/lib/i18n";
import type { VoiceStatus } from "@/lib/nucleo/voice";

import { message, TEXT } from "./voiceText";

export function StatusBadge({ status }: { status: VoiceStatus | null }) {
    const t = useText(TEXT);
    if (!status) {
        return null;
    }
    if (!status.enabled) {
        return <Badge>{t.off}</Badge>;
    }
    if (status.missing.length) {
        return <Badge tone="warn">{t.missing(status.missing.join(", "))}</Badge>;
    }
    return <Badge tone="ok">{t.on}</Badge>;
}

interface KeyProps {
    name: "ELEVENLABS_API_KEY" | "XAI_API_KEY";
    label: string;
    isSet: boolean;
    /** The desktop app: the key is typed here, for its keyring. */
    desktop: boolean;
    busy: boolean;
    onBusy: (busy: boolean) => void;
    onNote: (note: string) => void;
    /** Read the state of the voice again, with the key saved. */
    onSaved: () => Promise<void>;
}

export function KeyField(props: KeyProps) {
    const { name, label, isSet, desktop, busy, onBusy, onNote, onSaved } = props;
    const t = useText(TEXT);
    const [key, setKey] = useState("");

    const save = async () => {
        if (!key.trim()) {
            return;
        }
        onBusy(true);
        try {
            await putJson("/api/desktop/secrets", { [name]: key.trim() });
            setKey("");
            onNote(t.keySaved);
            await onSaved();
        } catch (err) {
            onNote(err instanceof ApiError ? err.message : message(err));
        } finally {
            onBusy(false);
        }
    };

    return (
        <div className={styles.row}>
            <Badge tone={isSet ? "ok" : "warn"}>{isSet ? t.keySet : t.keyMissing}</Badge>
            {desktop ? (
                <>
                    <Field>
                        {label}
                        <input
                            type="password"
                            autoComplete="off"
                            value={key}
                            onChange={(event) => setKey(event.target.value)}
                        />
                    </Field>
                    <Button onClick={() => void save()} disabled={busy || !key.trim()}>
                        {t.saveKey}
                    </Button>
                </>
            ) : (
                !isSet && (
                    <span className={styles.muted}>
                        {t.addWith}{" "}
                        <code className={styles.mono}>python scripts/aehub.py setup</code>.
                    </span>
                )
            )}
        </div>
    );
}

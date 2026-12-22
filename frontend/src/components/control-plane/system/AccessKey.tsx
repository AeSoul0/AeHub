/**
 * @file frontend/src/components/control-plane/system/AccessKey.tsx
 * @description The access key of the SISTEMA page: where it comes from, and
 * its change, which closes every other session and shows the new key once.
 */
"use client";

import { useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import { postJson } from "@/lib/api/client";
import { type SystemView } from "@/lib/api/system";
import type { Schemas } from "@/lib/api/types";
import { useText } from "@/lib/i18n";

import { TEXT, message } from "./systemText";

export function AccessKey({ view }: { view: SystemView }) {
    const t = useText(TEXT);
    const [confirming, setConfirming] = useState(false);
    const [rotated, setRotated] = useState<Schemas["RotatedKey"] | null>(null);
    const [error, setError] = useState<string | null>(null);

    const rotate = async () => {
        setConfirming(false);
        setError(null);
        try {
            setRotated(
                await postJson<Schemas["RotatedKey"]>("/api/system/access-key/rotate", {
                    confirm: true,
                })
            );
        } catch (err) {
            setError(message(err));
        }
    };

    if (!view.access_key.can_rotate) {
        return (
            <Card>
                <p className={styles.muted}>
                    {t.keyFromEnv} (<span className={styles.mono}>AEHUB_SECRET_KEY</span>)
                    {t.keyFromEnvRest}
                </p>
            </Card>
        );
    }

    return (
        <Card>
            <p className={styles.muted}>{t.keyHelp}</p>
            {rotated ? (
                <Card amber role="status">
                    <p>{t.newKey}</p>
                    <pre className={styles.pre} data-testid="new-key">
                        {rotated.key}
                    </pre>
                    <p className={styles.muted}>{t.sessionsClosed(rotated.sessions_closed)}</p>
                    <p className={styles.muted}>{t.oldKeyGone}</p>
                </Card>
            ) : confirming ? (
                <div className={styles.row}>
                    <span className={styles.warn}>{t.confirmRotate}</span>
                    <Button variant="danger" onClick={() => void rotate()}>
                        {t.confirm}
                    </Button>
                    <Button variant="link" onClick={() => setConfirming(false)}>
                        {t.cancel}
                    </Button>
                </div>
            ) : (
                <div className={styles.row}>
                    <Button onClick={() => setConfirming(true)}>{t.rotate}</Button>
                </div>
            )}
            {error && <p className={styles.error}>{error}</p>}
        </Card>
    );
}

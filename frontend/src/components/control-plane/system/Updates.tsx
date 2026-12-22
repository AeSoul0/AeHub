/**
 * @file frontend/src/components/control-plane/system/Updates.tsx
 * @description The updates on the SISTEMA page: the desktop app installs
 * signed updates when you say yes; here the latest published version is
 * checked, and in the desktop app a newer one opens the app's own update
 * window (the backend tells the shell, app/desktop/shell.py).
 */
"use client";

import { useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import { postJson } from "@/lib/api/client";
import { type SystemView, type UpdateCheck } from "@/lib/api/system";
import { useText } from "@/lib/i18n";

import { TEXT, message } from "./systemText";

export function Updates({ view }: { view: SystemView }) {
    const t = useText(TEXT);
    const [check, setCheck] = useState<UpdateCheck | null>(null);
    const [busy, setBusy] = useState(false);

    const run = async () => {
        setBusy(true);
        try {
            setCheck(await postJson<UpdateCheck>("/api/system/updates/check", {}));
        } catch (err) {
            setCheck({
                current: null,
                latest: null,
                newer: null,
                published_at: null,
                notes: null,
                error: message(err),
            });
        } finally {
            setBusy(false);
        }
    };

    return (
        <Card>
            <p className={styles.muted}>{view.app.desktop ? t.updatesDesktop : t.updatesServer}</p>
            <div className={styles.row}>
                <Button disabled={busy} onClick={() => void run()}>
                    {busy ? t.checking : t.checkNow}
                </Button>
            </div>
            {check?.error && (
                <p className={styles.error}>
                    {t.checkFailed} {check.error}
                </p>
            )}
            {check && !check.error && (
                <p data-testid="update-result">
                    {check.newer === true
                        ? view.app.desktop
                            ? t.newerDesktop(check.latest, check.current)
                            : t.newer(check.latest, check.current)
                        : check.newer === false
                          ? t.latest(check.latest)
                          : t.published(check.latest)}
                </p>
            )}
            {check?.notes && <pre className={styles.pre}>{check.notes}</pre>}
        </Card>
    );
}

/**
 * @file frontend/src/app/control-plane/system/page.tsx
 * @description System (F9, ADR-030): the state of the engine and what it
 * runs on, the startup parameters read only, memory, desktop updates, the
 * flight recorder, the evals, the access key, the recent warnings and the
 * API's own pages (documentation, metrics, health; F10).
 *
 * Everything comes from /api/system (admin only). The evals run offline in
 * a child process of the backend; the page follows a run while it lasts.
 *
 * Z2: each section is its own component in components/control-plane/system/.
 */
"use client";

import { useCallback, useState } from "react";

import CommandTimings from "@/components/control-plane/CommandTimings";
import styles from "@/components/control-plane/control.module.css";
import { AccessKey } from "@/components/control-plane/system/AccessKey";
import { AccessDevices } from "@/components/control-plane/system/AccessDevices";
import { Backup } from "@/components/control-plane/system/Backup";
import { Evals } from "@/components/control-plane/system/Evals";
import { Logs } from "@/components/control-plane/system/Logs";
import { Section } from "@/components/control-plane/system/parts";
import { Recorder } from "@/components/control-plane/system/Recorder";
import {
    ApiPages,
    Memory,
    Startup,
    StatusCards,
} from "@/components/control-plane/system/SystemState";
import { message, TEXT } from "@/components/control-plane/system/systemText";
import { Updates } from "@/components/control-plane/system/Updates";
import Button from "@/components/ui/Button";
import { Loading, LoadError } from "@/components/ui/LoadState";
import { getJson } from "@/lib/api/client";
import type { SystemView } from "@/lib/api/system";
import { useText } from "@/lib/i18n";
import { useDeferredLoad } from "@/lib/useDeferredLoad";

export default function SystemPage() {
    const t = useText(TEXT);
    const [view, setView] = useState<SystemView | null>(null);
    const [error, setError] = useState<string | null>(null);

    const load = useCallback(async () => {
        try {
            setView(await getJson<SystemView>("/api/system"));
            setError(null);
        } catch (err) {
            setError(message(err));
        }
    }, []);

    useDeferredLoad(load);

    return (
        <main className={styles.page}>
            <div className={styles.head}>
                <h1 className={styles.title}>{t.title}</h1>
                <Button variant="link" onClick={() => void load()}>
                    {t.refresh}
                </Button>
                {view && (
                    <a className={styles.link} href="#api-title">
                        {t.sections.api}
                    </a>
                )}
            </div>

            {error && (
                <LoadError error={error} onRetry={() => void load()}>
                    {t.unavailable}
                </LoadError>
            )}
            {!view && !error && <Loading>{t.reading}</Loading>}

            {view && (
                <div className={styles.stack}>
                    <Section id="state-title" title={t.sections.state}>
                        <StatusCards view={view} />
                    </Section>
                    <Section id="timings-title" title={t.sections.timings}>
                        <CommandTimings />
                    </Section>
                    <Section id="memory-title" title={t.sections.memory}>
                        <Memory view={view} />
                    </Section>
                    <Section id="updates-title" title={t.sections.updates}>
                        <Updates view={view} />
                    </Section>
                    <Section id="recorder-title" title={t.sections.recorder}>
                        <Recorder />
                    </Section>
                    <Section id="evals-title" title={t.sections.evals}>
                        <Evals />
                    </Section>
                    <Section id="key-title" title={t.sections.key}>
                        <AccessKey view={view} />
                    </Section>
                    <Section id="devices-title" title={t.sections.devices}>
                        <AccessDevices />
                    </Section>
                    <Section id="backup-title" title={t.sections.backup}>
                        <Backup />
                    </Section>
                    <Section id="logs-title" title={t.sections.logs}>
                        <Logs />
                    </Section>
                    <Section id="startup-title" title={t.sections.startup}>
                        <Startup view={view} />
                    </Section>
                    <Section id="api-title" title={t.sections.api}>
                        <ApiPages />
                    </Section>
                </div>
            )}
        </main>
    );
}

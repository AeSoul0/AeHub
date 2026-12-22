/**
 * @file frontend/src/components/nucleo/LimitsChip.tsx
 * @description Compact view of the same provider limits shown on Usage, with models from each role.
 */
"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import {
    ProviderLine,
    readProviderLimits,
    type ProviderLimits,
} from "@/components/control-plane/ProviderLimitsCard";
import providerStyles from "@/components/control-plane/providers.module.css";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import { getJson } from "@/lib/api/client";
import type { Schemas } from "@/lib/api/types";
import { catalog, useLanguage } from "@/lib/i18n";
import { PROVIDER_LABELS } from "@/lib/nucleo/models";
import { useDocumentVisible } from "@/lib/useDocumentVisible";

import styles from "./top.module.css";

const TEXT = catalog("LimitsChip.TEXT", {
    en: {
        limits: "Limits",
        title: "Provider limits",
        noProviders: "No usage data available yet",
        unknown: "Remaining usage unavailable",
        refresh: "Refresh",
        refreshing: "Refreshing…",
        failed: "Could not update limits.",
        allUsage: "All providers and usage →",
    },
    it: {
        limits: "Limiti",
        title: "Limiti per provider",
        noProviders: "Nessun dato di utilizzo disponibile",
        unknown: "Quota residua non disponibile",
        refresh: "Aggiorna",
        refreshing: "Aggiorno…",
        failed: "Impossibile aggiornare i limiti.",
        allUsage: "Tutti i provider e l'utilizzo →",
    },
});

function configuredModels(view: Schemas["SettingsView"]) {
    const models = new Map<string, Set<string>>();
    for (const role of Object.values(view.roles ?? {})) {
        for (const target of role?.chain ?? []) {
            const colon = target.indexOf(":");
            if (colon < 1) continue;
            const provider = target.slice(0, colon);
            const names = models.get(provider) ?? new Set<string>();
            const model = target.slice(colon + 1);
            if (model) names.add(model);
            models.set(provider, names);
        }
    }
    return models;
}

export default function LimitsChip() {
    const lang = useLanguage();
    const t = TEXT[lang];
    const panel = useRef<HTMLDetailsElement>(null);
    const [limits, setLimits] = useState<ProviderLimits | null>(null);
    const [models, setModels] = useState(new Map<string, Set<string>>());
    const [refreshing, setRefreshing] = useState(false);
    const [failed, setFailed] = useState(false);
    const visible = useDocumentVisible();
    const request = useRef(0);

    const load = useCallback(async (refresh = false) => {
        const id = ++request.current;
        if (refresh) setRefreshing(true);
        const [quota, settings] = await Promise.allSettled([
            readProviderLimits(refresh),
            getJson<Schemas["SettingsView"]>("/api/settings"),
        ]);
        if (id !== request.current) return;
        setRefreshing(false);
        setFailed(quota.status === "rejected");
        if (quota.status === "fulfilled") setLimits(quota.value);
        if (settings.status === "fulfilled") setModels(configuredModels(settings.value));
    }, []);

    useEffect(() => {
        if (!visible) return;
        const first = setTimeout(() => void load(), 0);
        const next = setInterval(() => void load(), 60_000);
        return () => {
            clearTimeout(first);
            clearInterval(next);
        };
    }, [visible, load]);

    useEffect(() => {
        const close = (event: Event) => {
            const el = panel.current;
            if (el?.open && !el.contains(event.target as Node)) el.open = false;
        };
        document.addEventListener("pointerdown", close);
        document.addEventListener("focusin", close);
        return () => {
            document.removeEventListener("pointerdown", close);
            document.removeEventListener("focusin", close);
        };
    }, []);

    const reported = limits?.providers ?? [];
    const missing = [...models].filter(
        ([provider]) => !reported.some((row) => row.provider === provider)
    );
    return (
        <details
            ref={panel}
            className={styles.limits}
            onKeyDown={(event) => {
                if (event.key === "Escape" && event.currentTarget.open) {
                    event.stopPropagation();
                    event.currentTarget.open = false;
                    event.currentTarget.querySelector("summary")?.focus();
                }
            }}
        >
            <summary className={styles.chip}>{t.limits}</summary>
            <Card className={styles.menu}>
                <div className={styles.menuHead}>
                    <strong>{t.title}</strong>
                    <Button disabled={refreshing} onClick={() => void load(true)}>
                        {refreshing ? t.refreshing : t.refresh}
                    </Button>
                </div>
                <div className={styles.menuBody}>
                    {failed && <span role="alert">{t.failed}</span>}
                    {!failed && !limits && t.refreshing}
                    {limits && !reported.length && !missing.length && t.noProviders}
                    {reported.map((limit) => (
                        <ProviderLine
                            key={limit.provider}
                            limit={limit}
                            lang={lang}
                            models={[...(models.get(limit.provider) ?? [])]}
                        />
                    ))}
                    {missing.map(([provider, names]) => (
                        <div key={provider} className={providerStyles.details}>
                            <strong>
                                {(PROVIDER_LABELS[lang] as Record<string, string>)[provider] ??
                                    provider}
                            </strong>
                            <span>{[...names].join(", ")}</span>
                            <span>{t.unknown}</span>
                        </div>
                    ))}
                </div>
                <Link href="/control-plane/usage#provider-limits">{t.allUsage}</Link>
            </Card>
        </details>
    );
}

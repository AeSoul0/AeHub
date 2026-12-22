/**
 * @file frontend/src/components/control-plane/ProviderLimitsCard.tsx
 * @description What is left of each model provider in use (ADR-099), on
 * USAGE and in the Nucleo: the ChatGPT plan's five-hour and weekly windows, OpenRouter's
 * key credit, Anthropic's rate limits, or "not available" when the
 * provider has no official way to tell an app. Never a guessed number.
 *
 * The backend asks only official endpoints, with the keys in the keyring;
 * "Check again" asks them again instead of the minute-old answer.
 */
"use client";

import { useCallback, useEffect, useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import { getJson } from "@/lib/api/client";
import type { Schemas } from "@/lib/api/types";
import { errorMessage } from "@/lib/errors";
import { useLanguage } from "@/lib/i18n";
import { PROVIDER_LABELS } from "@/lib/nucleo/models";

import { clockTime } from "@/lib/time";

import providerStyles from "./providers.module.css";
import { LIMIT_TEXT as TEXT } from "./usage/providerLimitsText";

export type ProviderLimits = Schemas["ProviderLimits"];
type Limit = ProviderLimits["providers"][number];
type LimitWindow = Limit["windows"][number];

const TONE: Record<string, string> = {
    ok: "ok",
    unavailable: "",
    offline: "warn",
    limited: "warn",
    unexpected: "warn",
    unauthorized: "bad",
    signed_out: "bad",
};

function balanceText(balance: NonNullable<Limit["balance"]>, lang: "en" | "it") {
    const t = TEXT[lang];
    const { remaining, limit, used, used_month, currency } = balance;
    if (used == null && used_month == null && (remaining == null || limit == null)) return "";
    const money = new Intl.NumberFormat(lang, { style: "currency", currency }).format;
    const parts: string[] = [];
    if (remaining != null && limit != null) parts.push(t.credit(money(remaining), money(limit)));
    if (used != null) parts.push(t.creditUsed(money(used)));
    if (used_month != null) parts.push(t.creditMonth(money(used_month)));
    return parts.filter(Boolean).join(" · ");
}

function WindowLine({
    window,
    lang,
    named,
}: {
    window: LimitWindow;
    lang: "en" | "it";
    named: boolean;
}) {
    const t = TEXT[lang];
    const windowName =
        named || window.model ? window.name : t.window(window.name, window.window_minutes);
    const label = window.model ? `${window.model} · ${windowName}` : windowName;
    const percent =
        window.used_percent == null ? null : Math.min(100, Math.max(0, 100 - window.used_percent));
    const parts = [label];
    if (window.remaining != null && window.limit != null) {
        const count = new Intl.NumberFormat(lang).format;
        parts.push(t.left(count(window.remaining), count(window.limit)));
    } else if (percent != null) {
        parts.push(t.used(percent));
    }
    if (window.resets_in_seconds != null) {
        parts.push(t.resetsIn(window.resets_in_seconds));
    } else if (window.resets_at) {
        const at = clockTime(window.resets_at, lang);
        if (at) parts.push(t.resetsAt(at));
    }
    return (
        <div className={styles.stack} style={{ gap: 4 }}>
            <span className={styles.muted}>{parts.join(" · ")}</span>
            {percent != null && (
                <progress max={100} value={percent} aria-label={`${label}: ${t.used(percent)}`} />
            )}
        </div>
    );
}

function reasonText(limit: Limit, lang: "en" | "it"): string {
    const reasons = TEXT[lang].reason as Record<string, string>;
    return reasons[limit.reason] ?? reasons[limit.state] ?? "";
}

export function ProviderLine({
    limit,
    lang,
    models,
}: {
    limit: Limit;
    lang: "en" | "it";
    models?: string[];
}) {
    const t = TEXT[lang];
    const name =
        (PROVIDER_LABELS[lang] as Record<string, string>)[limit.provider] ?? limit.provider;
    const state = (t.state as Record<string, string>)[limit.state] ?? limit.state;
    const balance = limit.balance;
    const reason = models ? "" : reasonText(limit, lang);
    const checked = limit.at == null ? "" : clockTime(limit.at, lang);
    return (
        <div className={providerStyles.details} aria-label={name} role="group">
            <div className={providerStyles.line}>
                <strong>{name}</strong>
                <Badge tone={TONE[limit.state]}>{state}</Badge>
            </div>
            <span className={styles.help}>
                {[limit.kind === "plan" ? t.kind.plan : t.kind.credit, ...(models ?? [])].join(
                    " · "
                )}
            </span>
            {balance && <p className={styles.muted}>{balanceText(balance, lang)}</p>}
            {limit.kind !== "plan" && limit.windows.length > 0 && (
                <span className={styles.help}>{t.apiRates}</span>
            )}
            {limit.windows.map((window) => (
                <WindowLine
                    key={`${window.model ?? ""}:${window.name}`}
                    window={window}
                    lang={lang}
                    named={limit.provider === "gemini_plan"}
                />
            ))}
            {reason && <p className={limit.state === "ok" ? styles.help : styles.warn}>{reason}</p>}
            {(checked || limit.manage_url) && (
                <p className={providerStyles.line}>
                    {checked && <span className={styles.help}>{t.checkedAt(checked)}</span>}
                    {limit.manage_url && (
                        <a
                            className={styles.link}
                            href={limit.manage_url}
                            target="_blank"
                            rel="noreferrer"
                        >
                            {t.manage}
                        </a>
                    )}
                </p>
            )}
        </div>
    );
}

export function readProviderLimits(refresh = false) {
    return refresh
        ? getJson<ProviderLimits>("/api/settings/provider-limits?refresh=true")
        : getJson<ProviderLimits>("/api/settings/provider-limits");
}

export default function ProviderLimitsCard({ revision = 0 }: { revision?: number }) {
    const lang = useLanguage();
    const t = TEXT[lang];
    const [limits, setLimits] = useState<Limit[] | null>(null);
    const [note, setNote] = useState("");
    const [busy, setBusy] = useState(false);

    const load = useCallback(
        async (refresh: boolean) => {
            setBusy(true);
            try {
                const answer = await readProviderLimits(refresh);
                setLimits(answer.providers);
                setNote("");
            } catch (error) {
                const text = errorMessage(error);
                setNote(`${TEXT[lang].failed} ${text}`);
            } finally {
                setBusy(false);
            }
        },
        [lang]
    );

    useEffect(() => {
        const first = setTimeout(
            () => void load(revision > 0 || window.location.hash === "#provider-limits"),
            0
        );
        return () => clearTimeout(first);
    }, [load, revision]);

    return (
        <Card as="section" id="provider-limits" aria-label={t.title}>
            <h2 className={styles.h2}>{t.title}</h2>
            <p className={styles.help}>{t.help}</p>
            {limits && limits.length === 0 && <p className={styles.muted}>{t.none}</p>}
            <div className={providerStyles.list}>
                {limits?.map((limit) => (
                    <ProviderLine key={limit.provider} limit={limit} lang={lang} />
                ))}
            </div>
            {note && (
                <p className={styles.warn} role="alert">
                    {note}
                </p>
            )}
            <div className={styles.row}>
                <Button disabled={busy} onClick={() => void load(true)}>
                    {t.refresh}
                </Button>
            </div>
        </Card>
    );
}

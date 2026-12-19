/**
 * @file frontend/src/app/control-plane/usage/page.tsx
 * @description USAGE (roadmap point 7): in one place, what is left with each
 * provider as the provider itself reports it (the limits card, ADR-099,
 * which was on SETTINGS) and what ÆHub has used of each provider and model,
 * measured from its runs (GET /api/runs/stats). Each part can be read again
 * and says when it was read. Nothing is guessed: a provider or a price that
 * is not known says so.
 */
"use client";

import { useCallback, useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import ProviderLimitsCard from "@/components/control-plane/ProviderLimitsCard";
import ModelUsageTable from "@/components/control-plane/usage/ModelUsageTable";
import { USAGE_TEXT } from "@/components/control-plane/usage/usageText";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import { Field } from "@/components/ui/Field";
import { LoadError, Loading } from "@/components/ui/LoadState";
import { getJson } from "@/lib/api/client";
import type { Schemas } from "@/lib/api/types";
import { useLanguage, useText } from "@/lib/i18n";
import { usd } from "@/lib/nucleo/runMeters";
import { errorMessage } from "@/lib/errors";
import { clockTime } from "@/lib/time";
import { useDeferredLoad } from "@/lib/useDeferredLoad";

type RunStats = Schemas["RunStats"];

/** The periods offered, in days. */
const PERIODS = [1, 7, 30, 90] as const;

export default function UsagePage() {
    const t = useText(USAGE_TEXT);
    const lang = useLanguage();
    const [days, setDays] = useState<(typeof PERIODS)[number]>(30);
    const [stats, setStats] = useState<RunStats | null>(null);
    const [error, setError] = useState("");
    const [busy, setBusy] = useState(false);

    const load = useCallback(async () => {
        setBusy(true);
        try {
            setStats(await getJson<RunStats>(`/api/runs/stats?days=${days}`));
            setError("");
        } catch (err) {
            setError(errorMessage(err));
        } finally {
            setBusy(false);
        }
    }, [days]);

    useDeferredLoad(load);

    const budget = stats?.budget;
    return (
        <main className={styles.page}>
            <div className={styles.head}>
                <h1 className={styles.title}>{t.title}</h1>
            </div>
            <p className={styles.help}>{t.intro}</p>

            <ProviderLimitsCard />

            <Card as="section" aria-labelledby="usage-used">
                <h2 id="usage-used" className={styles.h2}>
                    {t.used} <span>{t.lastDays(days)}</span>
                </h2>
                <p className={styles.help}>{t.usedHelp}</p>
                <div className={styles.row}>
                    <Field>
                        {t.days}
                        <select
                            value={days}
                            disabled={busy}
                            onChange={(event) =>
                                setDays(Number(event.target.value) as (typeof PERIODS)[number])
                            }
                        >
                            {PERIODS.map((period) => (
                                <option key={period} value={period}>
                                    {t.lastDays(period)}
                                </option>
                            ))}
                        </select>
                    </Field>
                    <Button disabled={busy} onClick={load}>
                        {t.refresh}
                    </Button>
                    {stats && clockTime(stats.read_at, lang) && (
                        <span className={styles.help}>
                            {t.readAt(clockTime(stats.read_at, lang))}
                        </span>
                    )}
                </div>
                {error ? (
                    <LoadError error={error} onRetry={load}>
                        {t.loadFailed}
                    </LoadError>
                ) : !stats ? (
                    <Loading />
                ) : (
                    <>
                        <ModelUsageTable rows={stats.usage_by_model} />
                        <p className={styles.help}>
                            {budget && budget.month_spent != null
                                ? t.month(usd(budget.month_spent), usd(budget.monthly_budget))
                                : t.monthUnread}
                        </p>
                    </>
                )}
            </Card>
        </main>
    );
}

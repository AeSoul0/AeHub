/**
 * @file frontend/src/components/control-plane/runs/RunsBudget.tsx
 * @description The budget on the RUN page: the month's spending against the
 * monthly budget, and the limits every run has (cost, time, failed tool
 * calls, modified files).
 */
"use client";

import styles from "@/components/control-plane/control.module.css";
import { MeterRow } from "@/components/control-plane/RunMeters";
import runsStyles from "@/components/control-plane/runs.module.css";
import { TEXT } from "@/components/control-plane/runs/runsText";
import Card from "@/components/ui/Card";
import { useText } from "@/lib/i18n";
import { duration, usd } from "@/lib/nucleo/runMeters";
import { type LiveView } from "@/lib/nucleo/runTypes";

import type { RunStats } from "./types";

export default function RunsBudget({ stats, live }: { stats: RunStats; live: LiveView | null }) {
    const t = useText(TEXT);
    const budget = stats.budget;
    const spentRatio =
        budget.month_spent !== null && budget.monthly_budget > 0
            ? Math.min(1, budget.month_spent / budget.monthly_budget)
            : 0;
    return (
        <section className={styles.section} aria-labelledby="budget-title">
            <h2 id="budget-title" className={styles.h2}>
                BUDGET <span>{budget.period}</span>
            </h2>
            <Card>
                <ul className={runsStyles.meters}>
                    <MeterRow
                        label={t.spent}
                        width={`${spentRatio * 100}%`}
                        level={spentRatio >= 1 ? "over" : spentRatio >= 0.8 ? "warn" : "ok"}
                    >
                        {budget.month_spent === null ? "-" : usd(budget.month_spent)} /{" "}
                        {usd(budget.monthly_budget)}
                    </MeterRow>
                </ul>
                <p className={styles.muted}>
                    {t.perRun(usd(budget.max_run_cost))}
                    {live?.limits && (
                        <>
                            {" · "}
                            {t.activeTime}{" "}
                            {live.limits.max_run_seconds > 0
                                ? duration(live.limits.max_run_seconds)
                                : t.noLimit}
                            {" · "}
                            {t.failedTools} {live.limits.max_failed_tool_calls || t.noLimit}
                            {" · "}
                            {t.modifiedFiles} {live.limits.max_files_modified || t.noLimit}
                        </>
                    )}
                </p>
                {stats?.cost_estimated && <p className={styles.warn}>{t.estimated}</p>}
            </Card>
        </section>
    );
}

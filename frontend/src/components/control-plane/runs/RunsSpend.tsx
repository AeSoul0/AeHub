/**
 * @file frontend/src/components/control-plane/runs/RunsSpend.tsx
 * @description The spending of the last days on the RUN page: the inferences
 * per day by model, the cost by role and by model, and the failed tool
 * calls by tool.
 */
"use client";

import styles from "@/components/control-plane/control.module.css";
import { TEXT } from "@/components/control-plane/runs/runsText";
import Card from "@/components/ui/Card";
import { useText } from "@/lib/i18n";
import { usd } from "@/lib/nucleo/runMeters";

import type { RunStats } from "./types";

export default function RunsSpend({ stats }: { stats: RunStats }) {
    const t = useText(TEXT);
    return (
        <section className={styles.section} aria-labelledby="spend-title">
            <h2 id="spend-title" className={styles.h2}>
                {t.spend} <span>{t.lastDays(stats.days)}</span>
            </h2>
            <div className={styles.grid}>
                {(
                    [
                        [t.byRole, stats.cost_by_role],
                        [t.byModel, stats.cost_by_model],
                    ] as const
                ).map(([title, costs]) => (
                    <Card key={title}>
                        <h3 className={styles.h2}>{title}</h3>
                        {Object.keys(costs).length === 0 ? (
                            <p className={styles.muted}>{t.noSpend}</p>
                        ) : (
                            <ul className={styles.lines}>
                                {Object.entries(costs).map(([name, cost]) => (
                                    <li key={name}>
                                        {name} <b>{usd(cost)}</b>
                                    </li>
                                ))}
                            </ul>
                        )}
                    </Card>
                ))}
                <Card>
                    <h3 className={styles.h2}>
                        {t.failedTitle} <span>{stats.failed_tool_calls.total}</span>
                    </h3>
                    {stats.failed_tool_calls.total === 0 ? (
                        <p className={styles.muted}>{t.noFailed}</p>
                    ) : (
                        <ul className={styles.lines}>
                            {Object.entries(stats.failed_tool_calls.by_tool).map(
                                ([tool, count]) => (
                                    <li key={tool}>
                                        {tool} <b>{count}</b>
                                    </li>
                                )
                            )}
                        </ul>
                    )}
                </Card>
                <Card>
                    <h3 className={styles.h2}>{t.inferences}</h3>
                    {Object.keys(stats.inferences_per_day).length === 0 ? (
                        <p className={styles.muted}>{t.noInferences}</p>
                    ) : (
                        <ul className={styles.lines}>
                            {Object.entries(stats.inferences_per_day).map(([day, models]) => (
                                <li key={day}>
                                    {day}{" "}
                                    <b>
                                        {Object.entries(models)
                                            .map(([model, count]) => `${model} ×${count}`)
                                            .join(", ")}
                                    </b>
                                </li>
                            ))}
                        </ul>
                    )}
                </Card>
            </div>
        </section>
    );
}

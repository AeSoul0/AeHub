/**
 * @file frontend/src/components/control-plane/usage/ModelUsageTable.tsx
 * @description What ÆHub asked of each provider and model over a period
 * (roadmap point 7): calls, tokens and cost as measured from the runs. A
 * plan's model costs the plan; a model without a configured price shows
 * "price unknown" instead of the estimate the budget used.
 */
"use client";

import styles from "@/components/control-plane/control.module.css";
import DataTable from "@/components/control-plane/DataTable";
import type { Schemas } from "@/lib/api/types";
import { useLanguage, useText } from "@/lib/i18n";
import { PROVIDER_LABELS } from "@/lib/nucleo/models";
import { localTime, usd } from "@/lib/nucleo/runMeters";

import { USAGE_TEXT } from "./usageText";

type ModelUsage = Schemas["ModelUsage"];

export function costOf(row: ModelUsage, t: { inPlan: string; unknownPrice: string }): string {
    if (row.plan) return t.inPlan;
    if (!row.priced) return t.unknownPrice;
    return usd(row.cost);
}

export default function ModelUsageTable({ rows }: { rows: ModelUsage[] }) {
    const t = useText(USAGE_TEXT);
    const lang = useLanguage();
    const tokens = new Intl.NumberFormat(lang);
    const labels = PROVIDER_LABELS[lang] as Record<string, string>;

    if (rows.length === 0) return <p className={styles.muted}>{t.none}</p>;
    return (
        <DataTable
            scope="col"
            headings={[t.provider, t.model, t.calls, t.tokens, t.cost, t.lastUsed]}
        >
            <tbody>
                {rows.map((row) => (
                    <tr key={`${row.provider ?? ""}:${row.model}`}>
                        <td>
                            {row.provider ? (labels[row.provider] ?? row.provider) : t.notAvailable}
                        </td>
                        <td>{row.model}</td>
                        <td>{tokens.format(row.calls)}</td>
                        <td>
                            {tokens.format(row.input_tokens)} / {tokens.format(row.total_tokens)}
                        </td>
                        <td>{costOf(row, t)}</td>
                        <td>{row.last_at ? localTime(row.last_at, lang) : t.notAvailable}</td>
                    </tr>
                ))}
            </tbody>
        </DataTable>
    );
}

/**
 * @file frontend/src/components/control-plane/PlanLimits.tsx
 * @description Usage windows and refusal notices shared by Claude Code and ChatGPT.
 */
import type { ReactNode } from "react";
import styles from "@/components/control-plane/control.module.css";
import type { Schemas } from "@/lib/api/types";
import type { Lang } from "@/lib/i18n";
import { hourMinute } from "@/lib/time";

import limitStyles from "./planLimits.module.css";

type Plan = Schemas["ClaudeCodeStatus"] | Schemas["ChatGPTPlan"];
type Window = Plan["windows"][number];
interface LimitText {
    limits: string;
    limitsHelp: string;
    limit: Record<string, (at: string) => string>;
    window: (minutes: number | null) => string;
    used: (percent: number) => string;
    resets: (seconds: number) => string;
    reportedAt: (at: string) => string;
}

function planTime(seconds: number, lang: string): string {
    return hourMinute(new Date(seconds * 1000), lang);
}

function UsageWindow({
    window,
    text: t,
    missing,
}: {
    window: Window;
    text: LimitText;
    missing: "zero" | "dash";
}) {
    const percent = window.used_percent ?? 0;
    // Claude's weekly windows per model (seven_day_sonnet, seven_day_opus).
    const model = /_(sonnet|opus)$/.exec(window.name)?.[1];
    const label =
        t.window(window.window_minutes) +
        (model ? ` · ${model[0].toUpperCase()}${model.slice(1)}` : "");
    const known = window.used_percent != null || missing === "zero";
    // The bar warns before the plan does: amber from 75%, red from 90%.
    const level = percent >= 90 ? "high" : percent >= 75 ? "warn" : undefined;
    return (
        <div className={limitStyles.window} data-level={level}>
            <span className={limitStyles.name}>{label}</span>
            <span className={limitStyles.used}>{known ? t.used(percent) : "—"}</span>
            <progress
                className={limitStyles.meter}
                max={100}
                value={percent}
                aria-label={`${label}: ${known ? t.used(percent) : "—"}`}
            />
            {window.resets_in_seconds != null && (
                <span className={limitStyles.resets}>{t.resets(window.resets_in_seconds)}</span>
            )}
        </div>
    );
}

interface Props {
    status: Plan;
    provider: "chatgpt" | "claude-code";
    lang: Lang;
    text: LimitText;
    manage: ReactNode;
}

export default function PlanLimits({ provider, status, lang, text: t, manage }: Props) {
    // ChatGPT shows zero when a window comes without its usage, Claude a dash.
    const missing = provider === "chatgpt" ? "zero" : "dash";
    return (
        <div className={limitStyles.limits}>
            <div className={limitStyles.head}>
                <h3 className={styles.h2}>{t.limits}</h3>
                {status.windows_at && (
                    <span className={limitStyles.resets}>
                        {t.reportedAt(planTime(status.windows_at, lang))}
                    </span>
                )}
            </div>
            {status.limit && (
                <p className={styles.warn} role="alert">
                    {t.limit[status.limit.kind]?.(planTime(status.limit.at, lang)) ??
                        status.limit.code}{" "}
                    {manage}
                </p>
            )}
            {status.windows.length > 0 && (
                <div className={limitStyles.windows}>
                    {status.windows.map((window) => (
                        <UsageWindow key={window.name} window={window} text={t} missing={missing} />
                    ))}
                </div>
            )}
            <p className={styles.help}>
                {t.limitsHelp} {!status.limit && manage}
            </p>
        </div>
    );
}

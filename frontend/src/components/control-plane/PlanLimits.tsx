/**
 * @file frontend/src/components/control-plane/PlanLimits.tsx
 * @description Usage windows and refusal notices shared by Claude Code and ChatGPT.
 */
import type { ReactNode } from "react";
import styles from "@/components/control-plane/control.module.css";
import type { Schemas } from "@/lib/api/types";
import type { Lang } from "@/lib/i18n";
import { hourMinute } from "@/lib/time";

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
    return (
        <div className={styles.stack} style={{ gap: 4 }}>
            <span className={styles.muted}>
                {label} ·{" "}
                {window.used_percent == null && missing === "dash" ? "—" : t.used(percent)}
                {window.resets_in_seconds != null && ` · ${t.resets(window.resets_in_seconds)}`}
            </span>
            <progress
                className={styles.meter}
                max={100}
                value={percent}
                aria-label={`${label}: ${t.used(percent)}`}
            />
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
    // ChatGPT groups reported windows and shows zero when usage is absent.
    // Claude displays a dash and may have a report time with no windows.
    const chatGPT = provider === "chatgpt";
    const windows = (
        <>
            {status.windows.map((window) => (
                <UsageWindow
                    key={window.name}
                    window={window}
                    text={t}
                    missing={chatGPT ? "zero" : "dash"}
                />
            ))}
            {status.windows_at && (
                <span className={styles.help}>
                    {t.reportedAt(planTime(status.windows_at, lang))}
                </span>
            )}
        </>
    );
    return (
        <>
            <h3 className={styles.h2}>{t.limits}</h3>
            {status.limit && (
                <p className={styles.warn} role="alert">
                    {t.limit[status.limit.kind]?.(planTime(status.limit.at, lang)) ??
                        status.limit.code}{" "}
                    {manage}
                </p>
            )}
            {chatGPT
                ? status.windows.length > 0 && <div className={styles.stack}>{windows}</div>
                : windows}
            <p className={styles.help}>
                {t.limitsHelp} {!status.limit && manage}
            </p>
        </>
    );
}

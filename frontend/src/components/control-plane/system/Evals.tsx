/**
 * @file frontend/src/components/control-plane/system/Evals.tsx
 * @description The evals on the SISTEMA page: run offline in a child process
 * of the backend, followed while they last, then their metrics, regressions
 * and failed cases.
 */
"use client";

import React, { useCallback, useEffect, useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import { getJson, postJson } from "@/lib/api/client";
import { evalStatus, METRIC_LABELS, metricText, type EvalState } from "@/lib/api/system";
import { useLanguage } from "@/lib/i18n";
import { localTime } from "@/lib/nucleo/runMeters";

import { EVAL_POLL_MS, TEXT, message } from "./systemText";
import { useDeferredLoad } from "@/lib/useDeferredLoad";

export function Evals() {
    const lang = useLanguage();
    const t = TEXT[lang];
    const [state, setState] = useState<EvalState | null>(null);
    const [error, setError] = useState<string | null>(null);

    const load = useCallback(async () => {
        try {
            setState(await getJson<EvalState>("/api/system/evals"));
        } catch (err) {
            setError(message(err));
        }
    }, []);

    useDeferredLoad(load);

    useEffect(() => {
        if (state?.status !== "running") {
            return;
        }
        const timer = setInterval(() => void load(), EVAL_POLL_MS);
        return () => clearInterval(timer);
    }, [state?.status, load]);

    const start = async () => {
        setError(null);
        try {
            setState(await postJson<EvalState>("/api/system/evals", {}));
        } catch (err) {
            setError(message(err));
        }
    };

    const badge = state ? evalStatus(state.status, lang) : null;
    const failed = state?.cases.filter((item) => !item.passed) ?? [];

    return (
        <Card>
            <div className={styles.row}>
                {badge && (
                    <Badge tone={badge.tone || undefined} data-testid="eval-status">
                        {badge.label}
                    </Badge>
                )}
                <Button
                    disabled={!state || state.status === "running"}
                    onClick={() => void start()}
                >
                    {state?.status === "running" ? t.running : t.startEvals}
                </Button>
            </div>
            <p className={styles.help}>
                {t.evalsHelp} {state?.baseline ? t.baseline : t.noBaseline}
            </p>
            {error && <p className={styles.error}>{error}</p>}
            {state?.error && <pre className={`${styles.pre} ${styles.error}`}>{state.error}</pre>}
            {state?.finished_at && (
                <p className={styles.muted}>
                    {t.finished(
                        localTime(state.finished_at, lang),
                        state.cases.length - failed.length,
                        state.cases.length
                    )}
                </p>
            )}
            {state && Object.keys(state.metrics).length > 0 && (
                <dl className={styles.facts} aria-label={t.metrics}>
                    {Object.entries(state.metrics).map(([name, value]) => (
                        <React.Fragment key={name}>
                            <dt>{METRIC_LABELS[lang][name] ?? name}</dt>
                            <dd className={styles.mono}>{metricText(name, value, lang)}</dd>
                        </React.Fragment>
                    ))}
                </dl>
            )}
            {state && state.problems.length > 0 && (
                <ul className={styles.lines} aria-label={t.regressions}>
                    {state.problems.map((problem) => (
                        <li key={problem} className={styles.error}>
                            {problem}
                        </li>
                    ))}
                </ul>
            )}
            {failed.length > 0 && (
                <ul className={styles.lines} aria-label={t.failedCases}>
                    {failed.map((item) => (
                        <li key={item.id}>
                            <span className={styles.mono}>{item.id}</span>
                            {item.critical && <Badge tone="bad">{t.critical}</Badge>}
                            {item.failures.length > 0 && (
                                <span className={styles.sub}>{item.failures.join(" · ")}</span>
                            )}
                        </li>
                    ))}
                </ul>
            )}
        </Card>
    );
}

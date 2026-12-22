/**
 * @file frontend/src/components/nucleo/EngineLog.tsx
 * @description The engine's events in the right pane of the Nucleo, newest
 * at the bottom and kept in view: the time, the event, the risk of a tool
 * and a short detail.
 */
"use client";

import type { LogLine } from "@/lib/nucleo/engine";
import { useText } from "@/lib/i18n";

import { TEXT } from "./nucleoText";
import { useStickToBottom } from "./useStickToBottom";
import styles from "./stream.module.css";

export default function EngineLog({ log }: { log: LogLine[] }) {
    const t = useText(TEXT);
    const list = useStickToBottom(log.length);
    return (
        <ol className={styles.stream} ref={list}>
            {log.length === 0 ? (
                <li className={styles.empty}>{t.emptyLog}</li>
            ) : (
                log.map((line) => (
                    <li key={line.id} className={`${styles.ev} rise`} data-k={line.kind}>
                        <time>{line.at}</time>
                        <div className={styles.evBody}>
                            <span className={styles.evName}>{line.name}</span>
                            {line.risk && (
                                <span
                                    className={`${styles.risk} ${line.risk === "HIGH" ? styles.riskHigh : ""}`}
                                >
                                    {line.risk}
                                </span>
                            )}
                            {line.detail && <span className={styles.evDetail}>{line.detail}</span>}
                        </div>
                    </li>
                ))
            )}
        </ol>
    );
}

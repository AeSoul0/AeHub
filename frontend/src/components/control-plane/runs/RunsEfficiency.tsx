/**
 * @file frontend/src/components/control-plane/runs/RunsEfficiency.tsx
 * @description What ADR-087 saved on the RUN page, measured from the runs'
 * own usage: the share of the input read back from the providers' prompt
 * cache and the money it saved net of the writes, and how full the models'
 * context windows got, with the runs that compacted their conversation, and
 * how often the Critic accepted the first answer on short and on long tasks
 * (the terse style's open question).
 */
"use client";

import styles from "@/components/control-plane/control.module.css";
import { MeterRow } from "@/components/control-plane/RunMeters";
import runsStyles from "@/components/control-plane/runs.module.css";
import Card from "@/components/ui/Card";
import { catalog, useText } from "@/lib/i18n";
import { usd } from "@/lib/nucleo/runMeters";

import type { RunStats } from "./types";

const TEXT = catalog("RunsEfficiency.TEXT", {
    en: {
        title: "EFFICIENCY",
        cache: "Prompt cache",
        cacheDetail: (read: string, written: string, input: string) =>
            `${read} of ${input} input tokens read from the cache, ${written} written to it`,
        saved: (amount: string) => `saved ${amount}, net of the writes`,
        context: "Context window",
        contextDetail: (average: string, peak: string, runs: number) =>
            `average ${average}, highest ${peak}, over ${runs} runs`,
        compacted: (runs: number, at: string) =>
            `${runs} conversations compacted after a task past ${at}`,
        nothing: "No model call measured yet.",
        firstTry: "Accepted at the first answer",
        firstTryDetail: (short: string, shortRuns: number, long: string, longRuns: number) =>
            `short tasks ${short} of ${shortRuns}, long tasks ${long} of ${longRuns}`,
        terse: (on: boolean): string => (on ? "terse style on" : "terse style off"),
    },
    it: {
        title: "EFFICIENZA",
        cache: "Cache del prompt",
        cacheDetail: (read: string, written: string, input: string) =>
            `${read} di ${input} token in ingresso letti dalla cache, ${written} scritti`,
        saved: (amount: string) => `risparmiati ${amount}, al netto delle scritture`,
        context: "Finestra di contesto",
        contextDetail: (average: string, peak: string, runs: number) =>
            `media ${average}, massimo ${peak}, su ${runs} run`,
        compacted: (runs: number, at: string) =>
            `${runs} conversazioni compattate dopo un compito oltre il ${at}`,
        nothing: "Ancora nessuna chiamata al modello misurata.",
        firstTry: "Accettate alla prima risposta",
        firstTryDetail: (short: string, shortRuns: number, long: string, longRuns: number) =>
            `compiti brevi ${short} su ${shortRuns}, compiti lunghi ${long} su ${longRuns}`,
        terse: (on: boolean): string => (on ? "stile asciutto acceso" : "stile asciutto spento"),
    },
});

const percent = (value: number) => `${Math.round(value * 100)}%`;
const count = (value: number) => value.toLocaleString();

export default function RunsEfficiency({ stats }: { stats: RunStats }) {
    const t = useText(TEXT);
    const e = stats.efficiency;
    const level = (fill: number) => (fill >= 1 ? "over" : fill >= e.compact_at ? "warn" : "ok");
    return (
        <section className={styles.section} aria-labelledby="efficiency-title">
            <h2 id="efficiency-title" className={styles.h2}>
                {t.title}
            </h2>
            <Card>
                {e.input_tokens === 0 && e.runs_measured === 0 ? (
                    <p className={styles.muted}>{t.nothing}</p>
                ) : (
                    <ul
                        className={`${runsStyles.meters} ${runsStyles.long}`}
                        data-testid="efficiency"
                    >
                        <MeterRow
                            label={t.cache}
                            width={percent(Math.min(1, e.cache_hit_ratio))}
                            level="ok"
                        >
                            {percent(e.cache_hit_ratio)} · {t.saved(usd(e.cache_saved))}
                        </MeterRow>
                        <MeterRow
                            label={t.context}
                            width={percent(Math.min(1, e.average_context_fill))}
                            level={level(e.peak_context_fill)}
                        >
                            {t.contextDetail(
                                percent(e.average_context_fill),
                                percent(e.peak_context_fill),
                                e.runs_measured
                            )}
                        </MeterRow>
                        {e.short_runs + e.long_runs > 0 && (
                            <MeterRow
                                label={t.firstTry}
                                width={percent(e.long_runs ? e.long_first_try : e.short_first_try)}
                                level={
                                    e.long_runs > 0 && e.long_first_try < e.short_first_try - 0.2
                                        ? "warn"
                                        : "ok"
                                }
                                data-testid="first-try"
                            >
                                {t.firstTryDetail(
                                    percent(e.short_first_try),
                                    e.short_runs,
                                    percent(e.long_first_try),
                                    e.long_runs
                                )}
                                {" · "}
                                {t.terse(e.terse_style)}
                            </MeterRow>
                        )}
                    </ul>
                )}
                <p className={styles.muted}>
                    {t.cacheDetail(
                        count(e.cache_read_tokens),
                        count(e.cache_write_tokens),
                        count(e.input_tokens)
                    )}
                    {" · "}
                    {t.compacted(e.runs_compacted, percent(e.compact_at))}
                </p>
            </Card>
        </section>
    );
}

/**
 * @file frontend/src/components/control-plane/CommandTimings.tsx
 * @description How long the commands take, by class (Z1, ADR-048): for
 * instant commands, simple answers, answers with tools and agentic tasks,
 * the median and the 95th percentile of the whole command and of the first
 * thing shown, against the time each class promises. From
 * GET /api/system/timings, kept in memory since the backend started.
 *
 * Z6 (ADR-066): under the table, the voice: from the end of a spoken command
 * to the first word read back, against its promise of 2 s.
 */
"use client";

import { useCallback, useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import DataTable from "./DataTable";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import { getJson } from "@/lib/api/client";
import { seconds } from "@/lib/duration";
import type { Schemas } from "@/lib/api/types";
import { catalog, useText } from "@/lib/i18n";
import { errorMessage } from "@/lib/errors";
import { useDeferredLoad } from "@/lib/useDeferredLoad";

export type RequestClass = keyof Schemas["ClassesTimings"];

export type ClassTimings = Schemas["ClassTimings"];

export type TimingsView = Schemas["TimingsView"];

const ORDER: RequestClass[] = ["instant", "simple", "tools", "agentic"];

const TEXT = catalog("CommandTimings.TEXT", {
    en: {
        help: "Since the backend started, the last {kept} commands at most: the median and, after the slash, the time 95 commands in 100 stay under.",
        none: "No command yet since the backend started.",
        refresh: "Refresh",
        caption: "Response times by kind of request",
        kind: "Request",
        count: "Commands",
        visible: "First sign",
        total: "Whole command",
        phases: "Model · Critic · tools",
        promise: "Promise",
        state: "State",
        classes: {
            instant: "Instant (no model)",
            simple: "Simple answer",
            tools: "With tools",
            agentic: "Agentic (plan)",
        },
        within: "kept",
        outside: "over",
        noData: "no data",
        failed: "{n} failed",
        visibleWithin: "sign within {s}",
        totalWithin: "done within {s}",
        dash: "—",
        voice: "Voice, from the end of your sentence to the first word read back",
        voiceNone: "no spoken command yet",
        voiceLine: "{n} spoken commands: {pair}; promise within {s}",
    },
    it: {
        help: "Da quando il backend è partito, al massimo gli ultimi {kept} comandi: la mediana e, dopo la barra, il tempo sotto cui stanno 95 comandi su 100.",
        none: "Ancora nessun comando da quando il backend è partito.",
        refresh: "Aggiorna",
        caption: "Tempi delle risposte per tipo di richiesta",
        kind: "Richiesta",
        count: "Comandi",
        visible: "Primo segno",
        total: "Comando intero",
        phases: "Modello · Critic · strumenti",
        promise: "Promessa",
        state: "Stato",
        classes: {
            instant: "Istantanea (senza modello)",
            simple: "Risposta semplice",
            tools: "Con strumenti",
            agentic: "Agentica (piano)",
        },
        within: "rispettata",
        outside: "superata",
        noData: "nessun dato",
        failed: "{n} falliti",
        visibleWithin: "segno entro {s}",
        totalWithin: "fine entro {s}",
        dash: "—",
        voice: "Voce, dalla fine della tua frase alla prima parola letta",
        voiceNone: "ancora nessun comando a voce",
        voiceLine: "{n} comandi a voce: {pair}; promessa entro {s}",
    },
});

export default function CommandTimings() {
    const t = useText(TEXT);
    const [view, setView] = useState<TimingsView | null>(null);
    const [error, setError] = useState<string | null>(null);

    const load = useCallback(async () => {
        try {
            setView(await getJson<TimingsView>("/api/system/timings"));
            setError(null);
        } catch (err) {
            setError(errorMessage(err));
        }
    }, []);

    useDeferredLoad(load);

    const pair = (median: number | null, p95: number | null) =>
        median === null ? t.dash : `${seconds(median, t.dash)} / ${seconds(p95, t.dash)}`;

    return (
        <Card>
            <div className={styles.row}>
                <p className={styles.muted}>
                    {t.help.replace("{kept}", String(view?.kept ?? 500))}
                </p>
                <Button variant="link" onClick={() => void load()}>
                    {t.refresh}
                </Button>
            </div>
            {error && <p className={styles.error}>{error}</p>}
            {view?.classes && view.commands === 0 && <p className={styles.muted}>{t.none}</p>}
            {view?.classes && (
                <DataTable
                    caption={t.caption}
                    scope="col"
                    headings={[t.kind, t.count, t.visible, t.total, t.phases, t.promise, t.state]}
                >
                    <tbody>
                        {ORDER.map((name) => {
                            const row = view.classes[name];
                            const promise = [
                                row.target.visible === null
                                    ? null
                                    : t.visibleWithin.replace(
                                          "{s}",
                                          seconds(row.target.visible, t.dash)
                                      ),
                                row.target.total === null
                                    ? null
                                    : t.totalWithin.replace(
                                          "{s}",
                                          seconds(row.target.total, t.dash)
                                      ),
                            ]
                                .filter(Boolean)
                                .join(", ");
                            const tone =
                                row.within === null ? undefined : row.within ? "ok" : "warn";
                            return (
                                <tr key={name}>
                                    <th scope="row">{t.classes[name]}</th>
                                    <td className={styles.mono}>
                                        {row.count}
                                        {row.failed > 0 && (
                                            <span className={styles.muted}>
                                                {" "}
                                                ({t.failed.replace("{n}", String(row.failed))})
                                            </span>
                                        )}
                                    </td>
                                    <td className={styles.mono}>
                                        {pair(row.visible_median, row.visible_p95)}
                                    </td>
                                    <td className={styles.mono}>
                                        {pair(row.total_median, row.total_p95)}
                                    </td>
                                    <td className={styles.mono}>
                                        {[
                                            row.phases_median.model,
                                            row.phases_median.critic,
                                            row.phases_median.tools,
                                        ]
                                            .map((value) => seconds(value, t.dash))
                                            .join(" · ")}
                                    </td>
                                    <td>{promise}</td>
                                    <td>
                                        <Badge tone={tone}>
                                            {row.within === null
                                                ? t.noData
                                                : row.within
                                                  ? t.within
                                                  : t.outside}
                                        </Badge>
                                    </td>
                                </tr>
                            );
                        })}
                    </tbody>
                </DataTable>
            )}
            {view?.voice && (
                <p className={styles.row} aria-label={t.voice}>
                    <span>{t.voice}:</span>
                    <span className={styles.mono}>
                        {view.voice.count === 0
                            ? t.voiceNone
                            : t.voiceLine
                                  .replace("{n}", String(view.voice.count))
                                  .replace("{pair}", pair(view.voice.median, view.voice.p95))
                                  .replace("{s}", seconds(view.voice.target, t.dash))}
                    </span>
                    {view.voice.within !== null && (
                        <Badge tone={view.voice.within ? "ok" : "warn"}>
                            {view.voice.within ? t.within : t.outside}
                        </Badge>
                    )}
                </p>
            )}
        </Card>
    );
}

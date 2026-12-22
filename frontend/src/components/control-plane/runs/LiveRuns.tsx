/**
 * @file frontend/src/components/control-plane/runs/LiveRuns.tsx
 * @description The runs going on, on the RUN page, subagents under their
 * parent: each with its task, its meters against the limits and its stop
 * (POST /api/runs/{id}/cancel).
 */
"use client";

import Link from "next/link";

import styles from "@/components/control-plane/control.module.css";
import RunMeters from "@/components/control-plane/RunMeters";
import { TEXT } from "@/components/control-plane/runs/runsText";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import Card from "@/components/ui/Card";
import { useLanguage, useText } from "@/lib/i18n";
import { meters, treeRows } from "@/lib/nucleo/runMeters";
import { trackedFromLive } from "@/lib/nucleo/runs";
import { type LiveView } from "@/lib/nucleo/runTypes";
import { runHref } from "@/lib/routes";

interface Props {
    live: LiveView | null;
    now: number;
    busy: boolean;
    /** POST to an endpoint, then read the runs again. */
    act: (endpoint: string) => void;
}

export default function LiveRuns({ live, now, busy, act }: Props) {
    const lang = useLanguage();
    const t = useText(TEXT);
    return (
        <section className={styles.section} aria-labelledby="live-title">
            <h2 id="live-title" className={styles.h2}>
                {t.live} <span>{live?.runs.length || ""}</span>
            </h2>
            {!live || live.runs.length === 0 ? (
                <p className={styles.muted}>{t.noLive}</p>
            ) : (
                <div className={styles.grid}>
                    {treeRows(live.runs, (run) => run.started_at).map(({ run, depth }) => {
                        const tracked = trackedFromLive(run, now);
                        return (
                            <Card
                                key={run.run_id}
                                as="article"
                                data-depth={depth || undefined}
                                aria-label={`Run ${run.run_id}`}
                            >
                                <div className={styles.row}>
                                    <Link
                                        href={runHref(run.run_id)}
                                        className={`${styles.link} ${styles.mono}`}
                                    >
                                        {run.run_id.slice(0, 8)}
                                    </Link>
                                    {run.parent_run_id && <Badge>{t.subagent}</Badge>}
                                    <Badge tone={run.cancelling ? "bad" : "live"}>
                                        {run.cancelling ? t.stopping : t.running}
                                    </Badge>
                                </div>
                                {run.task && <p className={styles.muted}>{run.task}</p>}
                                <RunMeters
                                    items={meters(tracked, live.limits, now, lang)}
                                    label={t.limitsOf(run.run_id)}
                                />
                                <div className={styles.row}>
                                    <Button
                                        onClick={() =>
                                            act(
                                                `/api/runs/${encodeURIComponent(run.run_id)}/cancel`
                                            )
                                        }
                                        disabled={busy || run.cancelling}
                                        variant="danger"
                                    >
                                        {run.cancelling ? t.stoppingButton : t.stop}
                                    </Button>
                                </div>
                            </Card>
                        );
                    })}
                </div>
            )}
        </section>
    );
}

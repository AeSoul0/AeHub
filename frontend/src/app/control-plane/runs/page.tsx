/**
 * @file frontend/src/app/control-plane/runs/page.tsx
 * @description Agent runs: kill switch, live runs against their limits, run
 * history with filters and the spend dashboard (roadmap M4, F2).
 *
 * Reads GET /api/runs/live, GET /api/runs (the history, filtered) and
 * GET /api/runs/stats, again whenever a run of the workspace changes state
 * (live events, no polling). A live run can be cancelled
 * (POST /api/runs/{id}/cancel); the global kill switch stops every run and
 * refuses new ones until resumed (POST /api/runs/stop-all, /resume).
 * Each run opens its own view (/control-plane/runs/view?id=...).
 */
"use client";

import Link from "next/link";
import { useClock } from "@/lib/useClock";
import { useCallback, useEffect, useState } from "react";

import styles from "@/components/control-plane/control.module.css";
import DataTable from "@/components/control-plane/DataTable";
import LiveBadge from "@/components/control-plane/LiveBadge";
import LiveRuns from "@/components/control-plane/runs/LiveRuns";
import RunsBudget from "@/components/control-plane/runs/RunsBudget";
import RunsEfficiency from "@/components/control-plane/runs/RunsEfficiency";
import RunsSpend from "@/components/control-plane/runs/RunsSpend";
import { TEXT } from "@/components/control-plane/runs/runsText";
import type { History, RunStats } from "@/components/control-plane/runs/types";
import Badge from "@/components/ui/Badge";
import Button from "@/components/ui/Button";
import { Check, Field } from "@/components/ui/Field";
import { LoadError } from "@/components/ui/LoadState";
import { getJson, postJson } from "@/lib/api/client";
import { useLiveRefresh } from "@/lib/api/events";
import { useLanguage, useText } from "@/lib/i18n";
import { roleName } from "@/lib/nucleo/engineLog";
import {
    HISTORY_PAGE_SIZE,
    historyParams,
    savedStatus,
    savedStatusFilters,
    type HistoryFilters,
} from "@/lib/nucleo/runHistory";
import { duration, localTime, treeRows, usd } from "@/lib/nucleo/runMeters";
import { type LiveView } from "@/lib/nucleo/runTypes";
import { runHref } from "@/lib/routes";
import { errorMessage } from "@/lib/errors";
import { useDeferredLoad } from "@/lib/useDeferredLoad";
import Select from "@/components/ui/Select";

const SEARCH_DEBOUNCE_MS = 300;
const DAYS = [1, 7, 30, 90, 366];

function Status({ status }: { status: string }) {
    const { label, tone } = savedStatus(status, useLanguage());
    return <Badge tone={tone || undefined}>{label}</Badge>;
}

// Renders the run monitor, the history and the spend dashboard
export default function RunsPage() {
    const lang = useLanguage();
    const t = useText(TEXT);
    const [live, setLive] = useState<LiveView | null>(null);
    const [stats, setStats] = useState<RunStats | null>(null);
    const [history, setHistory] = useState<History | null>(null);
    const [filters, setFilters] = useState<HistoryFilters>({
        q: "",
        status: "",
        days: 30,
        subagents: true,
    });
    const [search, setSearch] = useState("");
    const [error, setError] = useState<string | null>(null);
    const [busy, setBusy] = useState(false);
    const [now, setNow] = useClock(Boolean(live?.runs.length));

    const fail = (err: unknown) => setError(errorMessage(err));

    const refreshLive = useCallback(async () => {
        try {
            const [liveView, runStats] = await Promise.all([
                getJson<LiveView>("/api/runs/live"),
                getJson<RunStats>("/api/runs/stats", { params: { days: 30 } }),
            ]);
            setLive(liveView);
            setStats(runStats);
            setNow(Date.now());
            setError(null);
        } catch (err) {
            fail(err);
        }
    }, [setNow]);

    const refreshHistory = useCallback(async () => {
        try {
            setHistory(await getJson<History>("/api/runs", { params: historyParams(filters) }));
        } catch (err) {
            fail(err);
        }
    }, [filters]);

    const refresh = useCallback(async () => {
        await Promise.all([refreshLive(), refreshHistory()]);
    }, [refreshLive, refreshHistory]);

    const liveState = useLiveRefresh(refresh, ["run.state", "run.resumed", "approval.decided"]);

    useDeferredLoad(refresh);

    // Typing filters the history once the user pauses.
    useEffect(() => {
        const timer = setTimeout(
            () =>
                setFilters((current) =>
                    current.q === search ? current : { ...current, q: search }
                ),
            SEARCH_DEBOUNCE_MS
        );
        return () => clearTimeout(timer);
    }, [search]);

    const act = async (endpoint: string) => {
        setBusy(true);
        try {
            await postJson(endpoint, {});
            await refresh();
        } catch (err) {
            fail(err);
        } finally {
            setBusy(false);
        }
    };

    const more = async () => {
        if (!history) {
            return;
        }
        try {
            const next = await getJson<History>("/api/runs", {
                params: historyParams(filters, history.runs.length),
            });
            setHistory({ ...next, runs: [...history.runs, ...next.runs] });
        } catch (err) {
            fail(err);
        }
    };

    return (
        <div className={styles.page}>
            <div className={styles.head}>
                <h1 className={styles.title}>{t.title}</h1>
                <LiveBadge state={liveState} />
                <div className={styles.headEnd}>
                    {live?.halted ? (
                        <Button
                            onClick={() => act("/api/runs/resume")}
                            disabled={busy}
                            variant="ok"
                        >
                            {t.resume}
                        </Button>
                    ) : (
                        <Button
                            onClick={() => act("/api/runs/stop-all")}
                            disabled={busy}
                            variant="danger"
                        >
                            {t.stopAll}
                        </Button>
                    )}
                </div>
            </div>

            {error && <LoadError error={error} onRetry={() => void refresh()} />}
            {live?.halted && (
                <p className={styles.warn}>
                    {t.halted} {live.halt_reason}
                </p>
            )}

            <LiveRuns live={live} now={now} busy={busy} act={(endpoint) => void act(endpoint)} />

            {stats && <RunsBudget stats={stats} live={live} />}

            <section className={styles.section} aria-labelledby="history-title">
                <h2 id="history-title" className={styles.h2}>
                    {t.history} <span>{history ? history.total : ""}</span>
                </h2>
                <form
                    className={styles.filters}
                    role="search"
                    onSubmit={(event) => event.preventDefault()}
                >
                    <Field className={styles.grow}>
                        {t.search}
                        <input
                            type="search"
                            placeholder={t.searchPlaceholder}
                            value={search}
                            onChange={(event) => setSearch(event.target.value)}
                        />
                    </Field>
                    <Field>
                        {t.status}
                        <Select
                            value={filters.status}
                            onChange={(event) =>
                                setFilters({ ...filters, status: event.target.value })
                            }
                        >
                            {savedStatusFilters(lang).map((option) => (
                                <option key={option.value} value={option.value}>
                                    {option.label}
                                </option>
                            ))}
                        </Select>
                    </Field>
                    <Field>
                        {t.period}
                        <Select
                            value={filters.days}
                            onChange={(event) =>
                                setFilters({ ...filters, days: Number(event.target.value) })
                            }
                        >
                            {DAYS.map((days) => (
                                <option key={days} value={days}>
                                    {t.days(days)}
                                </option>
                            ))}
                        </Select>
                    </Field>
                    <Check>
                        <input
                            type="checkbox"
                            checked={filters.subagents}
                            onChange={(event) =>
                                setFilters({ ...filters, subagents: event.target.checked })
                            }
                        />
                        {t.withSubagents}
                    </Check>
                </form>

                {history && history.runs.length === 0 ? (
                    <p className={styles.muted}>{t.noRuns}</p>
                ) : (
                    <DataTable
                        headings={["Run", t.task, t.status, t.start]}
                        numericHeadings={[t.model, t.tool, t.tokens, t.cost, t.time]}
                    >
                        <tbody>
                            {treeRows(history?.runs ?? [], (run) => run.created_at).map(
                                ({ run, depth }) => (
                                    <tr key={run.run_id} data-depth={depth || undefined}>
                                        <td className={styles.mono}>
                                            {depth > 0 && <span aria-hidden="true">↳ </span>}
                                            <Link
                                                href={runHref(run.run_id)}
                                                className={styles.link}
                                            >
                                                {run.run_id.slice(0, 8)}
                                            </Link>
                                            {run.parent_run_id && (
                                                <span className={styles.sub}>
                                                    {[t.subagent, roleName(run.chosen_role)]
                                                        .filter(Boolean)
                                                        .join(" · ")}
                                                </span>
                                            )}
                                            {!run.parent_run_id && run.chosen_role && (
                                                <span className={styles.sub}>
                                                    {t.role(roleName(run.chosen_role))}
                                                </span>
                                            )}
                                        </td>
                                        <td className={styles.task}>
                                            {run.task ?? <span className={styles.faint}>-</span>}
                                            {run.error && (
                                                <span className={styles.sub}>{run.error}</span>
                                            )}
                                        </td>
                                        <td>
                                            <Status status={run.status} />
                                        </td>
                                        <td className={styles.mono}>
                                            {localTime(run.created_at, lang)}
                                        </td>
                                        <td className={styles.num}>{run.usage.model_calls}</td>
                                        <td className={styles.num}>
                                            {run.usage.tool_calls}
                                            {run.usage.failed_tool_calls > 0 && (
                                                <span className={styles.sub}>
                                                    {t.failed(run.usage.failed_tool_calls)}
                                                </span>
                                            )}
                                        </td>
                                        <td className={styles.num}>{run.usage.total_tokens}</td>
                                        <td className={styles.num}>{usd(run.usage.cost)}</td>
                                        <td className={styles.num}>
                                            {duration(run.usage.active_seconds)}
                                        </td>
                                    </tr>
                                )
                            )}
                        </tbody>
                    </DataTable>
                )}
                {history && history.runs.length < history.total && (
                    <div className={styles.row}>
                        <Button onClick={() => void more()}>
                            {t.more(
                                Math.min(HISTORY_PAGE_SIZE, history.total - history.runs.length)
                            )}
                        </Button>
                        <span className={styles.muted}>
                            {t.of(history.runs.length, history.total)}
                        </span>
                    </div>
                )}
            </section>

            {stats && <RunsSpend stats={stats} />}
            {stats && <RunsEfficiency stats={stats} />}
        </div>
    );
}

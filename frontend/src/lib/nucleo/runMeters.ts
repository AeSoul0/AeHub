/**
 * @file frontend/src/lib/nucleo/runMeters.ts
 * @description How a run is shown: its time and cost, its meters against the
 * limits, the tree of a run and its subagents, and the time of each step from
 * the start.
 */
import { catalog, type Lang, localeOf } from "@/lib/i18n";
import { type RunLimits, type Step, TICKING, type TrackedRun } from "@/lib/nucleo/runTypes";
import { formatTime } from "@/lib/time";

/** Seconds the run has been executing, ticking while it runs. */
export function elapsedSeconds(run: TrackedRun, now: number): number {
    const extra = TICKING.has(run.status) ? Math.max(0, now - run.usageAt) / 1000 : 0;
    return run.usage.active_seconds + extra;
}

export function duration(seconds: number): string {
    const total = Math.max(0, Math.floor(seconds));
    const hours = Math.floor(total / 3600);
    const minutes = Math.floor((total % 3600) / 60);
    const rest = String(total % 60).padStart(2, "0");
    return hours ? `${hours}:${String(minutes).padStart(2, "0")}:${rest}` : `${minutes}:${rest}`;
}

/** A backend timestamp (naive UTC) in local time: "25/10, 17:38". */
export function localTime(timestamp: string | null | undefined, lang: Lang = "en"): string {
    return formatTime(timestamp, localeOf(lang));
}

export const usd = (value: number) => `$${value.toFixed(value >= 1 ? 2 : 4)}`;

export interface Meter {
    key: "cost" | "time" | "failed" | "files" | "subagents";
    label: string;
    text: string;
    /** 0..1, 0 when the limit is disabled. */
    ratio: number;
    level: "ok" | "warn" | "over";
}

const METER_TEXT = catalog("runMeters.METER_TEXT", {
    en: {
        noLimit: "no limit",
        cost: "cost",
        time: "active time",
        failed: "failed tools",
        files: "files written",
        subagents: "subagents",
    },
    it: {
        noLimit: "nessun limite",
        cost: "costo",
        time: "tempo attivo",
        failed: "tool falliti",
        files: "file scritti",
        subagents: "sub-agenti",
    },
});

function meter(
    key: Meter["key"],
    value: number,
    max: number,
    show: (value: number) => string,
    lang: Lang
): Meter {
    const ratio = max > 0 ? Math.min(1, value / max) : 0;
    const t = METER_TEXT[lang];
    return {
        key,
        label: t[key],
        text: max > 0 ? `${show(value)} / ${show(max)}` : `${show(value)} · ${t.noLimit}`,
        ratio,
        level: max > 0 && value >= max ? "over" : ratio >= 0.8 ? "warn" : "ok",
    };
}

/**
 * The run's totals against the per-run limits. The sub-agent meter is for a
 * run that may delegate: a subagent never can, and with the limit at 0
 * nobody can (F8).
 */
export function meters(
    run: TrackedRun,
    limits: RunLimits | null,
    now: number,
    lang: Lang = "en"
): Meter[] {
    const usage = run.usage;
    const items = [
        meter("cost", usage.cost, limits?.max_run_cost ?? 0, usd, lang),
        meter("time", elapsedSeconds(run, now), limits?.max_run_seconds ?? 0, duration, lang),
        meter("failed", usage.failed_tool_calls, limits?.max_failed_tool_calls ?? 0, String, lang),
        meter("files", usage.files_modified, limits?.max_files_modified ?? 0, String, lang),
    ];
    if (!run.parentId && (limits?.max_subagents ?? 0) > 0) {
        items.push(meter("subagents", usage.subagents, limits?.max_subagents ?? 0, String, lang));
    }
    return items;
}

export interface TreeRow<T> {
    run: T;
    /** 0 for a run the user started (or whose parent is not listed), 1 for its subagents. */
    depth: number;
}

/**
 * A list of runs as a tree (F8): each subagent right after its parent,
 * oldest first; the other runs keep their order. A subagent whose parent is
 * not in the list stays where it is.
 */
export function treeRows<T extends { run_id: string; parent_run_id?: string | null }>(
    runs: T[],
    startedAt: (run: T) => string | null | undefined
): TreeRow<T>[] {
    const ids = new Set(runs.map((run) => run.run_id));
    const isChild = (run: T) => Boolean(run.parent_run_id && ids.has(run.parent_run_id));
    const time = (run: T) => Date.parse(startedAt(run) ?? "") || 0;
    return runs
        .filter((run) => !isChild(run))
        .flatMap((root) => [
            { run: root, depth: 0 },
            ...runs
                .filter((run) => run.parent_run_id === root.run_id)
                .sort((a, b) => time(a) - time(b))
                .map((run) => ({ run, depth: 1 })),
        ]);
}

/** A step's time from the start of the run: "+0.9 s" in the first minute, then "+1:07". */
export function offset(step: Step, run: TrackedRun): string {
    const seconds = Math.max(0, (step.at - run.startedAt) / 1000);
    return seconds < 60 ? `+${seconds.toFixed(1)} s` : `+${duration(seconds)}`;
}

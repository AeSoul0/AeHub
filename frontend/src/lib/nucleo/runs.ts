/**
 * @file frontend/src/lib/nucleo/runs.ts
 * @description The runs the Nucleo follows (F2): their live totals next to
 * the per-run limits, and the timeline of each one.
 *
 * GET /api/runs/live gives the runs in progress, their totals and the
 * limits; `model.called` and `tool.completed` then carry the run totals
 * live, so the meters move without polling. Pure functions, like engine.ts.
 *
 * Z2: what a run is (runTypes.ts), how it is shown (runMeters.ts) and the
 * saved runs (runHistory.ts) are next to it; here is how the runs follow
 * the events.
 */
import { catalog, type Lang } from "@/lib/i18n";
import {
    EMPTY_USAGE,
    ENDED,
    TICKING,
    type LiveRunView,
    type LiveView,
    type RunsState,
    type RunStatus,
    type RunUsage,
    type Step,
    toEstimate,
    toPlan,
    toUsage,
    type TrackedRun,
} from "@/lib/nucleo/runTypes";
import type { EngineEvent } from "./engine";
import { describe } from "./engineLog";
import { parseTime } from "@/lib/time";

// Finished runs stay on screen for their timeline, up to this many runs.
export const RUNS_KEPT = 8;
export const STEPS_KEPT = 120;

export const initialRuns: RunsState = {
    runs: [],
    limits: null,
    halted: false,
    haltReason: null,
    nextId: 1,
};

export const isEnded = (run: TrackedRun) => ENDED.has(run.status);
export const canStop = (run: TrackedRun) => run.status === "running" || run.status === "waiting";

export const STATUS_LABELS = catalog<Record<RunStatus, string>>("runs.STATUS_LABELS", {
    en: {
        running: "running",
        waiting: "waiting for approval",
        cancelling: "stopping",
        completed: "completed",
        cancelled: "stopped",
        failed: "interrupted",
        finished: "finished",
    },
    it: {
        running: "in corso",
        waiting: "attende approvazione",
        cancelling: "si sta fermando",
        completed: "completata",
        cancelled: "fermata",
        failed: "interrotta",
        finished: "finita",
    },
});

/** Run totals from an event's details, when it carries them. */
export const usageOf = (event: EngineEvent): RunUsage | null => toUsage(event.details?.usage);

// Backend timestamps are naive UTC.
function timeOf(timestamp: string | undefined, fallback: number): number {
    if (!timestamp) {
        return fallback;
    }
    const parsed = parseTime(timestamp);
    return Number.isNaN(parsed) ? fallback : parsed;
}

function statusAfter(event: EngineEvent, current: RunStatus): RunStatus {
    switch (event.event_type) {
        case "run.completed":
            return "completed";
        case "run.cancelled":
            return "cancelled";
        case "run.limit_exceeded":
        case "budget.exceeded":
        case "checker.failed":
            return "failed";
        case "tool.approval_required":
            return "waiting";
        case "run.started":
        case "model.called":
        case "tool.proposed":
        case "tool.completed":
            // A resumed run works again; a stopping one keeps stopping.
            return current === "cancelling" || ENDED.has(current) ? current : "running";
        default:
            return current;
    }
}

function newRun(id: string, at: number, parentId: string | null = null): TrackedRun {
    return {
        id,
        parentId,
        task: null,
        status: "running",
        usage: EMPTY_USAGE,
        usageAt: at,
        startedAt: at,
        endedAt: null,
        steps: [],
        plan: [],
    };
}

/** Keep the live runs and the most recent finished ones. */
function trim(runs: TrackedRun[]): TrackedRun[] {
    if (runs.length <= RUNS_KEPT) {
        return runs;
    }
    let extra = runs.length - RUNS_KEPT;
    return runs.filter((run) => {
        if (extra > 0 && isEnded(run)) {
            extra -= 1;
            return false;
        }
        return true;
    });
}

function upsert(
    runs: TrackedRun[],
    id: string,
    change: (run: TrackedRun) => TrackedRun,
    create: () => TrackedRun
) {
    const index = runs.findIndex((run) => run.id === id);
    if (index === -1) {
        return trim([...runs, change(create())]);
    }
    const next = runs.slice();
    next[index] = change(runs[index]);
    return next;
}

function withStep(run: TrackedRun, step: Step): TrackedRun {
    const steps = [...run.steps, step];
    return {
        ...run,
        steps: steps.length > STEPS_KEPT ? steps.slice(steps.length - STEPS_KEPT) : steps,
    };
}

export type RunsAction =
    | { type: "live"; view: LiveView; now: number }
    | { type: "event"; event: EngineEvent; now: number; lang?: Lang }
    | { type: "runState"; runId: string; state: string; now: number }
    | { type: "cancelling"; runId: string }
    | { type: "halt"; halted: boolean; reason?: string | null };

function updateStatus(run: TrackedRun, state: string, now: number): TrackedRun {
    if (isEnded(run)) return run;
    if (state === "awaiting_approval") return { ...run, status: "waiting" };
    if (state === "done" || state === "failed") {
        const status = state === "failed" ? "failed" : "finished";
        return { ...run, status: run.status === "cancelling" ? "cancelled" : status, endedAt: now };
    }
    return run.status === "waiting" ? { ...run, status: "running", usageAt: now } : run;
}

function refreshRun(run: TrackedRun, seen: LiveRunView | undefined, now: number): TrackedRun {
    // A parked approval can disappear from the live list without ending.
    if (!seen) {
        return TICKING.has(run.status) ? updateStatus(run, "done", now) : run;
    }
    if (isEnded(run) && run.status !== "finished") return run;
    return {
        ...run,
        parentId: seen.parent_run_id ?? run.parentId,
        task: seen.task ?? run.task,
        plan: seen.plan?.length ? seen.plan : (run.plan ?? []),
        estimate: seen.estimate ?? run.estimate ?? null,
        usage: seen.usage,
        usageAt: now,
        status: seen.cancelling ? "cancelling" : "running",
    };
}

function mergeLive(runs: TrackedRun[], view: LiveView, now: number) {
    const live = new Map(view.runs.map((run) => [run.run_id, run]));
    const known = new Set(runs.map((run) => run.id));
    const next = runs.map((run) => refreshRun(run, live.get(run.id), now));
    for (const seen of view.runs) {
        if (known.has(seen.run_id)) continue;
        known.add(seen.run_id);
        next.push({
            ...trackedFromLive(seen, now),
            plan: seen.plan ?? [],
            estimate: seen.estimate ?? null,
        });
    }
    return trim(next);
}

function recordEvent(state: RunsState, event: EngineEvent, now: number, lang?: Lang): RunsState {
    const at = timeOf(event.timestamp, now);
    const line = describe(event, lang);
    const usage = usageOf(event);
    const cost = event.event_type === "run.completed" ? event.cost : undefined;
    const plan = event.event_type === "plan.updated" ? event.details : undefined;
    let nextId = state.nextId;
    const step = (): Step => ({
        id: nextId++,
        at,
        name: line.name,
        detail: line.detail,
        kind: line.kind,
        total: usage?.cost ?? cost ?? undefined,
    });

    const parentId = event.parent_run_id;
    let runs = upsert(
        state.runs,
        event.run_id,
        (run) => {
            const status = statusAfter(event, run.status);
            return withStep(
                {
                    ...run,
                    parentId: parentId ?? run.parentId,
                    status,
                    usage: usage ?? (cost != null ? { ...run.usage, cost } : run.usage),
                    usageAt: usage ? now : run.usageAt,
                    endedAt: ENDED.has(status) && !isEnded(run) ? at : run.endedAt,
                    plan: toPlan(plan?.steps) ?? run.plan ?? [],
                    estimate: toEstimate(plan?.estimate) ?? run.estimate ?? null,
                },
                step()
            );
        },
        () => newRun(event.run_id, at, parentId ?? null)
    );

    // A subagent's start and end also mark its parent's timeline.
    if (
        parentId &&
        event.event_type.startsWith("subagent.") &&
        runs.some((run) => run.id === parentId)
    ) {
        runs = runs.map((run) => (run.id === parentId ? withStep(run, step()) : run));
    }
    return { ...state, runs, nextId };
}

export function runsReducer(state: RunsState, action: RunsAction): RunsState {
    switch (action.type) {
        case "halt":
            return {
                ...state,
                halted: action.halted,
                haltReason: action.halted ? (action.reason ?? null) : null,
            };

        case "cancelling":
            return {
                ...state,
                runs: state.runs.map((run) =>
                    run.id === action.runId && canStop(run) ? { ...run, status: "cancelling" } : run
                ),
            };

        case "runState": {
            const { runId, now } = action;
            if (!state.runs.some((run) => run.id === runId)) return state;
            const runs = state.runs.map((run) =>
                run.id === runId ? updateStatus(run, action.state, now) : run
            );
            return { ...state, runs };
        }
        case "live": {
            const { view, now } = action;
            return {
                ...state,
                runs: mergeLive(state.runs, view, now),
                limits: view.limits,
                halted: view.halted,
                haltReason: view.halt_reason,
            };
        }
        case "event":
            return recordEvent(state, action.event, action.now, action.lang);
    }
}

/** The runs to show, live ones first, each group newest first; subagents follow their parent. */
export function ordered(runs: TrackedRun[]): TrackedRun[] {
    const children = new Map<string, TrackedRun[]>();
    for (const run of runs) children.set(run.id, []);
    const roots = runs.filter((run) => !run.parentId || !children.has(run.parentId));
    for (const run of runs) {
        if (run.parentId != null) children.get(run.parentId)?.push(run);
    }

    const byStart = (a: TrackedRun, b: TrackedRun) => b.startedAt - a.startedAt;
    roots.sort((a, b) => Number(isEnded(a)) - Number(isEnded(b)) || byStart(a, b));
    return roots.flatMap((root) => [root, ...(children.get(root.id) ?? []).sort(byStart)]);
}

export const liveCount = (state: RunsState) => state.runs.filter((run) => !isEnded(run)).length;

/** A live run of GET /api/runs/live, for the same meters as the Nucleo. */
export function trackedFromLive(view: LiveRunView, now: number): TrackedRun {
    return {
        ...newRun(view.run_id, timeOf(view.started_at, now), view.parent_run_id ?? null),
        task: view.task ?? null,
        usage: view.usage,
        usageAt: now,
        status: view.cancelling ? "cancelling" : "running",
    };
}

/** One recorded run rebuilt from its events (GET /api/runs/{id}/events). */
export function replay(runId: string, events: EngineEvent[], lang: Lang = "en"): TrackedRun | null {
    const state = events.reduce(
        (current, event) =>
            runsReducer(current, { type: "event", event, now: timeOf(event.timestamp, 0), lang }),
        initialRuns
    );
    return state.runs.find((run) => run.id === runId) ?? null;
}

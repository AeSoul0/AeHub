/**
 * @file frontend/tests/runFixtures.ts
 * @description Run measurements, Nucleo routes, approval requests and engine events.
 */
import { vi } from "vitest";

import type { RunDetail } from "@/components/control-plane/runDetailTypes";
import type { EngineEvent } from "@/lib/nucleo/engine";
import type { LiveView } from "@/lib/nucleo/runTypes";

// ADR-087: what the prompt cache saved and how full the context windows got.
export const EFFICIENCY = {
    input_tokens: 120000,
    cache_read_tokens: 90000,
    cache_write_tokens: 10000,
    cache_hit_ratio: 0.75,
    cache_saved: 0.21,
    runs_measured: 4,
    average_context_fill: 0.22,
    peak_context_fill: 0.64,
    runs_compacted: 1,
    compact_at: 0.6,
    terse_style: true,
    short_runs: 10,
    short_first_try: 0.9,
    long_runs: 4,
    long_first_try: 0.5,
};
export const LIMITS = {
    max_run_cost: 2,
    max_run_seconds: 900,
    max_failed_tool_calls: 10,
    max_files_modified: 20,
    max_subagents: 3,
    monthly_budget: 30,
};

export function runDetail(overrides: Partial<RunDetail> = {}): RunDetail {
    return {
        estimate: null,
        run_id: "run-1",
        parent_run_id: null,
        session_id: "s1",
        principal_id: "u1",
        role: "agent",
        status: "running",
        created_at: "2026-10-23T11:00:00",
        updated_at: "2026-10-23T11:01:00",
        task: { description: "Riassumi la pagina." },
        attempts: 1,
        turn: 2,
        result: null,
        error: null,
        errors: [],
        usage: {
            cost: 0.01,
            model_calls: 1,
            tool_calls: 0,
            total_tokens: 400,
            active_seconds: 2,
        },
        untrusted_context: false,
        exposed_tools: null,
        pending_tool_call: null,
        queued_tool_calls: [],
        last_feedback: null,
        observations: [],
        audit: [],
        plan: [],
        subagents: [],
        ...overrides,
    };
}

export function liveView(extra: Partial<LiveView> = {}): LiveView {
    return { halted: false, halt_reason: null, limits: LIMITS, runs: [], ...extra };
}

function budget(month_spent: number | null) {
    return { budget: { month_spent, monthly_budget: 2 } };
}

/** Keep these routes explicit so stubFetch still reports unexpected requests. */
export function idleRoutes(monthSpent: number | null = 0) {
    return {
        "GET /api/approvals": () => ({ body: [] }),
        "GET /api/runs/stats": () => ({ body: budget(monthSpent) }),
        "GET /api/runs/live": () => ({ body: liveView() }),
    };
}

export function historyStats(period: string, month_spent: number) {
    return {
        days: 30,
        inferences_per_day: {},
        cost_by_role: {},
        cost_by_model: {},
        failed_tool_calls: { total: 0, by_tool: {} },
        cost_estimated: false,
        efficiency: EFFICIENCY,
        budget: { period, month_spent, monthly_budget: 30, max_run_cost: 2 },
    };
}

export function jsonReply(body: unknown) {
    return new Response(JSON.stringify(body), { status: 200 });
}

/** Nucleo scenarios start with no live runs and no spending. Other background requests return empty lists. */
export function stubNucleoRoutes(
    routes: Record<string, (body: RequestInit["body"]) => Response | Promise<Response>>,
    limits: Partial<typeof LIMITS> = LIMITS
) {
    vi.stubGlobal(
        "fetch",
        vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
            const { pathname } = new URL(String(input));
            if (pathname === "/api/runs/live") {
                return jsonReply({ halted: false, halt_reason: null, limits, runs: [] });
            }
            if (pathname === "/api/runs/stats") {
                return jsonReply(budget(0));
            }
            return routes[pathname]?.(init?.body) ?? jsonReply([]);
        })
    );
}

export function engine(event_type: string, extra: Partial<EngineEvent> = {}): EngineEvent {
    return { event_type, run_id: "run-1234", timestamp: "2026-10-24T10:00:00", ...extra };
}

export const pendingApproval = () => [
    {
        id: "ap-1",
        run_id: "run-1",
        session_id: "s",
        tool: "home_unlock",
        risk: "high",
        arguments_hash: "abc",
        arguments: { door: "ingresso" },
        requested_by: "u",
        requested_at: "2026-10-24T10:00:00",
        expires_at: "2999-01-01T00:00:00",
        workspace_id: "w1",
        decision: null,
        decided_by: null,
        decided_at: null,
    },
];

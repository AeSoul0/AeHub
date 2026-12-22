/**
 * @file frontend/tests/nucleoEngine.test.tsx
 * @description Engine events, sphere state, resumed runs and side pane dimensions.
 */
import { beforeEach, describe, expect, it } from "vitest";

import { clampHeight, MIN_HEIGHT } from "@/components/nucleo/SidePane";
import { chooseLanguage } from "@/lib/i18n";
import {
    commandMoons,
    initialNucleo,
    LOG_LIMIT,
    modeDetail,
    nucleoReducer,
    orbMode,
    resumedReply,
    toEngineEvent,
    type EngineEvent,
    type NucleoState,
} from "@/lib/nucleo/engine";
import { describe as describeEvent } from "@/lib/nucleo/engineLog";

import { engine } from "./runFixtures";

beforeEach(() => chooseLanguage("it"));

const quiet = { listening: false, speaking: false, sending: false };

function apply(...events: EngineEvent[]): NucleoState {
    return events.reduce(
        (state, event) => nucleoReducer(state, { type: "engine", event, now: 1000 }),
        initialNucleo
    );
}

describe("engine events", () => {
    it("reads only engine events with a type and a run", () => {
        expect(
            toEngineEvent({
                type: "engine.event",
                data: { event_type: "run.started", run_id: "r1" },
            })
        ).toMatchObject({
            event_type: "run.started",
        });
        expect(toEngineEvent({ type: "run.state", data: { run_id: "r1" } })).toBeNull();
        expect(toEngineEvent({ type: "engine.event", data: { run_id: "r1" } })).toBeNull();
    });

    it("describes a model call and a call waiting for approval", () => {
        expect(
            describeEvent(
                engine("model.called", {
                    model: "claude-sonnet-5-5",
                    tokens: 1800,
                    cost: 0.006,
                    role: "worker",
                })
            )
        ).toMatchObject({
            name: "model.called",
            detail: "claude-sonnet-5-5 · 1800 tok · $0.0060 · worker",
            kind: "model",
        });
        expect(
            describeEvent(engine("tool.approval_required", { tool: "home_unlock", risk: "high" }))
        ).toMatchObject({
            detail: "home_unlock",
            risk: "HIGH",
            kind: "tool",
        });
        // The Critic's verdicts have their own kind (F8).
        expect(describeEvent(engine("checker.rejected")).kind).toBe("critic");
        expect(describeEvent(engine("budget.exceeded")).kind).toBe("other");
    });
});

describe("what the sphere does", () => {
    it("thinks while a run is active and stops when it completes", () => {
        const started = apply(engine("run.started"));
        expect(started.activeRuns).toEqual(["run-1234"]);
        expect(orbMode(started, quiet, 1000)).toBe("thinking");

        const done = nucleoReducer(started, {
            type: "engine",
            event: engine("run.completed"),
            now: 1000,
        });
        expect(done.activeRuns).toEqual([]);
        expect(orbMode(done, quiet, 1000)).toBe("idle");
    });

    it("scans for a moment on a tool call", () => {
        const state = apply(
            engine("run.started"),
            engine("tool.proposed", { tool: "home_set_light" })
        );
        expect(orbMode(state, quiet, 1500)).toBe("tool");
        expect(orbMode(state, quiet, 1000 + 5000)).toBe("thinking");
    });

    it("draws a moon per subagent until it completes", () => {
        const spawned = apply(engine("subagent.spawned", { run_id: "sub-1", role: "research" }));
        expect(spawned.moons).toEqual([{ id: "sub-1", label: "research" }]);
        expect(orbMode(spawned, quiet, 0)).toBe("thinking");

        const back = nucleoReducer(spawned, {
            type: "engine",
            event: engine("subagent.completed", { run_id: "sub-1" }),
            now: 0,
        });
        expect(back.moons).toEqual([]);
    });

    it("gives each command its moon when several run together", () => {
        // One command: the sphere itself is the command.
        expect(commandMoons([{ id: "a", task: "presentati" }])).toEqual([]);
        expect(
            commandMoons([
                { id: "a", task: "presentati" },
                { id: "b", task: "scrivi una storia lunga" },
                { id: "c", task: null },
            ])
        ).toEqual([
            { id: "command:a", label: "presentati" },
            { id: "command:b", label: "scrivi una st…" },
            { id: "command:c", label: "#3" },
        ]);
        const thinking = apply(engine("run.started"));
        expect(modeDetail("thinking", thinking, "it", 2)).toBe("2 comandi al lavoro");
        const withSub = apply(engine("subagent.spawned", { run_id: "sub-1", role: "research" }));
        expect(modeDetail("thinking", withSub, "it", 3)).toBe(
            "3 comandi al lavoro · 1 sub-agenti al lavoro"
        );
    });

    it("puts the user first: listening, speaking, then approvals", () => {
        const waiting = nucleoReducer(apply(engine("run.started")), {
            type: "approvals",
            count: 1,
        });
        expect(orbMode(waiting, quiet, 0)).toBe("approval");
        expect(orbMode(waiting, { ...quiet, speaking: true }, 0)).toBe("speaking");
        expect(orbMode(waiting, { ...quiet, listening: true, speaking: true }, 0)).toBe(
            "listening"
        );
    });

    it("leaves the thinking state when the run stops on its own", () => {
        const running = nucleoReducer(initialNucleo, {
            type: "runState",
            runId: "r9",
            state: "planning",
        });
        expect(running.activeRuns).toEqual(["r9"]);
        expect(
            nucleoReducer(running, { type: "runState", runId: "r9", state: "done" }).activeRuns
        ).toEqual([]);
        expect(
            nucleoReducer(running, { type: "runState", runId: "r9", state: "awaiting_approval" })
                .activeRuns
        ).toEqual([]);
    });

    it("keeps the log bounded", () => {
        let state = initialNucleo;
        for (let i = 0; i < LOG_LIMIT + 5; i++) {
            state = nucleoReducer(state, { type: "engine", event: engine("model.called"), now: 0 });
        }
        expect(state.log).toHaveLength(LOG_LIMIT);
        expect(state.log[0].id).toBe(6);
    });
});

describe("resumed runs", () => {
    it("finds the answer when the event carries one", () => {
        expect(resumedReply({ result: "Porta aperta." })).toBe("Porta aperta.");
        expect(resumedReply({ result: { result: "Fatto." } })).toBe("Fatto.");
        expect(
            resumedReply({ result: { messages: [{ content: "Prima" }, { content: "Ultima" }] } })
        ).toBe("Ultima");
        expect(
            resumedReply({ result: { messages: [{ content: { status: "DONE" } }] } })
        ).toBeNull();
        expect(resumedReply({ error: "Resume failed" })).toBeNull();
    });
});

describe("side panes", () => {
    it("stay between the minimum and just below the top bar", () => {
        expect(clampHeight(40, 600)).toBe(MIN_HEIGHT);
        expect(clampHeight(900, 600)).toBe(600);
        expect(clampHeight(321.4, 600)).toBe(321);
    });
});

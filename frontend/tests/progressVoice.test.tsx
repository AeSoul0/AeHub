/**
 * @file frontend/tests/progressVoice.test.tsx
 * @description Z2b: what the Nucleo says while it works. A long command is
 * acknowledged at once ("Ci lavoro."), each step of a plan is said once
 * ("Passo 2 di 3: …"), a subagent's plan and a simple command say nothing,
 * and nothing is said with the voice off.
 */
import { act, render, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import Nucleo from "@/components/nucleo/Nucleo";
import { chooseLanguage, resetInterface } from "@/lib/i18n";
import { liveCommands } from "@/lib/nucleo/keep";
import { startLine, stepToSay } from "@/lib/nucleo/progressVoice";
import type { PlanStep } from "@/lib/nucleo/runTypes";

import { installEventSource, stubFetch } from "./helpers";
import { configureVoice } from "./voiceFixtures";

function plan(...statuses: PlanStep["status"][]): PlanStep[] {
    return statuses.map((status, index) => ({ text: `step ${index + 1}`, status, note: "" }));
}

describe("the lines of progress", () => {
    it("acknowledge only a long command", () => {
        expect(startLine("long", "it")).toBe("Ci lavoro.");
        expect(startLine("long", "en")).toBe("Working on it.");
        expect(startLine("simple", "it")).toBeNull();
    });

    it("say each step of a plan once, when it starts", () => {
        expect(stepToSay(plan("done", "doing", "pending"), -1, "it")).toEqual({
            index: 1,
            line: "Passo 2 di 3: step 2.",
        });
        // Already said; nothing started; a plan of one step.
        expect(stepToSay(plan("done", "doing", "pending"), 1, "it")).toBeNull();
        expect(stepToSay(plan("pending", "pending"), -1, "it")).toBeNull();
        expect(stepToSay(plan("doing"), -1, "it")).toBeNull();
        expect(stepToSay(plan("doing", "pending"), -1, "en")?.line).toBe("Step 1 of 2: step 1.");
    });

    it("say only the start of a long step", () => {
        const long = [
            {
                text: "Leggi tutte le fatture di ottobre ".repeat(5),
                status: "doing" as const,
                note: "",
            },
            { text: "Riassumi", status: "pending" as const, note: "" },
        ];
        const line = stepToSay(long, -1, "it")?.line ?? "";
        expect(line.startsWith("Passo 1 di 2: Leggi tutte")).toBe(true);
        expect(line.endsWith("…")).toBe(true);
        expect(line.length).toBeLessThan(100);
    });
});

describe("the Nucleo while it works", () => {
    beforeEach(() => chooseLanguage("it"));
    afterEach(() => {
        liveCommands.clear();
        resetInterface();
    });

    function start() {
        const Source = installEventSource();
        const fetch = stubFetch({
            "GET /api/approvals": () => ({ status: 200, body: [] }),
            "GET /api/runs/stats": () => ({ status: 200, body: { budget: null } }),
            "GET /api/runs/live": () => ({
                status: 200,
                body: { halted: false, halt_reason: null, runs: [], limits: null },
            }),
            "POST /api/voice/speak": () => ({ status: 200, body: { audio_base64: "", mime: "" } }),
        });
        render(<Nucleo />);
        const source = Source.instances[0];
        act(() => source.open());
        const spoken = () =>
            fetch.mock.calls
                .filter(([url]) => String(url).endsWith("/api/voice/speak"))
                .map(([, init]) => JSON.parse(String(init?.body)).text as string);
        return { source, spoken };
    }

    function planEvent(runId: string, steps: PlanStep[], parent: string | null = null) {
        return {
            event_type: "plan.updated",
            run_id: runId,
            parent_run_id: parent,
            timestamp: "2026-11-30T10:00:00",
            details: { steps },
        };
    }

    it("says a long command has started, then each step of its plan", async () => {
        configureVoice({ enabled: true });
        const { source, spoken } = start();
        liveCommands.set("cmd-1", { adrift: false });
        liveCommands.set("cmd-2", { adrift: false });

        act(() => source.emit("answer.class", { command_id: "cmd-1", guess: "long" }));
        await waitFor(() => expect(spoken()).toEqual(["Ci lavoro."]));

        // A simple one says nothing: its answer comes soon.
        act(() => source.emit("answer.class", { command_id: "cmd-2", guess: "simple" }));

        act(() =>
            source.emit("engine.event", planEvent("run-1", plan("doing", "pending", "pending")))
        );
        await waitFor(() => expect(spoken()).toContain("Passo 1 di 3: step 1."));
        // The same step again (a note added): not said twice.
        act(() =>
            source.emit("engine.event", planEvent("run-1", plan("doing", "pending", "pending")))
        );
        act(() =>
            source.emit("engine.event", planEvent("run-1", plan("done", "doing", "pending")))
        );
        await waitFor(() => expect(spoken()).toContain("Passo 2 di 3: step 2."));
        // A subagent's plan is for its parent, not for the user.
        act(() =>
            source.emit("engine.event", planEvent("run-9", plan("doing", "pending"), "run-1"))
        );

        await new Promise((resolve) => setTimeout(resolve, 50));
        expect(spoken()).toEqual(["Ci lavoro.", "Passo 1 di 3: step 1.", "Passo 2 di 3: step 2."]);
    });

    it("says nothing with the voice off", async () => {
        configureVoice({ enabled: false });
        const { source, spoken } = start();
        liveCommands.set("cmd-1", { adrift: false });

        act(() => source.emit("answer.class", { command_id: "cmd-1", guess: "long" }));
        act(() => source.emit("engine.event", planEvent("run-1", plan("doing", "pending"))));

        await new Promise((resolve) => setTimeout(resolve, 50));
        expect(spoken()).toEqual([]);
    });
});

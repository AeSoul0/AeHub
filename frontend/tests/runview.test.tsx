/**
 * @file frontend/tests/runview.test.tsx
 * @description Tests of the page of one run (/control-plane/runs/view?id=…):
 * no id, an id that is not in the workspace, a run that loads and can be
 * stopped, and a failed read that «Riprova» recovers (Z2).
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import RunPage from "@/app/control-plane/runs/view/page";
import type { RunDetail } from "@/components/control-plane/runDetailTypes";
import type { Timeline } from "@/components/control-plane/RunTimeline";
import { chooseLanguage } from "@/lib/i18n";

import { installEventSource, stubFetch } from "./helpers";

let query = "";
vi.mock("next/navigation", () => ({
    useSearchParams: () => new URLSearchParams(query),
}));

beforeEach(() => {
    chooseLanguage("it");
    installEventSource();
});

function run(overrides: Partial<RunDetail> = {}): RunDetail {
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

const TIMELINE: Timeline = {
    run_id: "run-1",
    truncated: false,
    events: [],
    limits: {
        max_run_cost: 1,
        max_run_seconds: 600,
        max_failed_tool_calls: 3,
        max_files_modified: 10,
        max_subagents: 3,
        monthly_budget: 5,
    },
};

describe("the page of one run", () => {
    it("says so when no run is chosen, and reads nothing", () => {
        query = "";
        const fetch = stubFetch({});
        render(<RunPage />);

        expect(screen.getByText("Nessuna run selezionata.")).toBeInTheDocument();
        expect(fetch).not.toHaveBeenCalled();
    });

    it("says so when the run is not in the workspace", async () => {
        query = "id=run-404";
        stubFetch({
            "GET /api/runs/run-404": () => ({ status: 404, body: { detail: "not found" } }),
            "GET /api/runs/run-404/events": () => ({ status: 404, body: { detail: "not found" } }),
        });
        render(<RunPage />);

        expect(
            await screen.findByText("Nessuna run con questo id nel tuo workspace.")
        ).toBeInTheDocument();
        expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    });

    it("loads the run, and stops it from the page", async () => {
        query = "id=run-1";
        let status = "running";
        const fetch = stubFetch({
            "GET /api/runs/run-1": () => ({ body: run({ status }) }),
            "GET /api/runs/run-1/events": () => ({ body: TIMELINE }),
            "POST /api/runs/run-1/cancel": () => {
                status = "cancelled";
                return { body: { ok: true } };
            },
        });
        render(<RunPage />);

        expect(screen.getByText("Caricamento…")).toHaveAttribute("role", "status");
        expect(await screen.findByText("Riassumi la pagina.")).toBeInTheDocument();
        expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("run-1");

        fireEvent.click(
            within(screen.getByTestId("run-status")).getByRole("button", { name: /ferma/i })
        );
        await waitFor(() =>
            expect(fetch).toHaveBeenCalledWith(
                expect.stringContaining("/api/runs/run-1/cancel"),
                expect.objectContaining({ method: "POST" })
            )
        );
        await waitFor(() =>
            expect(
                within(screen.getByTestId("run-status")).queryByRole("button")
            ).not.toBeInTheDocument()
        );
    });

    it("offers «Riprova» when the read fails", async () => {
        query = "id=run-1";
        let fail = true;
        stubFetch({
            "GET /api/runs/run-1": () =>
                fail
                    ? { status: 503, body: { detail: "database down" } }
                    : { body: run({ status: "completed", result: "Fatto." }) },
            "GET /api/runs/run-1/events": () => ({ body: TIMELINE }),
        });
        render(<RunPage />);

        const alert = await screen.findByRole("alert");
        expect(alert).toHaveTextContent("database down");

        fail = false;
        fireEvent.click(within(alert).getByRole("button", { name: "Riprova" }));
        expect(await screen.findByText("Fatto.")).toBeInTheDocument();
        expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    });
});

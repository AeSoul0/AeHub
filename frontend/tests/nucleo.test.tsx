/**
 * @file frontend/tests/nucleo.test.tsx
 * @description Nucleo interaction, live updates and navigation while a command runs.
 */
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import Nucleo from "@/components/nucleo/Nucleo";
import { chooseLanguage } from "@/lib/i18n";
import { keepBackgroundOutcome, liveCommands } from "@/lib/nucleo/keep";

import { installEventSource, stubFetch } from "./helpers";
import { LIMITS, engine, pendingApproval } from "./runFixtures";

beforeEach(() => chooseLanguage("it"));

function liveRun(usage: Partial<Record<string, number>> = {}) {
    return {
        run_id: "run-1",
        session_id: "s",
        principal_id: "u",
        task: "Accendi la luce",
        started_at: "2026-10-24T10:00:00",
        cancelling: false,
        usage: {
            cost: 0,
            total_tokens: 0,
            model_calls: 0,
            tool_calls: 0,
            failed_tool_calls: 0,
            files_modified: 0,
            active_seconds: 0,
            ...usage,
        },
    };
}

function liveView(extra: Record<string, unknown> = {}) {
    return { halted: false, halt_reason: null, limits: LIMITS, runs: [], ...extra };
}

describe("Nucleo", () => {
    beforeEach(() => {
        // jsdom has no canvas: the sphere simply does not draw.
        vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
    });

    it("clears stale thinking on return and retains a failure received away from the Nucleo", async () => {
        const Source = installEventSource();
        stubFetch({
            "GET /api/approvals": () => ({ status: 200, body: [] }),
            "GET /api/runs/live": () => ({ status: 200, body: liveView() }),
        });
        const first = render(<Nucleo />);
        act(() => Source.instances[0].emit("engine.event", { ...engine("run.started") }));
        expect(screen.getByText("STA RAGIONANDO")).toBeInTheDocument();
        first.unmount();

        liveCommands.set("background-command", { adrift: true });
        keepBackgroundOutcome(
            "answer.failed",
            { command_id: "background-command", detail: "Quota esaurita" },
            "Comando fallito:"
        );
        expect(liveCommands.has("background-command")).toBe(false);

        render(<Nucleo />);
        expect(screen.getByText("Comando fallito: Quota esaurita")).toBeInTheDocument();
        act(() => Source.instances.at(-1)?.open());
        expect(await screen.findByText("IN ATTESA")).toBeInTheDocument();
    });

    it("follows the engine and decides an approval", async () => {
        const Source = installEventSource();
        let pending: unknown[] = [];
        const fetch = stubFetch({
            "GET /api/approvals": () => ({ status: 200, body: pending }),
            "GET /api/runs/stats": () => ({
                status: 200,
                body: { budget: { month_spent: 0.21, monthly_budget: 2 } },
            }),
            "GET /api/runs/live": () => ({ status: 200, body: liveView() }),
            "POST /api/approvals/ap-1": () => ({
                status: 200,
                body: { id: "ap-1", decision: "allow" },
            }),
        });

        render(<Nucleo />);
        const source = Source.instances[0];
        act(() => source.open());

        expect(screen.getByText("Limiti")).toBeInTheDocument();
        expect(screen.queryByText("$0.21")).not.toBeInTheDocument();
        expect(screen.getByText("IN ATTESA")).toBeInTheDocument();

        act(() => {
            source.emit("engine.event", {
                event_type: "run.started",
                run_id: "run-1",
                timestamp: "2026-10-24T10:00:00",
            });
            source.emit("engine.event", {
                event_type: "model.called",
                run_id: "run-1",
                model: "claude-sonnet-5-5",
                tokens: 900,
                cost: 0.002,
            });
        });
        expect(screen.getByText("run.started")).toBeInTheDocument();
        expect(screen.getByText("STA RAGIONANDO")).toBeInTheDocument();
        expect(screen.getByText("claude-sonnet-5-5")).toBeInTheDocument();

        pending = pendingApproval();
        act(() =>
            source.emit("approval.requested", {
                approval_id: "ap-1",
                run_id: "run-1",
                tool: "home_unlock",
            })
        );

        const allow = await screen.findByRole("button", { name: "Consenti" });
        expect(screen.getByText("ATTENDE LA TUA APPROVAZIONE")).toBeInTheDocument();
        // A screen reader hears the request at once.
        expect(screen.getByTestId("approval-announcement")).toHaveTextContent(
            "Approvazione richiesta: home_unlock, rischio HIGH."
        );
        expect(screen.getByText("door: ingresso")).toBeInTheDocument();

        pending = [];
        fireEvent.click(allow);
        await waitFor(() =>
            expect(screen.queryByRole("button", { name: "Consenti" })).not.toBeInTheDocument()
        );
        expect(screen.getByTestId("approval-announcement")).toBeEmptyDOMElement();

        const decision = fetch.mock.calls.find(([, init]) => init?.method === "POST");
        expect(JSON.parse(String(decision?.[1]?.body))).toEqual({ decision: "allow" });
    });

    it("sends a typed command and shows the answer", async () => {
        installEventSource();
        const fetch = stubFetch({
            "GET /api/approvals": () => ({ status: 200, body: [] }),
            "GET /api/runs/stats": () => ({
                status: 200,
                body: { budget: { month_spent: null, monthly_budget: 2 } },
            }),
            "GET /api/runs/live": () => ({ status: 200, body: liveView() }),
            "POST /api/orchestrator/ask": () => ({
                status: 200,
                body: { transcription: "Luce accesa.", audio_base64: "" },
            }),
        });

        render(<Nucleo />);
        fireEvent.change(screen.getByRole("textbox", { name: "Comando" }), {
            target: { value: "Accendi la luce" },
        });
        fireEvent.click(screen.getByRole("button", { name: "INVIA" }));

        expect(await screen.findByText("Luce accesa.")).toBeInTheDocument();
        expect(screen.getByText("Accendi la luce")).toBeInTheDocument();
        // The complete answer, once, for a screen reader; never the command itself.
        expect(screen.getByTestId("answer-announcement")).toHaveTextContent("ÆHub: Luce accesa.");

        const ask = fetch.mock.calls.find(([url]) => String(url).endsWith("/api/orchestrator/ask"));
        expect((ask?.[1]?.body as FormData).get("text")).toBe("Accendi la luce");
    });

    it("lists past conversations, goes on in one and starts a new one (N6)", async () => {
        installEventSource();
        const fetch = stubFetch({
            "GET /api/approvals": () => ({ status: 200, body: [] }),
            "GET /api/runs/stats": () => ({
                status: 200,
                body: { budget: { month_spent: null, monthly_budget: 2 } },
            }),
            "GET /api/runs/live": () => ({ status: 200, body: liveView() }),
            "GET /api/conversations": () => ({
                status: 200,
                body: {
                    total: 2,
                    conversations: [
                        {
                            id: "trip",
                            title: "Organizza il viaggio",
                            turns: 2,
                            started_at: null,
                            updated_at: null,
                            match: null,
                        },
                        {
                            id: "",
                            title: "Che ore sono?",
                            turns: 1,
                            started_at: null,
                            updated_at: null,
                            match: null,
                        },
                    ],
                },
            }),
            "GET /api/conversations/trip": () => ({
                status: 200,
                body: {
                    id: "trip",
                    total: 2,
                    turns: [
                        {
                            run_id: "r1",
                            task: "Organizza il viaggio",
                            answer: "Ecco il piano.",
                            status: "completed",
                            channel: "voice",
                            created_at: null,
                            full_in_run: true,
                        },
                        {
                            run_id: "r2",
                            task: "Aggiungi un museo",
                            answer: "Comando fermato.",
                            status: "cancelled",
                            channel: "text",
                            created_at: null,
                        },
                    ],
                },
            }),
            "GET /api/conversations/_": () => ({
                status: 200,
                body: {
                    id: "",
                    total: 1,
                    turns: [
                        {
                            run_id: "r0",
                            task: "Che ore sono?",
                            answer: "Le 9.",
                            status: "completed",
                            channel: "text",
                            created_at: null,
                        },
                    ],
                },
            }),
            "POST /api/orchestrator/ask": () => ({
                status: 200,
                body: {
                    transcription: "Fatto.",
                    audio_base64: "",
                    run_id: "r3",
                    full_in_run: true,
                },
            }),
        });

        render(<Nucleo />);
        fireEvent.click(screen.getByRole("button", { name: /CRONOLOGIA/ }));
        fireEvent.click(await screen.findByRole("button", { name: /Organizza il viaggio/ }));

        // Its turns are back in the conversation, and the next command goes on in it.
        expect(await screen.findByText("Ecco il piano.")).toBeInTheDocument();
        expect(screen.getByText("Comando fermato.")).toBeInTheDocument();
        // Z2b: the conversation has what was said; the run's history has it all.
        const fullAnswers = () =>
            screen
                .queryAllByRole("link", { name: /Risposta completa/ })
                .map((link) => link.getAttribute("href"));
        expect(fullAnswers()).toEqual(["/control-plane/runs/view?id=r1"]);
        fireEvent.change(screen.getByRole("textbox", { name: "Comando" }), {
            target: { value: "E il ritorno?" },
        });
        fireEvent.click(screen.getByRole("button", { name: "INVIA" }));
        expect(await screen.findByText("Fatto.")).toBeInTheDocument();
        expect(fullAnswers()).toEqual([
            "/control-plane/runs/view?id=r1",
            "/control-plane/runs/view?id=r3",
        ]);
        const asks = () =>
            fetch.mock.calls.filter(([url]) => String(url).endsWith("/api/orchestrator/ask"));
        expect((asks()[0][1]?.body as FormData).get("conversation")).toBe("trip");
        expect(window.localStorage.getItem("aehub.nucleo.conversation")).toBe("trip");

        // The principal's own session is the conversation "" (its path is /_).
        fireEvent.click(screen.getByRole("button", { name: /CRONOLOGIA/ }));
        fireEvent.click(await screen.findByRole("button", { name: /Che ore sono\?/ }));
        expect(await screen.findByText("Le 9.")).toBeInTheDocument();
        expect(window.localStorage.getItem("aehub.nucleo.conversation")).toBe("_");

        // A new one starts empty, with an id of its own.
        fireEvent.click(screen.getByRole("button", { name: /CRONOLOGIA/ }));
        fireEvent.click(await screen.findByRole("button", { name: "Nuova conversazione" }));
        expect(screen.queryByText("Le 9.")).not.toBeInTheDocument();
        fireEvent.change(screen.getByRole("textbox", { name: "Comando" }), {
            target: { value: "Ciao" },
        });
        fireEvent.click(screen.getByRole("button", { name: "INVIA" }));
        await waitFor(() => expect(asks()).toHaveLength(2));
        const fresh = (asks()[1][1]?.body as FormData).get("conversation");
        expect(fresh).toMatch(/^[A-Za-z0-9-]{1,64}$/);
        expect(fresh).not.toBe("trip");

        // The search goes to the backend, with what was typed.
        fireEvent.click(screen.getByRole("button", { name: /CRONOLOGIA/ }));
        fireEvent.change(screen.getByRole("searchbox", { name: "Cerca nelle conversazioni" }), {
            target: { value: "museo" },
        });
        await waitFor(() =>
            expect(
                fetch.mock.calls.some(
                    ([url]) => new URL(String(url)).searchParams.get("q") === "museo"
                )
            ).toBe(true)
        );
    });

    it("speaks the answer of a voice run resumed after an approval", async () => {
        const Source = installEventSource();
        const fetch = stubFetch({
            "GET /api/approvals": () => ({ status: 200, body: [] }),
            "GET /api/runs/stats": () => ({
                status: 200,
                body: { budget: { month_spent: 0, monthly_budget: 2 } },
            }),
            "GET /api/runs/live": () => ({ status: 200, body: liveView() }),
            "POST /api/voice/speak": () => ({
                status: 200,
                body: { audio_base64: "", audio_mime: "" },
            }),
        });

        render(<Nucleo />);
        act(() => Source.instances[0].open());

        act(() =>
            Source.instances[0].emit("run.resumed", {
                run_id: "run-1",
                result: "Garage chiuso.",
                input_channel: "text",
            })
        );
        expect(await screen.findByText("Garage chiuso.")).toBeInTheDocument();

        act(() =>
            Source.instances[0].emit("run.resumed", {
                run_id: "run-2",
                result: "Garage aperto.",
                input_channel: "voice",
            })
        );
        expect(await screen.findByText("Garage aperto.")).toBeInTheDocument();

        await waitFor(() => {
            const spoken = fetch.mock.calls.filter(([url]) =>
                String(url).endsWith("/api/voice/speak")
            );
            expect(spoken).toHaveLength(1);
            // Sentence by sentence (N1), with the length of the whole reply.
            expect(JSON.parse(String(spoken[0][1]?.body))).toEqual({
                text: "Garage aperto.",
                reply_chars: 14,
            });
        });
    });

    it("hides a pane and brings it back", () => {
        installEventSource();
        stubFetch({
            "GET /api/approvals": () => ({ status: 200, body: [] }),
            "GET /api/runs/stats": () => ({
                status: 200,
                body: { budget: { month_spent: 0, monthly_budget: 2 } },
            }),
            "GET /api/runs/live": () => ({ status: 200, body: liveView() }),
        });

        render(<Nucleo />);
        const toggle = screen.getByRole("button", { name: "MOTORE" });
        const pane = document.getElementById("nucleo-events");

        expect(pane).toBeVisible();
        fireEvent.click(toggle);
        expect(toggle).toHaveAttribute("aria-pressed", "false");
        expect(pane).not.toBeVisible();
        fireEvent.click(toggle);
        expect(pane).toBeVisible();
    });

    it("follows a run against its limits and stops it, then everything", async () => {
        const Source = installEventSource();
        let halted = false;
        const fetch = stubFetch({
            "GET /api/approvals": () => ({ status: 200, body: [] }),
            "GET /api/runs/stats": () => ({
                status: 200,
                body: { budget: { month_spent: 0, monthly_budget: 30 } },
            }),
            "GET /api/runs/live": () => ({
                status: 200,
                body: liveView({ halted, runs: halted ? [] : [liveRun({ cost: 0.5 })] }),
            }),
            "POST /api/runs/run-1/cancel": () => ({
                status: 200,
                body: { run_id: "run-1", status: "cancelling" },
            }),
            "POST /api/runs/stop-all": () => {
                halted = true;
                return { status: 200, body: { halted: true, cancelled_runs: 1 } };
            },
        });

        render(<Nucleo />);
        act(() => Source.instances[0].open());

        fireEvent.click(screen.getByRole("button", { name: /^RUN/ }));
        expect(await screen.findByText("Accendi la luce")).toBeInTheDocument();
        const limits = screen.getByRole("list", { name: /^Limiti della run/ });
        expect(limits).toHaveTextContent("$0.5000 / $2.00");

        // The totals move with the live events, without asking again.
        act(() =>
            Source.instances[0].emit("engine.event", {
                event_type: "model.called",
                run_id: "run-1",
                cost: 1.3,
                details: {
                    usage: {
                        cost: 1.8,
                        failed_tool_calls: 0,
                        files_modified: 0,
                        active_seconds: 4,
                    },
                },
            })
        );
        expect(limits).toHaveTextContent("$1.80 / $2.00");
        expect(screen.getByText("Σ $1.80")).toBeInTheDocument();

        fireEvent.click(screen.getByRole("button", { name: "Ferma la run" }));
        await waitFor(() =>
            expect(
                fetch.mock.calls.some(([url]) => String(url).endsWith("/api/runs/run-1/cancel"))
            ).toBe(true)
        );

        const stopAll = screen.getByRole("button", { name: "FERMA TUTTO" });
        fireEvent.click(stopAll);
        expect(fetch.mock.calls.some(([url]) => String(url).endsWith("/api/runs/stop-all"))).toBe(
            false
        );
        fireEvent.click(screen.getByRole("button", { name: "CONFERMI? FERMA TUTTO" }));

        expect(
            await screen.findByRole("button", { name: "MOTORE FERMO · RIPRENDI" })
        ).toBeInTheDocument();
        // In the conversation, and once more for a screen reader.
        expect(screen.getAllByText(/Motore fermato/)).toHaveLength(2);
        expect(screen.getByTestId("answer-announcement")).toHaveTextContent(/Motore fermato/);
    });
});

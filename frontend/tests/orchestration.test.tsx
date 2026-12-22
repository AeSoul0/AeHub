/**
 * @file frontend/tests/orchestration.test.tsx
 * @description Tests of the orchestration views: Critic verdicts, the run tree and the composer.
 */
import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { chooseLanguage } from "@/lib/i18n";
import RunsPage from "@/app/control-plane/runs/page";
import RunDetailView from "@/components/control-plane/RunDetailView";
import type { RunDetail } from "@/components/control-plane/runDetailTypes";
import RunTimeline from "@/components/control-plane/RunTimeline";
import CommandDock from "@/components/nucleo/CommandDock";
import Nucleo from "@/components/nucleo/Nucleo";
import { type EngineEvent } from "@/lib/nucleo/engine";
import { attemptText, describe as describeEvent, roleName } from "@/lib/nucleo/engineLog";
import { meters, treeRows } from "@/lib/nucleo/runMeters";
import { EMPTY_USAGE, toUsage, type TrackedRun } from "@/lib/nucleo/runTypes";

import { installEventSource, stubFetch } from "./helpers";
import { LIMITS, historyStats, idleRoutes, liveView } from "./runFixtures";

// These tests read the Italian interface; interface.test.tsx covers the English default.
beforeEach(() => chooseLanguage("it"));

it("opens the picker before choosing local files and sends the remaining attachment", async () => {
    stubFetch({ "GET /api/documents": () => ({ body: { files: [] } }) });
    const send = vi.fn();
    render(
        <CommandDock
            listening={false}
            busy={false}
            onMic={vi.fn()}
            voiceOn={false}
            onVoice={vi.fn()}
            onSend={send}
            wake={null}
            wakeStatus={null}
        />
    );

    const picker = screen.getByLabelText("Allega immagini o file", { selector: "input" });
    const open = vi.spyOn(picker, "click");
    fireEvent.click(screen.getByRole("button", { name: "Allega immagini o file" }));
    expect(await screen.findByRole("dialog", { name: "Allega immagini o file" })).toBeVisible();
    expect(open).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("menuitem", { name: /Carica da questo dispositivo/ }));
    expect(open).toHaveBeenCalledOnce();

    const image = new File(["screenshot"], "screen.webp", { type: "image/webp" });
    const notes = new File(["notes"], "notes.txt", { type: "text/plain" });
    fireEvent.change(picker, { target: { files: [image, notes] } });
    fireEvent.click(screen.getByRole("button", { name: "Rimuovi notes.txt" }));
    fireEvent.click(screen.getByRole("button", { name: "INVIA" }));

    expect(send).toHaveBeenCalledWith("Esamina i file allegati.", [image], false);
    expect(screen.queryByText("screen.webp")).not.toBeInTheDocument();
});

function engine(event_type: string, extra: Partial<EngineEvent> = {}): EngineEvent {
    return { event_type, run_id: "run-1234", timestamp: "2026-11-04T10:00:00", ...extra };
}

function tracked(extra: Partial<TrackedRun> = {}): TrackedRun {
    return {
        id: "run-1",
        parentId: null,
        task: null,
        status: "running",
        usage: { ...EMPTY_USAGE, subagents: 1 },
        usageAt: 0,
        startedAt: 0,
        endedAt: null,
        steps: [],
        ...extra,
    };
}

function detail(extra: Partial<RunDetail> = {}): RunDetail {
    return {
        estimate: null,
        run_id: "run-parent",
        parent_run_id: null,
        session_id: "s1",
        principal_id: "u1",
        role: "admin",
        status: "completed",
        created_at: "2026-11-04T10:00:00",
        updated_at: "2026-11-04T10:01:00",
        task: { description: "Delegate the summary.", role: "architect" },
        attempts: 1,
        turn: 2,
        result: "Done.",
        error: null,
        errors: [],
        usage: {
            cost: 0.5,
            model_calls: 2,
            tool_calls: 1,
            total_tokens: 900,
            subagents: 1,
            subagent_cost: 0.2,
        },
        untrusted_context: true,
        exposed_tools: null,
        pending_tool_call: null,
        queued_tool_calls: [],
        last_feedback: null,
        observations: [],
        audit: [],
        plan: [],
        subagents: [
            {
                run_id: "run-child-1",
                role: "research",
                status: "completed",
                task: "Summarise the notes.",
                cost: 0.2,
                created_at: "2026-11-04T10:00:10",
            },
        ],
        ...extra,
    };
}

describe("the Critic's verdicts", () => {
    it("say which attempt out of how many, and why", () => {
        const rejected = engine("checker.rejected", {
            attempt: 1,
            details: { max_attempts: 3, retry_instruction: "Answer in one word." },
        });
        expect(describeEvent(rejected, "it")).toMatchObject({
            detail: "tentativo 1 di 3 · respinto · Answer in one word.",
            kind: "critic",
        });
        expect(
            describeEvent(
                engine("checker.accepted", { attempt: 2, details: { max_attempts: 3 } }),
                "it"
            ).detail
        ).toBe("tentativo 2 di 3 · accettato");
        expect(
            describeEvent(
                engine("retry.requested", { attempt: 2, details: { max_attempts: 3 } }),
                "it"
            ).detail
        ).toBe("tentativo 2 di 3");

        const failed = describeEvent(
            engine("checker.failed", {
                attempt: 1,
                details: { max_attempts: 3, reason: "Cannot be fixed." },
            }),
            "it"
        );
        expect(failed).toMatchObject({
            detail: "tentativo 1 di 3 · bocciato · Cannot be fixed.",
            kind: "deny",
        });

        // An older event without the attempt still reads.
        expect(attemptText(engine("checker.accepted"), "it")).toBe("");
        expect(describeEvent(engine("checker.accepted"), "it").detail).toBe("accettato");
        // ADR-118: delivered without the Critic's check, with its note.
        const unverified = engine("checker.accepted", {
            attempt: 2,
            details: {
                max_attempts: 2,
                unverified: "Nota: il Critic non ha potuto verificare questa risposta.",
            },
        });
        expect(describeEvent(unverified, "it").detail).toBe(
            "tentativo 2 di 2 · consegnata senza il controllo del Critic · Nota: il Critic non ha potuto verificare questa risposta."
        );
        expect(describeEvent(unverified, "en").detail).toContain(
            "delivered without the Critic's check"
        );
    });

    it("show in the run timeline", () => {
        render(
            <RunTimeline
                timeline={{
                    run_id: "run-1234",
                    truncated: false,
                    limits: LIMITS,
                    events: [
                        engine("run.started", { role: "research" }),
                        engine("checker.rejected", {
                            attempt: 1,
                            details: { max_attempts: 3, retry_instruction: "Be brief." },
                        }),
                        engine("checker.accepted", { attempt: 2, details: { max_attempts: 3 } }),
                    ],
                }}
            />
        );

        expect(screen.getByText("run run- · ruolo Research")).toBeInTheDocument();
        expect(screen.getByText("tentativo 1 di 3 · respinto · Be brief.")).toBeInTheDocument();
        expect(screen.getByText("tentativo 2 di 3 · accettato")).toBeInTheDocument();
    });
});

describe("the run tree", () => {
    it("puts each subagent right after its parent, oldest first", () => {
        const runs = [
            { run_id: "c2", parent_run_id: "p", created_at: "2026-11-04T10:02:00" },
            { run_id: "c1", parent_run_id: "p", created_at: "2026-11-04T10:01:00" },
            { run_id: "p", parent_run_id: null, created_at: "2026-11-04T10:00:00" },
            { run_id: "orphan", parent_run_id: "gone", created_at: "2026-11-04T09:00:00" },
            { run_id: "old", parent_run_id: null, created_at: "2026-11-04T08:00:00" },
        ];

        expect(
            treeRows(runs, (run) => run.created_at).map(
                ({ run, depth }) => `${run.run_id}:${depth}`
            )
        ).toEqual(["p:0", "c1:1", "c2:1", "orphan:0", "old:0"]);
    });

    it("counts the subagents of a run that may delegate", () => {
        const byKey = (run: TrackedRun, limits = LIMITS) =>
            Object.fromEntries(meters(run, limits, 0, "it").map((item) => [item.key, item]));

        expect(byKey(tracked()).subagents).toMatchObject({ text: "1 / 3", level: "ok" });
        // A subagent cannot delegate, and with the limit at 0 nobody can.
        expect(byKey(tracked({ parentId: "run-0" })).subagents).toBeUndefined();
        expect(byKey(tracked(), { ...LIMITS, max_subagents: 0 }).subagents).toBeUndefined();
        expect(toUsage({ subagents: 2, subagent_cost: 0.3 })).toMatchObject({
            subagents: 2,
            subagent_cost: 0.3,
        });
        expect(roleName("fast_worker")).toBe("Fast Worker");
        expect(roleName(null)).toBe("");
    });

    it("lists the subagents and the chosen role of a run", () => {
        render(<RunDetailView run={detail()} />);

        expect(screen.getByText("Architect, scelto per il comando")).toBeInTheDocument();
        expect(screen.getByText(/1 sub-agenti per \$0\.2000/)).toBeInTheDocument();

        const list = screen.getByRole("list", { name: "Sub-agenti della run" });
        expect(within(list).getByRole("link", { name: "run-chil" })).toHaveAttribute(
            "href",
            "/control-plane/runs/view?id=run-child-1"
        );
        expect(within(list).getByText("Research")).toBeInTheDocument();
        expect(within(list).getByText("Summarise the notes.")).toBeInTheDocument();
    });

    it("says who chose the role of a subagent, and when nobody did", () => {
        const { unmount } = render(
            <RunDetailView
                run={detail({
                    parent_run_id: "run-parent",
                    task: { description: "x", role: "research" },
                    subagents: [],
                })}
            />
        );
        expect(screen.getByText("Research, scelto dalla run padre")).toBeInTheDocument();
        expect(
            screen.queryByRole("list", { name: "Sub-agenti della run" })
        ).not.toBeInTheDocument();
        unmount();

        render(<RunDetailView run={detail({ task: { description: "x" }, subagents: [] })} />);
        expect(screen.getByText("scelto dal triage")).toBeInTheDocument();
    });

    it("shows the history as a tree", async () => {
        installEventSource();
        const row = (
            run_id: string,
            parent_run_id: string | null,
            created_at: string,
            chosen_role: string | null
        ) => ({
            run_id,
            parent_run_id,
            session_id: "s",
            role: "admin",
            chosen_role,
            status: "completed",
            task: `task ${run_id}`,
            created_at,
            updated_at: null,
            error: null,
            usage: EMPTY_USAGE,
        });
        stubFetch({
            "GET /api/runs/live": () => ({ body: liveView() }),
            "GET /api/runs/stats": () => ({ body: historyStats("2026-11", 0) }),
            "GET /api/runs": () => ({
                body: {
                    total: 3,
                    limit: 50,
                    offset: 0,
                    runs: [
                        row("run-child000", "run-parent0", "2026-11-04T10:01:00", "research"),
                        row("run-parent0", null, "2026-11-04T10:00:00", "architect"),
                        row("run-other00", null, "2026-11-04T09:00:00", null),
                    ],
                },
            }),
        });

        render(<RunsPage />);

        await screen.findByRole("link", { name: "run-chil" });
        const links = screen.getAllByRole("link").map((link) => link.textContent);
        expect(links.filter((text) => text?.startsWith("run-"))).toEqual([
            "run-pare",
            "run-chil",
            "run-othe",
        ]);
        expect(screen.getByText("sub-agente · Research")).toBeInTheDocument();
        expect(screen.getByText("ruolo Architect")).toBeInTheDocument();
    });
});

describe("sending a command with automatic routing", () => {
    it("sends an indexed search result and leaves the role selection to the server", async () => {
        installEventSource();
        const fetch = stubFetch({
            ...idleRoutes(),
            "GET /api/documents": () => ({
                body: {
                    files: [
                        { path: "manual.pdf", size: 1024, chunks: 2 },
                        { path: "summary.txt", size: 120, chunks: 1 },
                    ],
                },
            }),
            "GET /api/documents/search": () => ({
                body: { hits: [{ path: "manual.pdf" }, { path: "manual.pdf" }] },
            }),
            "POST /api/orchestrator/ask": () => ({
                body: { transcription: "Fatto.", audio_base64: "" },
            }),
        });

        render(<Nucleo />);
        expect(
            screen.queryByRole("combobox", { name: "Ruolo del comando" })
        ).not.toBeInTheDocument();
        const plus = screen.getByRole("button", { name: "Allega immagini o file" });
        fireEvent.click(plus);
        fireEvent.click(
            await screen.findByRole("menuitem", { name: /Cerca nei documenti indicizzati/ })
        );
        const search = screen.getByRole("searchbox", { name: "Cerca nei file indicizzati" });
        expect(search).toHaveFocus();
        fireEvent.change(search, { target: { value: "contratto" } });
        const pick = await screen.findByRole("button", { name: /manual\.pdf/ });
        fireEvent.click(pick);
        expect(plus).toHaveFocus();
        expect(
            screen.queryByRole("dialog", { name: "Allega immagini o file" })
        ).not.toBeInTheDocument();

        fireEvent.change(screen.getByRole("textbox", { name: "Comando" }), {
            target: { value: "Riassumi il contratto" },
        });
        fireEvent.click(screen.getByRole("button", { name: "INVIA" }));
        await screen.findByText("Fatto.");

        const forms = fetch.mock.calls
            .filter(([url]) => String(url).endsWith("/api/orchestrator/ask"))
            .map(([, init]) => init?.body as FormData);
        expect(forms).toHaveLength(1);
        expect(forms[0].get("text")).toBe("Riassumi il contratto");
        expect(forms[0].get("role")).toBeNull();
        expect(forms[0].getAll("document_paths")).toEqual(["manual.pdf"]);
        expect(
            fetch.mock.calls.some(
                ([url]) => new URL(String(url)).searchParams.get("q") === "contratto"
            )
        ).toBe(true);
    });

    it("browses the allowed folders in the popup and sends the chosen file by path", async () => {
        installEventSource();
        const fetch = stubFetch({
            ...idleRoutes(),
            "GET /api/documents": () => ({ body: { files: [] } }),
            "GET /api/documents/browse": (url: URL) => ({
                body: url.searchParams.get("path")
                    ? {
                          path: "/home/me/Documents",
                          parent: null,
                          folders: [],
                          files: [
                              { name: "plan.md", path: "/home/me/Documents/plan.md", size: 2048 },
                          ],
                          truncated: false,
                      }
                    : {
                          path: null,
                          parent: null,
                          folders: [{ name: "Documents", path: "/home/me/Documents", size: null }],
                          files: [],
                          truncated: false,
                      },
            }),
            "POST /api/orchestrator/ask": () => ({
                body: { transcription: "Letto.", audio_base64: "" },
            }),
        });

        render(<Nucleo />);
        const plus = screen.getByRole("button", { name: "Allega immagini o file" });
        fireEvent.click(plus);
        fireEvent.click(
            await screen.findByRole("menuitem", { name: /Sfoglia le cartelle consentite/ })
        );
        fireEvent.click(await screen.findByRole("button", { name: "Documents" }));
        fireEvent.click(await screen.findByRole("button", { name: /plan\.md/ }));
        expect(plus).toHaveFocus();
        expect(screen.getByText("plan.md")).toBeInTheDocument();

        fireEvent.click(screen.getByRole("button", { name: "INVIA" }));
        await screen.findByText("Letto.");

        const form = fetch.mock.calls.find(([url]) =>
            String(url).endsWith("/api/orchestrator/ask")
        )?.[1]?.body as FormData;
        expect(form.getAll("file_paths")).toEqual(["/home/me/Documents/plan.md"]);
        expect(form.getAll("document_paths")).toEqual([]);
    });
});

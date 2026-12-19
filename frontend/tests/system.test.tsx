/**
 * @file frontend/tests/system.test.tsx
 * @description System status, updates, logs, offline evaluations and timings.
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import SystemPage from "@/app/control-plane/system/page";
import type { ClassTimings, TimingsView } from "@/components/control-plane/CommandTimings";
import type { EvalState, SystemView } from "@/lib/api/system";
import { seconds } from "@/lib/duration";
import { chooseLanguage } from "@/lib/i18n";

import { stubFetch } from "./helpers";

beforeEach(() => chooseLanguage("it"));

function view(extra: Partial<SystemView> = {}): SystemView {
    return {
        app: {
            version: "1.0.0",
            desktop: true,
            python: "3.12.4",
            pid: 42,
            started_at: "2026-11-06T09:00:00",
            uptime_seconds: 3700,
        },
        database: {
            ok: true,
            dialect: "postgresql",
            latency_ms: 1.4,
            revision: "0001",
            head: "0001",
            error: null,
        },
        event_bus: { kind: "memory", ok: true, error: null },
        startup: [
            {
                name: "POSTGRES_URL",
                value: "postgresql://aehub:***@127.0.0.1:5432/aehub",
                source: "environment",
            },
            { name: "AEHUB_HOST", value: "127.0.0.1", source: "default" },
            { name: "AEHUB_PG_BIN", value: null, source: "unset" },
        ],
        memory: {
            groups: {
                backend: { bytes: 300 * 1024 * 1024, processes: 1 },
                postgres: { bytes: 40 * 1024 * 1024, processes: 6 },
                browser: { bytes: 0, processes: 0 },
                window: { bytes: 120 * 1024 * 1024, processes: 4 },
                other: { bytes: 0, processes: 0 },
            },
            total_bytes: 460 * 1024 * 1024,
            machine: { total_bytes: 8 * 1024 ** 3, available_bytes: 2.5 * 1024 ** 3 },
            voice: [{ kind: "stt", config: ["base", "it"], idle_seconds: 180 }],
        },
        access_key: { can_rotate: true },
        ...extra,
    };
}

function evals(extra: Partial<EvalState> = {}): EvalState {
    return {
        status: "idle",
        started_at: null,
        finished_at: null,
        started_by: null,
        gate: false,
        baseline: true,
        metrics: {},
        cases: [],
        problems: [],
        error: null,
        ...extra,
    };
}

function timingsRow(extra: Partial<ClassTimings> = {}): ClassTimings {
    return {
        count: 0,
        failed: 0,
        total_median: null,
        total_p95: null,
        visible_median: null,
        visible_p95: null,
        word_median: null,
        phases_median: { model: null, critic: null, tools: null },
        target: { visible: 2, total: null },
        within: null,
        ...extra,
    };
}

function timings(
    classes: Partial<TimingsView["classes"]> = {},
    voice: Partial<TimingsView["voice"]> = {}
): TimingsView {
    return {
        classes: {
            instant: timingsRow({ target: { visible: 0.3, total: 0.3 } }),
            simple: timingsRow({ target: { visible: 1.5, total: 5 } }),
            tools: timingsRow(),
            agentic: timingsRow({ target: { visible: 5, total: null } }),
            ...classes,
        },
        commands: Object.values(classes).reduce((sum, row) => sum + (row?.count ?? 0), 0),
        kept: 500,
        voice: { count: 0, median: null, p95: null, target: 2, within: null, ...voice },
    };
}

function routes(extra: Record<string, () => { status: number; body: unknown }> = {}) {
    return stubFetch({
        "GET /api/system": () => ({ status: 200, body: view() }),
        "GET /api/system/evals": () => ({ status: 200, body: evals() }),
        "GET /api/system/logs": () => ({ status: 200, body: { logs: [] } }),
        "GET /api/system/timings": () => ({ status: 200, body: timings() }),
        // Without it the devices card fails and its own alert races the page's.
        "GET /api/system/access-devices": () => ({ status: 200, body: [] }),
        ...extra,
    });
}

describe("the SISTEMA page", () => {
    it("says it is loading, and offers «Riprova» when the read fails", async () => {
        let fail = true;
        routes({
            "GET /api/system": () =>
                fail
                    ? { status: 503, body: { detail: "database down" } }
                    : { status: 200, body: view() },
        });
        render(<SystemPage />);

        expect(screen.getByRole("status")).toHaveTextContent("Leggo lo stato");
        const alert = await screen.findByRole("alert");
        expect(alert).toHaveTextContent("database down");

        fail = false;
        fireEvent.click(within(alert).getByRole("button", { name: "Riprova" }));
        expect(await screen.findByRole("article", { name: "Database" })).toBeInTheDocument();
        expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    });

    it("shows the state, the memory and the startup parameters", async () => {
        routes();
        render(<SystemPage />);

        const database = await screen.findByRole("article", { name: "Database" });
        expect(within(database).getByText("raggiungibile")).toBeInTheDocument();
        expect(within(database).getByText("1.4 ms")).toBeInTheDocument();
        expect(within(database).getByText("0001, aggiornato")).toBeInTheDocument();
        expect(
            within(screen.getByRole("article", { name: "Applicazione" })).getByText("app desktop")
        ).toBeInTheDocument();
        expect(screen.getByText("In memoria, dentro il backend.")).toBeInTheDocument();

        const memory = screen.getByRole("table", { name: "Memoria dei processi" });
        expect(within(memory).getByText("PostgreSQL")).toBeInTheDocument();
        expect(within(memory).getByText("Finestra dell'app")).toBeInTheDocument();
        // A kind with no process is left out.
        expect(within(memory).queryByText("Chromium del browser")).not.toBeInTheDocument();
        expect(within(memory).getByText("460 MB")).toBeInTheDocument();
        expect(screen.getByText(/In memoria: Whisper base, ferma da 3 min/)).toBeInTheDocument();

        // In plain words, by theme; the technical name and value stay underneath.
        const startup = screen.getByRole("table", { name: "Parametri di avvio" });
        expect(
            within(startup).getByRole("columnheader", { name: "I tuoi dati" })
        ).toBeInTheDocument();
        expect(within(startup).getByRole("columnheader", { name: "Accesso" })).toBeInTheDocument();
        expect(within(startup).getByText("Database")).toBeInTheDocument();
        expect(
            within(startup).getByText("Dove si salvano conversazioni, memorie e impostazioni.")
        ).toBeInTheDocument();
        expect(within(startup).getByText("Su questo computer, porta 5432")).toBeInTheDocument();
        expect(
            within(startup).getByText(/postgresql:\/\/aehub:\*\*\*@127\.0\.0\.1:5432\/aehub/)
        ).toBeInTheDocument();
        expect(within(startup).getByText("Solo questo computer")).toBeInTheDocument();
        expect(within(startup).getByText(/AEHUB_HOST · predefinito di ÆHub/)).toBeInTheDocument();
        expect(within(startup).getByText("Trovati da soli")).toBeInTheDocument();
        expect(within(startup).getByText(/AEHUB_PG_BIN · non impostato/)).toBeInTheDocument();
    });

    it("offers in-app API documentation and links to the API's web pages", async () => {
        routes();
        render(<SystemPage />);

        const pages = await screen.findByRole("list", { name: "Pagine dell'API" });
        expect(screen.getByRole("button", { name: "Documentazione API" })).toBeVisible();
        expect(screen.getByRole("button", { name: "Schema OpenAPI" })).toBeVisible();
        const docs = within(pages).getByRole("link", { name: "Swagger UI" });
        expect(new URL(docs.getAttribute("href") ?? "").pathname).toBe("/docs");
        expect(docs).toHaveAttribute("target", "_blank");
        for (const name of [
            "ReDoc",
            "JSON OpenAPI",
            "Metriche Prometheus",
            "Controllo di salute",
        ]) {
            expect(within(pages).getByRole("link", { name })).toBeInTheDocument();
        }
    });

    it("says when the database does not answer", async () => {
        routes({
            "GET /api/system": () => ({
                status: 200,
                body: view({
                    database: {
                        ok: false,
                        dialect: "postgresql",
                        latency_ms: null,
                        revision: null,
                        head: "0001",
                        error: "OperationalError: refused",
                    },
                }),
            }),
        });
        render(<SystemPage />);

        const database = await screen.findByRole("article", { name: "Database" });
        expect(within(database).getByText("non risponde")).toBeInTheDocument();
        expect(within(database).getByText("OperationalError: refused")).toBeInTheDocument();
    });

    it("checks for a desktop update", async () => {
        routes({
            "POST /api/system/updates/check": () => ({
                status: 200,
                body: {
                    current: "1.0.0",
                    latest: "1.1.0",
                    newer: true,
                    published_at: null,
                    notes: "Correzioni.",
                    error: null,
                },
            }),
        });
        render(<SystemPage />);

        fireEvent.click(await screen.findByRole("button", { name: "Controlla adesso" }));

        // The desktop app: the app's own update window opens (the backend tells the shell).
        expect(await screen.findByTestId("update-result")).toHaveTextContent(
            "È disponibile ÆHub 1.1.0 (questa è la 1.0.0): rispondi alla finestra di aggiornamento dell'app per installarla."
        );
        expect(screen.getByText("Correzioni.")).toBeInTheDocument();
    });

    it("on the server, a newer version is installed by restarting the desktop app", async () => {
        routes({
            "GET /api/system": () => ({
                status: 200,
                body: view({ app: { ...view().app, desktop: false } }),
            }),
            "POST /api/system/updates/check": () => ({
                status: 200,
                body: {
                    current: "1.0.0",
                    latest: "1.1.0",
                    newer: true,
                    published_at: null,
                    notes: null,
                    error: null,
                },
            }),
        });
        render(<SystemPage />);

        fireEvent.click(await screen.findByRole("button", { name: "Controlla adesso" }));

        expect(await screen.findByTestId("update-result")).toHaveTextContent(
            "È disponibile ÆHub 1.1.0 (questa è la 1.0.0): riavvia l'app per installarla."
        );
    });

    it("searches and exports the flight recorder", async () => {
        const fetch = routes({
            "GET /api/system/events": () => ({
                status: 200,
                body: {
                    matched: 3,
                    truncated: true,
                    file_bytes: 2048,
                    events: [
                        {
                            event_type: "checker.rejected",
                            run_id: "run-1",
                            timestamp: "2026-11-06T10:00:02",
                            attempt: 1,
                            details: { max_attempts: 3 },
                        },
                        {
                            event_type: "tool.completed",
                            run_id: "run-1",
                            timestamp: "2026-11-06T10:00:01",
                            tool: "web_search",
                        },
                    ],
                },
            }),
            "GET /api/system/events/export": () => ({ status: 200, body: "" }),
        });
        const created = vi.fn(() => "blob:export");
        // jsdom cannot follow a download link.
        vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
        vi.stubGlobal(
            "URL",
            Object.assign(URL, { createObjectURL: created, revokeObjectURL: vi.fn() })
        );
        render(<SystemPage />);

        const form = await screen.findByRole("form", { name: "Cerca nel flight recorder" });
        fireEvent.change(within(form).getByLabelText("Tipo"), { target: { value: "tool" } });
        fireEvent.click(within(form).getByRole("button", { name: "Cerca" }));

        const table = await screen.findByRole("table", { name: "Eventi trovati" });
        expect(within(table).getByText("tentativo 1 di 3 · respinto")).toBeInTheDocument();
        expect(within(table).getByText("web_search · ok")).toBeInTheDocument();
        expect(
            screen.getByText(/3 eventi trovati, qui i 2 più recenti · file di 2 KB/)
        ).toBeInTheDocument();

        const search = fetch.mock.calls
            .map(([url]) => new URL(String(url)))
            .find((url) => url.pathname === "/api/system/events");
        expect(search?.searchParams.get("event_type")).toBe("tool");

        fireEvent.click(within(form).getByRole("button", { name: "Esporta in JSONL" }));
        await waitFor(() => expect(created).toHaveBeenCalled());
        const exported = fetch.mock.calls
            .map(([url]) => new URL(String(url)))
            .find((url) => url.pathname === "/api/system/events/export");
        expect(exported?.searchParams.get("event_type")).toBe("tool");
    });

    it("runs the evals and shows what failed", async () => {
        let state = evals();
        const fetch = routes({
            "GET /api/system/evals": () => ({ status: 200, body: state }),
            "POST /api/system/evals": () => {
                state = evals({
                    status: "failed",
                    gate: true,
                    finished_at: "2026-11-06T10:05:00",
                    metrics: { success_rate: 0.5, mean_cost: 0 },
                    cases: [
                        {
                            id: "tools_ok",
                            category: "tools",
                            passed: true,
                            critical: false,
                            status: "COMPLETED",
                            cost: 0,
                            failures: [],
                        },
                        {
                            id: "leak_blocked",
                            category: "security",
                            passed: false,
                            critical: true,
                            status: "FAILED",
                            cost: 0,
                            failures: ["secret in the answer"],
                        },
                    ],
                    problems: ["critical security cases failed: ['leak_blocked']"],
                });
                return { status: 202, body: state };
            },
        });
        render(<SystemPage />);

        expect(await screen.findByTestId("eval-status")).toHaveTextContent("mai avviati");
        fireEvent.click(screen.getByRole("button", { name: "Avvia gli eval" }));

        await waitFor(() =>
            expect(screen.getByTestId("eval-status")).toHaveTextContent("non superati")
        );
        expect(
            fetch.mock.calls.some(
                ([url, init]) =>
                    String(url).endsWith("/api/system/evals") && init?.method === "POST"
            )
        ).toBe(true);
        expect(screen.getByText("1 casi su 2 superati.", { exact: false })).toBeInTheDocument();
        const metrics = screen.getByLabelText("Metriche degli eval");
        expect(within(metrics).getByText("50%")).toBeInTheDocument();
        expect(
            within(screen.getByRole("list", { name: "Regressioni" })).getByText(/leak_blocked/)
        ).toBeInTheDocument();
        const failed = screen.getByRole("list", { name: "Casi non superati" });
        expect(within(failed).getByText("critico")).toBeInTheDocument();
        expect(within(failed).getByText("secret in the answer")).toBeInTheDocument();
    });

    it("rotates the access key after a confirmation and shows it once", async () => {
        const fetch = routes({
            "POST /api/system/access-key/rotate": () => ({
                status: 200,
                body: { key: "new-key-123", sessions_closed: 2 },
            }),
        });
        render(<SystemPage />);

        fireEvent.click(await screen.findByRole("button", { name: "Cambia la chiave" }));
        expect(fetch.mock.calls.some(([url]) => String(url).endsWith("/access-key/rotate"))).toBe(
            false
        );
        fireEvent.click(screen.getByRole("button", { name: "Conferma: cambia la chiave" }));

        expect(await screen.findByTestId("new-key")).toHaveTextContent("new-key-123");
        expect(screen.getByText("Sessioni chiuse: 2.")).toBeInTheDocument();
        const call = fetch.mock.calls.find(([url]) => String(url).endsWith("/access-key/rotate"));
        expect(JSON.parse(String(call?.[1]?.body))).toEqual({ confirm: true });
    });

    it("says where the key lives when it cannot be rotated here", async () => {
        routes({
            "GET /api/system": () => ({
                status: 200,
                body: view({ access_key: { can_rotate: false } }),
            }),
        });
        render(<SystemPage />);

        expect(
            await screen.findByText(/si cambia dove è\s+impostata, poi si riavvia/)
        ).toBeInTheDocument();
        expect(screen.queryByRole("button", { name: "Cambia la chiave" })).not.toBeInTheDocument();
    });

    it("shows the time of the voice against its 2 s (Z6)", async () => {
        routes({
            "GET /api/system/timings": () => ({
                status: 200,
                body: timings({}, { count: 3, median: 1.4, p95: 2.6, within: false }),
            }),
        });
        render(<SystemPage />);

        const voice = await screen.findByLabelText(/Voce, dalla fine della tua frase/);
        expect(
            within(voice).getByText("3 comandi a voce: 1.4 s / 2.6 s; promessa entro 2.0 s")
        ).toBeInTheDocument();
        expect(within(voice).getByText("superata")).toBeInTheDocument();
    });

    it("shows the response times of each kind of request against its promise (Z1)", async () => {
        routes({
            "GET /api/system/timings": () => ({
                status: 200,
                body: timings({
                    instant: timingsRow({
                        count: 4,
                        total_median: 0.1,
                        total_p95: 0.2,
                        visible_median: 0.1,
                        visible_p95: 0.2,
                        target: { visible: 0.3, total: 0.3 },
                        within: true,
                    }),
                    agentic: timingsRow({
                        count: 2,
                        failed: 1,
                        total_median: 80,
                        total_p95: 95,
                        visible_median: 3.2,
                        visible_p95: 6.4,
                        phases_median: { model: 50, critic: 6, tools: 20 },
                        target: { visible: 5, total: null },
                        within: false,
                    }),
                }),
            }),
        });
        render(<SystemPage />);

        const table = await screen.findByRole("table", {
            name: "Tempi delle risposte per tipo di richiesta",
        });
        const instant = within(table).getByRole("row", { name: /Istantanea/ });
        // The first sign and the whole command: the same for an instant command.
        expect(within(instant).getAllByText("0.1 s / 0.2 s")).toHaveLength(2);
        expect(within(instant).getByText("rispettata")).toBeInTheDocument();
        const agentic = within(table).getByRole("row", { name: /Agentica/ });
        expect(within(agentic).getByText("1 min 20 s / 1 min 35 s")).toBeInTheDocument();
        expect(within(agentic).getByText("50 s · 6.0 s · 20 s")).toBeInTheDocument();
        expect(within(agentic).getByText("superata")).toBeInTheDocument();
        expect(within(agentic).getByText(/1 falliti/)).toBeInTheDocument();
        // No data yet: said, not a red badge.
        expect(
            within(within(table).getByRole("row", { name: /Risposta semplice/ })).getByText(
                "nessun dato"
            )
        ).toBeInTheDocument();
    });

    it("writes seconds as people read them", () => {
        expect(seconds(null, "—")).toBe("—");
        expect(seconds(0.25, "—")).toBe("0.3 s");
        expect(seconds(42.4, "—")).toBe("42 s");
        expect(seconds(120, "—")).toBe("2 min");
    });

    it("lists the recent warnings and errors", async () => {
        routes({
            "GET /api/system/logs": () => ({
                status: 200,
                body: {
                    logs: [
                        {
                            at: "2026-11-06T10:00:00",
                            level: "error",
                            logger: "app.voice",
                            message: "Piper failed",
                        },
                        {
                            at: "2026-11-06T09:00:00",
                            level: "warning",
                            logger: "app.home",
                            message: "Broker slow",
                        },
                    ],
                },
            }),
        });
        render(<SystemPage />);

        const list = await screen.findByRole("list", { name: "Avvisi ed errori" });
        expect(
            within(list)
                .getAllByRole("listitem")
                .map((item) => item.textContent)
        ).toEqual([
            expect.stringContaining("Piper failed"),
            expect.stringContaining("Broker slow"),
        ]);
    });
});

/**
 * @file frontend/tests/tools.test.tsx
 * @description Tool settings, local execution and working folders.
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import ToolsPage from "@/app/control-plane/tools/page";
import { disabledValue, riskValue, serversValue, validServer } from "@/lib/api/tools";
import { chooseLanguage } from "@/lib/i18n";

import { stubFetch } from "./helpers";
import { toolsView, putBody } from "./toolFixtures";

beforeEach(() => chooseLanguage("it"));

describe("tool settings helpers", () => {
    it("builds AEHUB_DISABLED_TOOLS and the MCP list", () => {
        expect(disabledValue([], "b", false)).toBe("b");
        expect(disabledValue(["c", "a"], "b", false)).toBe("a,b,c");
        expect(disabledValue(["b"], "b", true)).toBeNull();
        expect(serversValue([" https://a.example/sse ", "", "http://localhost:8931/mcp"])).toBe(
            "https://a.example/sse,http://localhost:8931/mcp"
        );
        expect(serversValue(["", " "])).toBeNull();
        expect(validServer("https://mcp.example.com/sse")).toBe(true);
        expect(validServer("ftp://mcp.example.com")).toBe(false);
        expect(validServer("https://user:pw@mcp.example.com")).toBe(false);
        expect(riskValue({}, "mcp_b_x", "low")).toBe("mcp_b_x=low");
        expect(riskValue({ mcp_b_x: "low" }, "mcp_a_y", "medium")).toBe(
            "mcp_a_y=medium,mcp_b_x=low"
        );
        expect(riskValue({ mcp_b_x: "low" }, "mcp_b_x", "high")).toBeNull();
    });
});

describe("Strumenti", () => {
    it("shows the catalog and switches a tool off", async () => {
        let current = toolsView([], []);
        const fetchMock = stubFetch({
            "GET /api/tools": () => ({ status: 200, body: current }),
            "GET /api/settings": () => ({ status: 200, body: {} }),
            "PUT /api/settings": () => {
                current = toolsView(["execute_shell_script"]);
                return { status: 200, body: {} };
            },
        });

        render(<ToolsPage />);

        expect(await screen.findByText("3 tool attivi su 3")).toBeInTheDocument();
        const sandbox = screen.getByRole("region", { name: "Sandbox" });
        expect(within(sandbox).getByText("rischio alto")).toBeInTheDocument();
        expect(within(sandbox).getByText("chiede sempre approvazione")).toBeInTheDocument();
        expect(screen.getByText("contenuto esterno")).toBeInTheDocument();
        expect(screen.getByText("importale e accendile")).toBeInTheDocument();
        expect(screen.getByText("non installato")).toBeInTheDocument();
        expect(screen.getByText(/Python e shell sono spenti/)).toBeInTheDocument();

        fireEvent.click(screen.getByRole("switch", { name: "execute_shell_script attivo" }));

        expect(
            await screen.findByText("execute_shell_script è spento dalla prossima run.")
        ).toBeInTheDocument();
        expect(putBody(fetchMock, "/api/settings")).toEqual({
            values: { AEHUB_DISABLED_TOOLS: "execute_shell_script" },
        });
        expect(await screen.findByText("2 tool attivi su 3")).toBeInTheDocument();
        expect(
            screen.getByRole("switch", { name: "execute_shell_script spento" })
        ).not.toBeChecked();
    });

    it("saves the skill index and the MCP servers, and cleans stale names", async () => {
        const fetchMock = stubFetch({
            "GET /api/tools": () => ({ status: 200, body: toolsView(["gone_tool"]) }),
            "GET /api/settings": () => ({ status: 200, body: {} }),
            "PUT /api/settings": () => ({ status: 200, body: {} }),
        });

        render(<ToolsPage />);

        expect(await screen.findByText("gone_tool")).toBeInTheDocument();

        fireEvent.click(screen.getByRole("radio", { name: "spento" }));
        fireEvent.change(screen.getByLabelText("Tool per run"), { target: { value: "8" } });
        fireEvent.click(
            within(screen.getByRole("region", { name: "Indice delle skill" })).getByRole("button", {
                name: "Salva",
            })
        );
        await waitFor(() =>
            expect(putBody(fetchMock, "/api/settings")).toEqual({
                values: { AEHUB_TOOL_SELECTION: "off", AEHUB_TOOL_TOP_K: "8" },
            })
        );

        const server = screen.getByLabelText("Server MCP 1");
        fireEvent.change(server, { target: { value: "ftp://mcp.example.com" } });
        expect(screen.getByRole("alert")).toHaveTextContent("Un indirizzo http(s) per riga");
        expect(screen.getByRole("button", { name: "Salva i server" })).toBeDisabled();

        fireEvent.change(server, { target: { value: "https://mcp.example.com/sse" } });
        fireEvent.click(screen.getByRole("button", { name: "Salva i server" }));
        await waitFor(() =>
            expect(putBody(fetchMock, "/api/settings")).toEqual({
                values: { AEHUB_MCP_ALLOWED_SERVERS: "https://mcp.example.com/sse" },
            })
        );

        fireEvent.click(screen.getByRole("button", { name: "Togli dall'elenco" }));
        await waitFor(() =>
            expect(putBody(fetchMock, "/api/settings")).toEqual({
                values: { AEHUB_DISABLED_TOOLS: null },
            })
        );
    });
});

describe("Strumenti, la sandbox senza Docker (ADR-094)", () => {
    it("says Docker is stopped, and nothing when it is ready", async () => {
        const view = toolsView([]);
        view.sandbox = { ...view.sandbox, docker: false, state: "not_running" };
        stubFetch({
            "GET /api/tools": () => ({ status: 200, body: view }),
            "GET /api/settings": () => ({ status: 200, body: {} }),
        });

        const { unmount } = render(<ToolsPage />);

        expect(await screen.findByText("installato ma spento")).toBeInTheDocument();
        expect(screen.getByRole("note")).toHaveTextContent(/Avvia Docker Desktop/);
        expect(screen.getByRole("note")).toHaveTextContent(/fuori dalla sandbox/);
        unmount();

        const ready = toolsView([]);
        ready.sandbox = { ...ready.sandbox, docker: true, state: "ready" };
        stubFetch({
            "GET /api/tools": () => ({ status: 200, body: ready }),
            "GET /api/settings": () => ({ status: 200, body: {} }),
        });
        render(<ToolsPage />);

        expect(await screen.findByText("disponibile")).toBeInTheDocument();
        expect(screen.queryByText(/Docker Desktop/)).not.toBeInTheDocument();
    });
});

describe("Strumenti, Python senza Docker (ADR-095)", () => {
    it("says Python still runs, without Docker, and what it cannot do", async () => {
        const view = toolsView([]);
        view.sandbox = {
            ...view.sandbox,
            python_without_docker: {
                available: true,
                downloaded: false,
                python: "3.14.9",
                memory_mb: 512,
            },
        };
        stubFetch({
            "GET /api/tools": () => ({ status: 200, body: view }),
            "GET /api/settings": () => ({ status: 200, body: {} }),
        });

        render(<ToolsPage />);

        const sandbox = await screen.findByRole("region", { name: "Sandbox Docker" });
        expect(
            within(sandbox).getByText("Python senza Docker").nextElementSibling
        ).toHaveTextContent("acceso (scaricato al primo uso)");
        const note = screen.getByRole("note");
        expect(note).toHaveTextContent(/WebAssembly/);
        expect(note).toHaveTextContent(/senza rete/);
        expect(note).toHaveTextContent(/La shell richiede Docker Desktop/);
        expect(note).not.toHaveTextContent(/Python e shell sono spenti/);
    });

    it("says off, and the Docker help, when it is not available", async () => {
        stubFetch({
            "GET /api/tools": () => ({ status: 200, body: toolsView([]) }),
            "GET /api/settings": () => ({ status: 200, body: {} }),
        });

        render(<ToolsPage />);

        const sandbox = await screen.findByRole("region", { name: "Sandbox Docker" });
        expect(
            within(sandbox).getByText("Python senza Docker").nextElementSibling
        ).toHaveTextContent("spento");
        expect(screen.getByRole("note")).toHaveTextContent(/Python e shell sono spenti/);
    });
});

describe("Strumenti, errori del backend (Z3)", () => {
    it("shows the backend's error beside the field it is about", async () => {
        stubFetch({
            "GET /api/tools": () => ({ status: 200, body: toolsView() }),
            "GET /api/settings": () => ({ status: 200, body: {} }),
            "PUT /api/settings": () => ({
                status: 422,
                body: {
                    detail: {
                        message: "Impostazioni non salvate.",
                        errors: { AEHUB_TOOL_TOP_K: "Scrivi un numero intero da 1 a 50." },
                    },
                },
            }),
        });

        render(<ToolsPage />);

        const perRun = await screen.findByLabelText("Tool per run");
        fireEvent.change(perRun, { target: { value: "8" } });
        const index = screen.getByRole("region", { name: "Indice delle skill" });
        fireEvent.click(within(index).getByRole("button", { name: "Salva" }));

        const error = await within(index).findByRole("alert");
        expect(error).toHaveTextContent("Scrivi un numero intero da 1 a 50.");
        expect(perRun.closest("label")).toContainElement(error);
        expect(perRun).toHaveAttribute("aria-invalid", "true");
        expect(screen.getByText("Impostazioni non salvate.")).toHaveAttribute("role", "status");
    });
});

describe("Strumenti, cartelle degli agenti (F11)", () => {
    it("shows the working folder, adds a folder of yours and removes it", async () => {
        const view = toolsView();
        view.boundaries.directories.push({ path: "D:\\Foto", exists: true, kind: "agent" });
        const fetchMock = stubFetch({
            "GET /api/tools": () => ({ status: 200, body: view }),
            "GET /api/settings": () => ({ status: 200, body: {} }),
            "PUT /api/settings": () => ({ status: 200, body: {} }),
        });

        render(<ToolsPage />);

        expect(await screen.findByText(/cartella di lavoro · esiste/)).toBeInTheDocument();
        expect(screen.getByLabelText("Cartella degli agenti 1")).toHaveValue("D:\\Foto");
        expect(screen.getByRole("button", { name: "Salva le cartelle" })).toBeDisabled();

        fireEvent.click(screen.getByRole("button", { name: "+ aggiungi una cartella" }));
        const second = screen.getByLabelText("Cartella degli agenti 2");
        fireEvent.change(second, { target: { value: "Documenti" } });
        expect(screen.getByRole("alert")).toHaveTextContent(
            "Scrivi il percorso completo di ogni cartella."
        );
        expect(screen.getByRole("button", { name: "Salva le cartelle" })).toBeDisabled();

        fireEvent.change(second, { target: { value: "C:\\Users\\me\\Documents" } });
        fireEvent.click(screen.getByRole("button", { name: "Salva le cartelle" }));
        await waitFor(() =>
            expect(putBody(fetchMock, "/api/settings")).toEqual({
                values: {
                    AEHUB_AGENT_FOLDERS: JSON.stringify(["D:\\Foto", "C:\\Users\\me\\Documents"]),
                },
            })
        );

        fireEvent.click(screen.getByRole("button", { name: "Togli la cartella 1" }));
        fireEvent.click(screen.getByRole("button", { name: "Togli la cartella 1" }));
        fireEvent.click(screen.getByRole("button", { name: "Salva le cartelle" }));
        await waitFor(() =>
            expect(putBody(fetchMock, "/api/settings")).toEqual({
                values: { AEHUB_AGENT_FOLDERS: null },
            })
        );
    });
});

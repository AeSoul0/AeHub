/**
 * @file frontend/tests/mcpTools.test.tsx
 * @description Server discovery, risk changes, sign-in and reconnect on the Tools page.
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import ToolsPage from "@/app/control-plane/tools/page";
import buttons from "@/components/ui/button.module.css";
import { chooseLanguage } from "@/lib/i18n";

import { stubFetch } from "./helpers";
import { toolsView, mcpView, putBody } from "./toolFixtures";

beforeEach(() => chooseLanguage("it"));

describe("Strumenti, server MCP", () => {
    it("shows each server, lowers a tool's risk and reconnects", async () => {
        const confirmation = vi.spyOn(window, "confirm");
        let current = mcpView();
        let refreshed = 0;
        const fetchMock = stubFetch({
            "GET /api/tools": () => ({ status: 200, body: current }),
            "GET /api/settings": () => ({ status: 200, body: {} }),
            "PUT /api/settings": () => {
                current = mcpView({ mcp_notion_search: "low" });
                return { status: 200, body: {} };
            },
            "POST /api/tools/mcp/refresh": () => {
                refreshed += 1;
                return { status: 200, body: { servers: current.mcp.servers } };
            },
        });

        render(<ToolsPage />);

        const card = await screen.findByRole("region", { name: "Server MCP" });
        expect(within(card).getAllByText("chiede sempre approvazione")).toHaveLength(2);

        const status = screen.getByRole("list", { name: "Stato dei server MCP" });
        expect(within(status).getByText("collegato · 2 tool")).toBeInTheDocument();
        expect(within(status).getByText("token nel keyring")).toBeInTheDocument();
        expect(within(status).getByText("non risponde")).toBeInTheDocument();
        expect(within(status).getByText(/All connection attempts failed/)).toBeInTheDocument();

        // The app's own dialog asks, never the browser's grey confirm (point 2).
        const risk = within(card).getByLabelText("Rischio di mcp_notion_search");
        fireEvent.change(risk, { target: { value: "low" } });
        let dialog = screen.getByRole("dialog", {
            name: "Abbassare il rischio di mcp_notion_search?",
        });
        expect(dialog).toHaveTextContent("Potrà essere eseguito senza la tua approvazione.");
        // Cancel has the focus: Enter by mistake changes nothing. Esc closes.
        expect(within(dialog).getByRole("button", { name: "Annulla" })).toHaveFocus();
        fireEvent.keyDown(dialog, { key: "Escape" });
        expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
        expect(putBody(fetchMock, "/api/settings")).toBeUndefined();

        fireEvent.change(risk, { target: { value: "low" } });
        dialog = screen.getByRole("dialog", { name: "Abbassare il rischio di mcp_notion_search?" });
        fireEvent.click(within(dialog).getByRole("button", { name: "Abbassa il rischio" }));
        expect(confirmation).not.toHaveBeenCalled();
        expect(
            await screen.findByText(
                "mcp_notion_search ora è a rischio basso: non chiede più l'approvazione."
            )
        ).toBeInTheDocument();
        expect(putBody(fetchMock, "/api/settings")).toEqual({
            values: { AEHUB_MCP_TOOL_RISK: "mcp_notion_search=low" },
            confirm_mcp_downgrade: true,
        });
        await waitFor(() =>
            expect(within(card).getAllByText("chiede sempre approvazione")).toHaveLength(1)
        );

        fireEvent.click(screen.getByRole("button", { name: "Ricollega" }));
        expect(await screen.findByText("Server MCP ricontrollati.")).toBeInTheDocument();
        expect(refreshed).toBe(1);
    });

    it("signs in to a server that wants it, and out again (ADR-086)", async () => {
        let current = mcpView();
        current.mcp.servers[1] = {
            ...current.mcp.servers[1],
            state: "login",
            error: "This server wants a sign-in.",
        };
        const assign = vi.fn();
        vi.stubGlobal("location", { ...window.location, assign });
        const fetchMock = stubFetch({
            "GET /api/tools": () => ({ status: 200, body: current }),
            "GET /api/settings": () => ({ status: 200, body: {} }),
            "POST /api/tools/mcp/oauth/connect": () => ({
                status: 200,
                body: { url: "http://localhost:9000/authorize?state=s1", signed_in: false },
            }),
            "DELETE /api/tools/mcp/oauth": () => {
                current = mcpView();
                return { status: 200, body: { signed_out: true } };
            },
            "POST /api/tools/mcp/refresh": () => ({
                status: 200,
                body: { servers: current.mcp.servers },
            }),
        });

        const page = render(<ToolsPage />);

        const status = await screen.findByRole("list", { name: "Stato dei server MCP" });
        expect(within(status).getByText("chiede l'accesso")).toBeInTheDocument();
        // Sign in is a plain button: amber is for saving (ADR-108).
        expect(within(status).getByRole("button", { name: "Accedi" })).not.toHaveClass(buttons.go);
        fireEvent.click(within(status).getByRole("button", { name: "Accedi" }));
        await waitFor(() =>
            expect(assign).toHaveBeenCalledWith("http://localhost:9000/authorize?state=s1")
        );
        const connect = fetchMock.mock.calls.find(
            ([url, init]) => String(url).includes("/oauth/connect") && init?.method === "POST"
        );
        expect(JSON.parse(String(connect?.[1]?.body))).toMatchObject({
            url: "http://localhost:9000/mcp",
        });

        // Back from the server's page, signed in: the badge and Esci; Esci forgets the sign-in.
        page.unmount();
        current.mcp.servers[1] = {
            ...current.mcp.servers[1],
            state: "connected",
            error: null,
            signed_in: true,
        };
        render(<ToolsPage />);
        expect(await screen.findByText("accesso fatto")).toBeInTheDocument();
        fireEvent.click(screen.getByRole("button", { name: "Esci" }));
        expect(await screen.findByText("Uscito dal server MCP.")).toBeInTheDocument();
        const signOut = fetchMock.mock.calls.find(([, init]) => init?.method === "DELETE");
        expect(String(signOut?.[0])).toContain(
            "/api/tools/mcp/oauth?url=" + encodeURIComponent("http://localhost:9000/mcp")
        );
        await waitFor(() => expect(screen.queryByText("accesso fatto")).not.toBeInTheDocument());
    });

    it("says what to do when no MCP server answered", async () => {
        stubFetch({
            "GET /api/tools": () => {
                const view = toolsView();
                view.skills.push({
                    name: "mcp",
                    description: "MCP.",
                    version: "1.0.0",
                    source: "mcp",
                    tools: [],
                });
                return { status: 200, body: view };
            },
            "GET /api/settings": () => ({ status: 200, body: {} }),
        });

        render(<ToolsPage />);

        expect(
            await screen.findByText(
                "Nessun server MCP collegato: aggiungilo in Confini, poi Ricollega."
            )
        ).toBeInTheDocument();
        expect(screen.getByText("Nessun server consentito.")).toBeInTheDocument();
        expect(screen.getByRole("button", { name: "Ricollega" })).toBeDisabled();
    });
});

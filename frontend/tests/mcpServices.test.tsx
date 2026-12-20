/**
 * @file frontend/tests/mcpServices.test.tsx
 * @description Tests of the Connections card (ADR-097): connect a service on
 * its own site, the link kept when no browser opened, cancel, reconnect an
 * expired access, disconnect, the Google client guide, the memory-only note,
 * and Connect buttons that are plain, not amber (ADR-108).
 */
import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import McpServicesCard, { validServiceUrl } from "@/components/control-plane/tools/McpServicesCard";
import buttons from "@/components/ui/button.module.css";
import type { Schemas } from "@/lib/api/types";
import { chooseLanguage } from "@/lib/i18n";

import { stubFetch } from "./helpers";

beforeEach(() => {
    chooseLanguage("it");
    vi.restoreAllMocks();
});

type Service = Schemas["McpService"];
type Services = Schemas["McpServices"];

function service(name: string, url: string, extra: Partial<Service> = {}): Service {
    return {
        id: name.toLowerCase(),
        name,
        url,
        client: "",
        status: "off",
        signed_in: false,
        token: false,
        tools: 0,
        error: null,
        signed_in_at: null,
        renews: false,
        expires_at: null,
        protocol: null,
        ...extra,
    };
}

const NOTION = "https://mcp.notion.com/mcp";
const LINEAR = "https://mcp.linear.app/mcp";
const GMAIL = "https://gmailmcp.googleapis.com/mcp/v1self";

function view(services: Service[], extra: Partial<Services> = {}): Services {
    return {
        storage: "keyring",
        google_client: "none",
        redirect_uri: "http://127.0.0.1:43117/api/tools/mcp/oauth/callback",
        google_setup: "https://console.cloud.google.com/auth/overview/personal?clientType=desktop",
        services,
        ...extra,
    };
}

function body(fetchMock: ReturnType<typeof stubFetch>, method: string, path: string): unknown {
    const call = fetchMock.mock.calls.find(
        ([input, init]) =>
            (init?.method ?? "GET") === method && new URL(String(input)).pathname === path
    );
    return call ? JSON.parse(String(call[1]?.body)) : undefined;
}

function stubPendingSignIn(current: () => Services) {
    stubFetch({
        "GET /api/tools/mcp/services": () => ({ status: 200, body: current() }),
        "POST /api/tools/mcp/services/connect": () => ({
            status: 200,
            body: {
                url: NOTION,
                sign_in: "https://mcp.notion.com/authorize?state=s2",
                status: "pending",
            },
        }),
    });
}

describe("Collegamenti", () => {
    it("connects on the service's site and keeps the link when no browser opened", async () => {
        let current = view([service("Notion", NOTION), service("Linear", LINEAR)]);
        const opened = vi.spyOn(window, "open").mockReturnValue(null);
        const fetchMock = stubFetch({
            "GET /api/tools/mcp/services": () => ({ status: 200, body: current }),
            "POST /api/tools/mcp/services/connect": () => {
                current = view([
                    service("Notion", NOTION, { status: "pending" }),
                    service("Linear", LINEAR),
                ]);
                return {
                    status: 200,
                    body: {
                        url: NOTION,
                        sign_in: "https://mcp.notion.com/authorize?state=s1",
                        status: "pending",
                    },
                };
            },
            "POST /api/tools/mcp/services/cancel": () => {
                current = view([service("Notion", NOTION), service("Linear", LINEAR)]);
                return { status: 200, body: { cancelled: true } };
            },
        });

        render(<McpServicesCard />);
        fireEvent.click(await screen.findByRole("button", { name: "Collega Notion" }));

        const waiting = await screen.findByRole("group", { name: "Accedi a Notion nel browser" });
        expect(opened).toHaveBeenCalledWith(
            "https://mcp.notion.com/authorize?state=s1",
            "_blank",
            "noopener"
        );
        expect(body(fetchMock, "POST", "/api/tools/mcp/services/connect")).toMatchObject({
            id: "notion",
        });
        // No browser: the link is there to open again or copy.
        expect(
            within(waiting).getByText("https://mcp.notion.com/authorize?state=s1")
        ).toBeInTheDocument();
        expect(
            within(waiting).getByRole("link", { name: "Apri la pagina di accesso" })
        ).toHaveAttribute("href", "https://mcp.notion.com/authorize?state=s1");
        expect(screen.getByText("in attesa dell'accesso")).toBeInTheDocument();

        // The owner closed the login: Cancel keeps nothing.
        fireEvent.click(within(waiting).getByRole("button", { name: "Annulla" }));
        expect(await screen.findByText("Non è stato collegato nulla.")).toBeInTheDocument();
        expect(body(fetchMock, "POST", "/api/tools/mcp/services/cancel")).toEqual({ url: NOTION });
        expect(
            screen.queryByRole("group", { name: "Accedi a Notion nel browser" })
        ).not.toBeInTheDocument();
    });

    it("reads the state again when the window gets the focus back", async () => {
        let current = view([service("Notion", NOTION)]);
        vi.spyOn(window, "open").mockReturnValue(null);
        const onChange = vi.fn();
        stubPendingSignIn(() => current);

        render(<McpServicesCard onChange={onChange} />);
        fireEvent.click(await screen.findByRole("button", { name: "Collega Notion" }));
        await screen.findByRole("group", { name: "Accedi a Notion nel browser" });

        current = view([
            service("Notion", NOTION, {
                status: "connected",
                signed_in: true,
                renews: true,
                tools: 3,
                protocol: "2026-07-28",
            }),
        ]);
        fireEvent.focus(window);
        expect(await screen.findByText("Notion è collegato.")).toBeInTheDocument();
        expect(
            screen.getByText(/3 strumenti · MCP 2026-07-28 · si rinnova da solo/)
        ).toBeInTheDocument();
        expect(onChange).toHaveBeenCalled();
    });

    it("completes sign-in when focus returns before the waiting panel renders", async () => {
        let current = view([service("Notion", NOTION)]);
        vi.spyOn(window, "open").mockImplementation(() => {
            current = view([service("Notion", NOTION, { status: "connected", signed_in: true })]);
            window.dispatchEvent(new Event("focus"));
            return null;
        });
        stubPendingSignIn(() => current);

        render(<McpServicesCard />);
        fireEvent.click(await screen.findByRole("button", { name: "Collega Notion" }));

        expect(await screen.findByText("Notion è collegato.")).toBeInTheDocument();
        expect(
            screen.queryByRole("group", { name: "Accedi a Notion nel browser" })
        ).not.toBeInTheDocument();
    });

    it("offers Reconnect for an expired or revoked access, and Disconnect", async () => {
        let current = view([
            service("Notion", NOTION, { status: "expired", signed_in: true }),
            service("Linear", LINEAR, {
                status: "connected",
                signed_in: true,
                expires_at: 1_900_000_000,
                tools: 1,
            }),
        ]);
        vi.spyOn(window, "open").mockReturnValue(null);
        const fetchMock = stubFetch({
            "GET /api/tools/mcp/services": () => ({ status: 200, body: current }),
            "POST /api/tools/mcp/services/connect": () => ({
                status: 200,
                body: {
                    url: NOTION,
                    sign_in: "https://mcp.notion.com/authorize?state=s3",
                    status: "pending",
                },
            }),
            "DELETE /api/tools/mcp/services": () => {
                current = view([
                    service("Notion", NOTION, { status: "expired", signed_in: true }),
                    service("Linear", LINEAR),
                ]);
                return { status: 200, body: { disconnected: true } };
            },
        });

        render(<McpServicesCard />);
        expect(await screen.findByText("accesso scaduto o revocato")).toBeInTheDocument();
        // A sign-in ÆHub cannot renew says when it ends.
        expect(screen.getByText(/l'accesso scade/)).toBeInTheDocument();

        fireEvent.click(screen.getByRole("button", { name: "Scollega Linear" }));
        expect(await screen.findByText("Linear è scollegato.")).toBeInTheDocument();
        const removed = fetchMock.mock.calls.find(([, init]) => init?.method === "DELETE");
        expect(String(removed?.[0])).toContain(
            "/api/tools/mcp/services?url=" + encodeURIComponent(LINEAR)
        );

        // Connect and Reconnect are plain buttons: amber is for saving.
        const reconnect = screen.getByRole("button", { name: "Ricollega Notion" });
        expect(reconnect).not.toHaveClass(buttons.go);
        expect(screen.getByRole("button", { name: "Scollega Notion" })).not.toHaveClass(buttons.go);
        fireEvent.click(reconnect);
        expect(
            await screen.findByRole("group", { name: "Accedi a Notion nel browser" })
        ).toBeInTheDocument();
    });

    it("asks for the Google client once, with the guide, then connects", async () => {
        let current = view([service("Gmail", GMAIL, { id: "gmail", client: "google" })]);
        let clientSaved = false;
        vi.spyOn(window, "open").mockReturnValue(null);
        const fetchMock = stubFetch({
            "GET /api/tools/mcp/services": () => ({ status: 200, body: current }),
            "POST /api/tools/mcp/services/connect": () =>
                clientSaved
                    ? {
                          status: 200,
                          body: {
                              url: GMAIL,
                              sign_in: "https://accounts.google.com/o/oauth2/auth?state=g1",
                              status: "pending",
                          },
                      }
                    : { status: 428, body: { detail: "Google vuole prima il tuo client OAuth" } },
            "PUT /api/tools/mcp/services/google-client": () => {
                clientSaved = true;
                current = { ...current, google_client: "stored" };
                return { status: 200, body: { google_client: "stored" } };
            },
        });

        render(<McpServicesCard />);
        expect(
            await screen.findByText(/Google chiede una volta sola un tuo client/)
        ).toBeInTheDocument();
        fireEvent.click(screen.getByRole("button", { name: "Collega Gmail" }));

        const guide = await screen.findByRole("group", { name: "Il tuo client Google" });
        expect(
            within(guide).getByRole("link", { name: "Apri la configurazione di Google" })
        ).toHaveAttribute("href", current.google_setup);
        // A desktop client takes any port: no redirect address to copy.
        expect(within(guide).queryByText(/URI di reindirizzamento/)).not.toBeInTheDocument();
        const save = within(guide).getByRole("button", { name: "Salva e continua" });
        expect(save).toBeDisabled();
        fireEvent.change(within(guide).getByLabelText("ID client"), {
            target: { value: " 123.apps.googleusercontent.com " },
        });
        fireEvent.change(within(guide).getByLabelText("Client secret"), {
            target: { value: "s3cret" },
        });
        fireEvent.click(save);

        expect(
            await screen.findByRole("group", { name: "Accedi a Gmail nel browser" })
        ).toBeInTheDocument();
        expect(body(fetchMock, "PUT", "/api/tools/mcp/services/google-client")).toEqual({
            client_id: "123.apps.googleusercontent.com",
            client_secret: "s3cret",
        });
    });

    it("shows the redirect address for a web client, and says when a sign-in will not last", async () => {
        stubFetch({
            "GET /api/tools/mcp/services": () => ({
                status: 200,
                body: view([service("Gmail", GMAIL, { id: "gmail", client: "google" })], {
                    storage: "memory",
                    google_client: "keys",
                    google_setup:
                        "https://console.cloud.google.com/auth/overview/personal?clientType=web",
                    redirect_uri: "https://aehub.example.com/api/tools/mcp/oauth/callback",
                }),
            }),
        });

        render(<McpServicesCard />);
        expect(
            await screen.findByText(/un accesso dura finché ÆHub resta aperto/)
        ).toBeInTheDocument();
        fireEvent.click(screen.getByRole("button", { name: "Cambia il client Google" }));
        const guide = await screen.findByRole("group", { name: "Il tuo client Google" });
        expect(
            within(guide).getByText("https://aehub.example.com/api/tools/mcp/oauth/callback")
        ).toBeInTheDocument();
        // Keys from the Google card cannot be forgotten here.
        expect(
            screen.queryByRole("button", { name: "Dimentica il client Google" })
        ).not.toBeInTheDocument();
    });

    it("connects a server by address and says why one is refused", async () => {
        vi.spyOn(window, "open").mockReturnValue(null);
        const fetchMock = stubFetch({
            "GET /api/tools/mcp/services": () => ({ status: 200, body: view([]) }),
            "POST /api/tools/mcp/services/connect": () => ({
                status: 502,
                body: { detail: "The service's sign-in did not start: ConnectError" },
            }),
        });

        render(<McpServicesCard />);
        const address = await screen.findByLabelText("Indirizzo del server");
        fireEvent.change(address, { target: { value: "http://mcp.example.com/mcp" } });
        expect(
            screen.getByText("Scrivi un indirizzo che inizia con https://.")
        ).toBeInTheDocument();

        fireEvent.change(address, { target: { value: "https://mcp.example.com/mcp" } });
        const connect = screen.getByRole("button", { name: "Collega" });
        expect(connect).not.toHaveClass(buttons.go);
        fireEvent.click(connect);
        expect(
            await screen.findByText(/Non collegato: The service's sign-in did not start/)
        ).toBeInTheDocument();
        expect(body(fetchMock, "POST", "/api/tools/mcp/services/connect")).toMatchObject({
            url: "https://mcp.example.com/mcp",
        });
    });

    it("says when the connections cannot be read", async () => {
        stubFetch({
            "GET /api/tools/mcp/services": () => ({ status: 500, body: { detail: "boom" } }),
        });
        render(<McpServicesCard />);
        expect(
            await screen.findByText(/Non riesco a leggere i collegamenti: boom/)
        ).toBeInTheDocument();
    });

    it("takes only https addresses", () => {
        expect(validServiceUrl("https://mcp.example.com/mcp")).toBe(true);
        expect(validServiceUrl("http://mcp.example.com/mcp")).toBe(false);
        expect(validServiceUrl("https://user@mcp.example.com")).toBe(false);
        expect(validServiceUrl("https://a.example.com,https://b.example.com")).toBe(false);
    });
});

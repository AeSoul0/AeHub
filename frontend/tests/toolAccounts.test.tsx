/**
 * @file frontend/tests/toolAccounts.test.tsx
 * @description Trash operations and Google account controls on the Tools page.
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import GoogleCard, { type GoogleStatus } from "@/components/control-plane/GoogleCard";
import TrashCard from "@/components/control-plane/TrashCard";
import { chooseLanguage } from "@/lib/i18n";

import { stubFetch } from "./helpers";

beforeEach(() => chooseLanguage("it"));

describe("the trash (N5)", () => {
    it("lists what was deleted, restores an item and empties the rest after a second click", async () => {
        let items = [
            {
                id: "a1",
                original: "C:/Users/me/Documenti/vecchio.txt",
                deleted_at: "2026-11-27T10:00:00+00:00",
                kind: "file",
                size: 2048,
            },
            {
                id: "b2",
                original: "C:/Users/me/Documenti/Foto",
                deleted_at: "2026-11-26T10:00:00+00:00",
                kind: "folder",
                size: 3_000_000,
            },
        ];
        const fetchMock = stubFetch({
            "GET /api/tools/trash": () => ({ status: 200, body: { days: 30, items } }),
            "POST /api/tools/trash/a1/restore": () => {
                items = items.filter((item) => item.id !== "a1");
                return { status: 200, body: { restored: "C:/Users/me/Documenti/vecchio.txt" } };
            },
            "DELETE /api/tools/trash": () => {
                const removed = items.length;
                items = [];
                return { status: 200, body: { removed } };
            },
        });

        render(<TrashCard />);
        const trash = await screen.findByRole("list", { name: "Cestino" });
        expect(
            within(trash).getByText("C:/Users/me/Documenti/Foto (cartella)")
        ).toBeInTheDocument();
        expect(screen.getByText(/resta 30 giorni/)).toBeInTheDocument();

        fireEvent.click(within(trash).getAllByRole("button", { name: "Ripristina" })[0]);
        expect(
            await screen.findByText("Ripristinato: C:/Users/me/Documenti/vecchio.txt")
        ).toBeInTheDocument();

        fireEvent.click(await screen.findByRole("button", { name: "Svuota il cestino" }));
        fireEvent.click(screen.getByRole("button", { name: "Clicca ancora per svuotarlo" }));
        expect(await screen.findByText("1 elementi eliminati per sempre.")).toBeInTheDocument();
        expect(await screen.findByText("Il cestino è vuoto.")).toBeInTheDocument();
        expect(fetchMock.mock.calls.filter(([, init]) => init?.method === "DELETE")).toHaveLength(
            1
        );
    });
});

describe("Google on STRUMENTI (N4)", () => {
    function google(overrides: Partial<GoogleStatus> = {}): GoogleStatus {
        return {
            client_configured: true,
            connected: false,
            account: null,
            token_source: null,
            problem: null,
            redirect_uri: "https://curly.app.github.dev/api/google/callback",
            scopes: [],
            token_to_save: null,
            ...overrides,
        };
    }

    it("explains the client to create, with the redirect address", async () => {
        stubFetch({
            "GET /api/google": () => ({ status: 200, body: google({ client_configured: false }) }),
        });
        render(<GoogleCard />);
        expect(
            await screen.findByText("https://curly.app.github.dev/api/google/callback")
        ).toBeInTheDocument();
        expect(screen.getByText(/GOOGLE_CLIENT_ID e GOOGLE_CLIENT_SECRET/)).toBeInTheDocument();
        expect(screen.queryByRole("button", { name: "Collega Google" })).not.toBeInTheDocument();
    });

    it("connects through Google's page, shows the token once, then disconnects", async () => {
        let status = google();
        const assign = vi.fn();
        vi.stubGlobal("location", {
            ...window.location,
            assign,
            origin: "http://localhost:3000",
            search: "",
            href: "http://localhost:3000/control-plane/tools",
        });
        const fetchMock = stubFetch({
            "GET /api/google": () => ({ status: 200, body: status }),
            "POST /api/google/connect": () => ({
                status: 200,
                body: { url: "https://accounts.google.com/o/oauth2/v2/auth?x=1" },
            }),
            "DELETE /api/google": () => {
                status = google();
                return {
                    status: 200,
                    body: { disconnected: true, remove_secret: "GOOGLE_REFRESH_TOKEN" },
                };
            },
        });

        const { unmount } = render(<GoogleCard />);
        fireEvent.click(await screen.findByRole("button", { name: "Collega Google" }));
        await waitFor(() =>
            expect(assign).toHaveBeenCalledWith("https://accounts.google.com/o/oauth2/v2/auth?x=1")
        );
        const connect = fetchMock.mock.calls.find(([url]) =>
            String(url).endsWith("/api/google/connect")
        );
        expect(JSON.parse(String(connect?.[1]?.body))).toEqual({ origin: "http://localhost:3000" });
        unmount();

        status = google({
            connected: true,
            account: "me@gmail.com",
            token_source: "memory",
            token_to_save: "rt-1",
        });
        render(<GoogleCard />);
        expect(await screen.findByText(/Collegato: me@gmail.com/)).toBeInTheDocument();
        expect(screen.getByRole("textbox", { name: "GOOGLE_REFRESH_TOKEN" })).toHaveValue("rt-1");

        fireEvent.click(screen.getByRole("button", { name: "Scollega" }));
        fireEvent.click(screen.getByRole("button", { name: "Clicca ancora per scollegare" }));
        expect(
            await screen.findByText(/Togli anche il secret GOOGLE_REFRESH_TOKEN/)
        ).toBeInTheDocument();
        expect(
            screen.queryByRole("textbox", { name: "GOOGLE_REFRESH_TOKEN" })
        ).not.toBeInTheDocument();
        vi.unstubAllGlobals();
    });
});

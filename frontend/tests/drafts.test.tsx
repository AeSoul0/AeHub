/**
 * @file frontend/tests/drafts.test.tsx
 * @description The Nucleo's FILES tab (ADR-112): the drafts of this
 * conversation, their preview (text as its source, Markdown formatted, an
 * image as an image, other files not opened), Save to computer (the engine
 * copies it in the desktop app, the browser downloads it elsewhere), Delete
 * in the app's own dialog.
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import DraftsPanel, { useDrafts } from "@/components/nucleo/DraftsPanel";
import type { Schemas } from "@/lib/api/types";
import { chooseLanguage } from "@/lib/i18n";

type DraftList = Schemas["DraftList"];

const LIST: DraftList = {
    drafts: [
        { name: "page.html", size: 2048, modified: 2, kind: "text", mime: "text/plain" },
        { name: "notes.md", size: 120, modified: 1, kind: "text", mime: "text/plain" },
        { name: "chart.png", size: 3 * 1024 * 1024, modified: 0, kind: "image", mime: "image/png" },
        { name: "report.pdf", size: 900, modified: 0, kind: "file", mime: "application/pdf" },
    ],
    downloads: "/home/me/Downloads",
    folders: ["/home/me/Documents"],
};

type Route = (url: URL, init?: RequestInit) => Response;

function stub(routes: Record<string, Route>) {
    const mock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input));
        const key = `${init?.method ?? "GET"} ${decodeURIComponent(url.pathname)}`;
        const route = routes[key];
        if (!route) {
            throw new Error(`Unexpected request: ${key}`);
        }
        return route(url, init);
    });
    vi.stubGlobal("fetch", mock);
    return mock;
}

function json(body: unknown, status = 200): Response {
    return new Response(JSON.stringify(body), {
        status,
        headers: { "Content-Type": "application/json" },
    });
}

function Panel({ conversation = "c-1" }: { conversation?: string }) {
    const files = useDrafts(conversation, 0);
    return <DraftsPanel conversation={conversation} {...files} />;
}

beforeEach(() => {
    chooseLanguage("it");
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
});

describe("Bozze della conversazione", () => {
    it("lists the drafts with their kind and size, and previews them safely", async () => {
        stub({
            "GET /api/conversations/c-1/drafts": () => json(LIST),
            "GET /api/desktop": () => json({ desktop: true, keyring: true }),
            "GET /api/conversations/c-1/drafts/page.html": () =>
                new Response("<script>alert(1)</script><b>bold</b>", {
                    headers: { "Content-Type": "text/plain" },
                }),
            "GET /api/conversations/c-1/drafts/notes.md": () =>
                new Response("# Title\n\n- one", { headers: { "Content-Type": "text/plain" } }),
            "GET /api/conversations/c-1/drafts/chart.png": () =>
                new Response("png", { headers: { "Content-Type": "image/png" } }),
        });
        const created = vi.fn(() => "blob:chart");
        vi.stubGlobal(
            "URL",
            Object.assign(URL, { createObjectURL: created, revokeObjectURL: vi.fn() })
        );
        render(<Panel />);

        expect(await screen.findByText("page.html")).toBeInTheDocument();
        const list = screen.getByRole("list", { name: "Bozze di questa conversazione" });
        expect(within(list).getByText("immagine · 3 MB")).toBeInTheDocument();
        expect(within(list).getByText("file · 1 KB")).toBeInTheDocument();

        const cards = within(list).getAllByRole("listitem");
        // HTML: its source as text, never a page.
        fireEvent.click(within(cards[0]).getByRole("button", { name: "Anteprima" }));
        const source = await within(cards[0]).findByLabelText("Anteprima");
        expect(source.tagName).toBe("PRE");
        expect(source).toHaveTextContent("<script>alert(1)</script><b>bold</b>");
        expect(document.querySelector("script")).toBeNull();
        // Markdown: formatted.
        fireEvent.click(within(cards[1]).getByRole("button", { name: "Anteprima" }));
        expect(await within(cards[1]).findByRole("heading", { name: "Title" })).toBeInTheDocument();
        // An image: shown from memory.
        fireEvent.click(within(cards[2]).getByRole("button", { name: "Anteprima" }));
        expect(await within(cards[2]).findByRole("img", { name: "chart.png" })).toHaveAttribute(
            "src",
            "blob:chart"
        );
        // Anything else: not opened.
        fireEvent.click(within(cards[3]).getByRole("button", { name: "Anteprima" }));
        expect(within(cards[3]).getByText(/Nessuna anteprima/)).toBeInTheDocument();
    });

    it("in the desktop app saves through the engine, in Downloads or a chosen folder", async () => {
        const bodies: unknown[] = [];
        stub({
            "GET /api/conversations/c-1/drafts": () => json(LIST),
            "GET /api/desktop": () => json({ desktop: true, keyring: true }),
            "POST /api/conversations/c-1/drafts/report.pdf/save": (_url, init) => {
                const body = JSON.parse(String(init?.body));
                bodies.push(body);
                return json({
                    path: body.folder
                        ? "/home/me/Documents/report.pdf"
                        : "/home/me/Downloads/report (1).pdf",
                });
            },
        });
        render(<Panel />);

        const save = await screen.findByRole("button", { name: "Salva report.pdf sul computer" });
        await waitFor(() => expect(screen.getByLabelText("Salva in")).toBeInTheDocument());
        expect(
            screen.getByRole("option", { name: "Download (/home/me/Downloads)" })
        ).toBeInTheDocument();
        fireEvent.click(save);
        expect(
            await screen.findByText("Salvato come /home/me/Downloads/report (1).pdf")
        ).toBeInTheDocument();

        fireEvent.change(screen.getByLabelText("Salva in"), {
            target: { value: "/home/me/Documents" },
        });
        fireEvent.click(save);
        expect(
            await screen.findByText("Salvato come /home/me/Documents/report.pdf")
        ).toBeInTheDocument();
        expect(bodies).toEqual([{}, { folder: "/home/me/Documents" }]);
    });

    it("in a browser reaching a server, the browser downloads the draft", async () => {
        stub({
            "GET /api/conversations/_/drafts": () => json({ ...LIST, folders: [] }),
            "GET /api/desktop": () => json({ desktop: false, keyring: false }),
            "GET /api/conversations/_/drafts/notes.md": () =>
                new Response("# Title", { headers: { "Content-Type": "text/plain" } }),
        });
        vi.stubGlobal(
            "URL",
            Object.assign(URL, { createObjectURL: vi.fn(() => "blob:x"), revokeObjectURL: vi.fn() })
        );
        const clicked = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
        render(<Panel conversation="" />);

        fireEvent.click(await screen.findByRole("button", { name: "Salva notes.md sul computer" }));
        expect(await screen.findByText("notes.md scaricato dal browser.")).toBeInTheDocument();
        expect(clicked).toHaveBeenCalledTimes(1);
        expect(screen.queryByLabelText("Salva in")).not.toBeInTheDocument();
    });

    it("deletes a draft in the app's own dialog", async () => {
        let gone = false;
        const confirmSpy = vi.spyOn(window, "confirm");
        stub({
            "GET /api/conversations/c-1/drafts": () =>
                json(gone ? { ...LIST, drafts: LIST.drafts.slice(1) } : LIST),
            "GET /api/desktop": () => json({ desktop: true, keyring: true }),
            "DELETE /api/conversations/c-1/drafts/page.html": () => {
                gone = true;
                return json({ removed: "page.html" });
            },
        });
        render(<Panel />);

        fireEvent.click(await screen.findByRole("button", { name: "Elimina page.html" }));
        const dialog = screen.getByRole("dialog", { name: "Eliminare la bozza page.html?" });
        expect(
            within(dialog).getByText(/una copia già salvata sul computer resta/)
        ).toBeInTheDocument();
        fireEvent.click(within(dialog).getByRole("button", { name: "Elimina" }));
        expect(await screen.findByText("page.html eliminata.")).toBeInTheDocument();
        await waitFor(() => expect(screen.queryByText("page.html")).not.toBeInTheDocument());
        expect(confirmSpy).not.toHaveBeenCalled();
    });

    it("says when there is no draft, and when the drafts cannot be read", async () => {
        stub({
            "GET /api/conversations/c-1/drafts": () => json({ ...LIST, drafts: [] }),
            "GET /api/desktop": () => json({ desktop: true, keyring: true }),
        });
        const { unmount } = render(<Panel />);
        expect(await screen.findByText(/Ancora nessuna bozza/)).toBeInTheDocument();
        unmount();

        stub({
            "GET /api/conversations/c-1/drafts": () => json({ detail: "offline" }, 500),
            "GET /api/desktop": () => json({ desktop: true, keyring: true }),
        });
        render(<Panel />);
        expect(await screen.findByRole("alert")).toHaveTextContent(
            "Non riesco a leggere le bozze:"
        );
    });
});

/**
 * @file frontend/tests/guide.test.tsx
 * @description The GUIDE page (ADR-115): the pages by group, the page with
 * its contents, a link to another page opened in the guide, a search hit
 * leading to its heading, pictures read through the API, the refusal on
 * another computer shown as the backend says it, and the anchors written as
 * the backend writes them.
 */
import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import GuidePage from "@/app/control-plane/guide/page";
import {
    anchors,
    destination,
    picturePath,
    resolvePath,
    slug,
} from "@/components/control-plane/guide/manualLinks";
import type { Schemas } from "@/lib/api/types";
import { chooseLanguage } from "@/lib/i18n";

import { stubFetch, type StubReply } from "./helpers";

type ManualIndex = Schemas["ManualIndex"];
type ManualPage = Schemas["ManualPage"];

const INDEX: ManualIndex = {
    available: true,
    groups: ["user", "general", "developers"],
    pages: [
        {
            path: "user/guide.md",
            group: "user",
            title: "Guida di ÆHub",
            headings: [{ level: 1, text: "Guida di ÆHub", slug: "guida-di-æhub" }],
        },
        { path: "developers/api.md", group: "developers", title: "ÆHub API", headings: [] },
    ],
};

const GUIDE: ManualPage = {
    path: "user/guide.md",
    group: "user",
    title: "Guida di ÆHub",
    text: [
        "# Guida di ÆHub",
        "",
        "Vedi [le API](../developers/api.md#get-apiruns), [il codice](../../backend/main.py) e [il sito](https://example.org).",
        "",
        "<script>alert(1)</script>",
        "",
        "## Perché la voce",
        "",
        "![Lo schermo](../images/screen.png)",
        "",
        "## Perché la voce",
    ].join("\n"),
    headings: [
        { level: 1, text: "Guida di ÆHub", slug: "guida-di-æhub" },
        { level: 2, text: "Perché la voce", slug: "perché-la-voce" },
        { level: 2, text: "Perché la voce", slug: "perché-la-voce-1" },
    ],
};

const API: ManualPage = {
    path: "developers/api.md",
    group: "developers",
    title: "ÆHub API",
    text: "# ÆHub API\n\n## `GET /api/runs`\n\nThe runs.\n",
    headings: [
        { level: 1, text: "ÆHub API", slug: "æhub-api" },
        { level: 2, text: "`GET /api/runs`", slug: "get-apiruns" },
    ],
};

const PAGES: Record<string, ManualPage> = { "user/guide.md": GUIDE, "developers/api.md": API };

function routes(extra: Record<string, (url: URL) => StubReply> = {}) {
    return stubFetch({
        "GET /api/manual": () => ({ body: INDEX }),
        "GET /api/manual/page": (url) => {
            const page = PAGES[url.searchParams.get("path") ?? ""];
            return page
                ? { body: page }
                : { status: 404, body: { detail: "Questa pagina non c'è nella documentazione." } };
        },
        "GET /api/manual/image": () => ({ picture: "png" }),
        ...extra,
    });
}

beforeEach(() => {
    chooseLanguage("it");
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    window.history.replaceState(null, "", "/control-plane/guide/");
    Element.prototype.scrollIntoView = vi.fn();
    window.scrollTo = vi.fn() as unknown as typeof window.scrollTo;
    URL.createObjectURL = vi.fn(() => "blob:picture");
    URL.revokeObjectURL = vi.fn();
});

describe("I link e i titoli della guida", () => {
    it("writes anchors as the backend and GitHub do", () => {
        expect(slug("`GET /api/runs`")).toBe("get-apiruns");
        expect(slug("Perché la voce")).toBe("perché-la-voce");
        expect(slug("Link and **bold**")).toBe("link-and-bold");
        const next = anchors();
        expect([next("Uso"), next("Uso"), next("Uso")]).toEqual(["uso", "uso-1", "uso-2"]);
    });

    it("resolves links inside the folder only", () => {
        expect(resolvePath("user/guide.md", "../developers/api.md")).toBe("developers/api.md");
        expect(resolvePath("user/guide.md", "./faq.md")).toBe("user/faq.md");
        expect(resolvePath("user/guide.md", "../../secret.md")).toBeNull();
        expect(destination("user/guide.md", "#perché")).toEqual({
            kind: "heading",
            anchor: "perché",
        });
        expect(destination("user/guide.md", "../README.md#start")).toEqual({
            kind: "page",
            path: "README.md",
            anchor: "start",
        });
        expect(destination("user/guide.md", "javascript:alert(1)")).toEqual({ kind: "none" });
        expect(destination("user/guide.md", "file:///etc/passwd")).toEqual({ kind: "none" });
        expect(destination("user/guide.md", "../../backend/main.py")).toEqual({ kind: "none" });
        expect(destination("user/guide.md", "https://example.org")).toEqual({
            kind: "web",
            href: "https://example.org",
        });
        expect(picturePath("user/guide.md", "../images/a%20b.png")).toBe("images/a b.png");
        expect(picturePath("user/guide.md", "../images/logo.svg")).toBeNull();
        expect(picturePath("user/guide.md", "https://example.org/x.png")).toBeNull();
    });
});

describe("GUIDA", () => {
    it("opens the first page with its contents, links and pictures, and no HTML", async () => {
        const fetchMock = routes();
        const { container } = render(<GuidePage />);

        const page = await screen.findByTestId("guide-page");
        expect(
            within(page).getByRole("heading", { level: 1, name: "Guida di ÆHub" })
        ).toHaveAttribute("id", "guida-di-æhub");
        const voices = within(page).getAllByRole("heading", { level: 2, name: "Perché la voce" });
        expect(voices.map((heading) => heading.id)).toEqual(["perché-la-voce", "perché-la-voce-1"]);
        expect(container.querySelector("script")).toBeNull();
        expect(within(page).queryByText(/alert\(1\)/)).toBeNull();

        // A file outside the guide stays text; a web page opens in a new tab.
        expect(within(page).getByText("il codice").closest("a")).toBeNull();
        expect(within(page).getByRole("link", { name: "il sito" })).toHaveAttribute(
            "target",
            "_blank"
        );

        // The picture comes from the API, not from a path of the page.
        expect(await within(page).findByRole("img", { name: "Lo schermo" })).toHaveAttribute(
            "src",
            "blob:picture"
        );
        expect(
            fetchMock.mock.calls.some(([input]) =>
                String(input).includes("path=images%2Fscreen.png")
            )
        ).toBe(true);

        const contents = screen.getByRole("navigation", { name: "In questa pagina" });
        expect(
            within(contents)
                .getAllByRole("link")
                .map((link) => link.getAttribute("href"))
        ).toEqual(["#perché-la-voce", "#perché-la-voce-1"]);
    });

    it("opens a linked page of the guide in place, at its heading", async () => {
        routes();
        render(<GuidePage />);
        const page = await screen.findByTestId("guide-page");

        fireEvent.click(within(page).getByRole("link", { name: "le API" }));

        expect(
            await screen.findByRole("heading", { level: 2, name: "GET /api/runs" })
        ).toHaveAttribute("id", "get-apiruns");
        expect(window.location.search).toBe("?page=developers%2Fapi.md");
        expect(window.location.hash).toBe("#get-apiruns");
    });

    it("searches the sections and opens a hit", async () => {
        routes({
            "GET /api/manual/search": (url) => ({
                body: {
                    query: url.searchParams.get("q"),
                    hits: [
                        {
                            path: "developers/api.md",
                            title: "ÆHub API",
                            group: "developers",
                            heading: "`GET /api/runs`",
                            anchor: "get-apiruns",
                            snippet: "The runs.",
                        },
                    ],
                },
            }),
        });
        render(<GuidePage />);
        await screen.findByTestId("guide-page");

        fireEvent.change(screen.getByRole("searchbox", { name: "Cerca nella guida" }), {
            target: { value: "runs" },
        });
        const hit = await screen.findByRole("button", { name: /GET \/api\/runs/ });
        fireEvent.click(hit);

        expect(
            await screen.findByRole("heading", { level: 2, name: "GET /api/runs" })
        ).toBeInTheDocument();
    });

    it("says that nothing matches, never a guess", async () => {
        routes({
            "GET /api/manual/search": (url) => ({
                body: { query: url.searchParams.get("q"), hits: [] },
            }),
        });
        render(<GuidePage />);
        await screen.findByTestId("guide-page");

        fireEvent.change(screen.getByRole("searchbox", { name: "Cerca nella guida" }), {
            target: { value: "zebra" },
        });

        expect(
            await screen.findByText("Nella guida non c'è niente con queste parole.")
        ).toBeInTheDocument();
    });

    it("says when a picture cannot be read", async () => {
        routes({ "GET /api/manual/image": () => ({ status: 404, body: { detail: "no" } }) });
        render(<GuidePage />);

        expect(await screen.findByText("Immagine non disponibile: Lo schermo")).toBeInTheDocument();
    });

    it("opens the page the address names, and says so when it is gone", async () => {
        window.history.replaceState(null, "", "/control-plane/guide/?page=user%2Fmissing.md");
        routes();
        render(<GuidePage />);

        expect(
            await screen.findByText(/Questa pagina non c'è nella documentazione/)
        ).toBeInTheDocument();
    });

    it("shows the backend's refusal on another computer", async () => {
        stubFetch({
            "GET /api/manual": () => ({
                status: 403,
                body: {
                    detail: "La documentazione si apre solo sul computer dove gira ÆHub (127.0.0.1).",
                },
            }),
        });
        render(<GuidePage />);

        expect(await screen.findByRole("alert")).toHaveTextContent("127.0.0.1");
    });

    it("says when the installation has no documentation", async () => {
        stubFetch({
            "GET /api/manual": () => ({ body: { available: false, groups: [], pages: [] } }),
        });
        render(<GuidePage />);

        expect(
            await screen.findByText("La documentazione non è disponibile in questa installazione.")
        ).toBeInTheDocument();
    });
});

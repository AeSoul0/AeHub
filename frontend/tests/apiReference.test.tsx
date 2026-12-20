/**
 * @file frontend/tests/apiReference.test.tsx
 * @description The System API reference loads on demand and documents matching routes.
 */
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import ApiReference from "@/components/control-plane/system/ApiReference";
import { chooseLanguage } from "@/lib/i18n";

import { stubFetch } from "./helpers";

function openSummary(label: string) {
    const summary = screen.getByText(label);
    const container = summary.closest("details")!;
    container.open = true;
    fireEvent(container, new Event("toggle"));
}

describe("System API reference", () => {
    it("lists available methods, combines the dropdown with search, and opens route details", async () => {
        chooseLanguage("en");
        const fetch = stubFetch({
            "GET /openapi.json": () => ({
                body: {
                    paths: {
                        "/api/documents/search": {
                            get: {
                                summary: "Search documents",
                                parameters: [{ name: "q", in: "query", required: true }],
                                responses: { "200": { description: "Matching documents" } },
                            },
                        },
                        "/api/settings": {
                            get: { summary: "Read settings" },
                            put: { summary: "Save settings" },
                        },
                    },
                },
            }),
        });
        render(<ApiReference />);
        expect(fetch).not.toHaveBeenCalled();

        fireEvent.click(screen.getByRole("button", { name: "API documentation" }));
        const search = await screen.findByRole("searchbox", { name: "Search the API" });
        expect(fetch).toHaveBeenCalledTimes(1);
        const method = screen.getByRole("combobox", { name: "HTTP method" });
        expect(screen.getByRole("option", { name: "GET (2)" })).toBeInTheDocument();
        expect(screen.getByRole("option", { name: "PUT (1)" })).toBeInTheDocument();
        expect(screen.queryByRole("option", { name: /DELETE/ })).not.toBeInTheDocument();
        fireEvent.change(method, { target: { value: "get" } });
        expect(screen.queryByText("Save settings")).not.toBeInTheDocument();
        expect(screen.getByText("Read settings")).toBeInTheDocument();
        fireEvent.change(search, { target: { value: "documents" } });
        expect(screen.getByText("/api/documents/search")).toBeInTheDocument();
        expect(screen.queryByText("/api/settings")).not.toBeInTheDocument();

        openSummary("/api/documents/search");
        expect(await screen.findByText("Parameters")).toBeInTheDocument();
        expect(screen.getByText("q")).toBeInTheDocument();
        expect(screen.getByText("Matching documents", { exact: false })).toBeInTheDocument();
        fireEvent.change(method, { target: { value: "put" } });
        expect(screen.getByText("No routes match your search.")).toBeInTheDocument();
    });

    it("opens the schema by its name in the same page and shares the loaded document", async () => {
        chooseLanguage("en");
        const fetch = stubFetch({
            "GET /openapi.json": () => ({
                body: { openapi: "3.1.0", paths: { "/api/settings": { get: {} } } },
            }),
        });
        render(<ApiReference />);
        fireEvent.click(screen.getByRole("button", { name: "OpenAPI schema" }));
        expect(await screen.findByText(/"openapi": "3\.1\.0"/)).toBeVisible();
        fireEvent.click(screen.getByRole("button", { name: "API documentation" }));
        expect(await screen.findByRole("combobox", { name: "HTTP method" })).toBeVisible();
        expect(screen.queryByText(/"openapi": "3\.1\.0"/)).not.toBeInTheDocument();
        expect(fetch).toHaveBeenCalledTimes(1);
    });

    it("shows a retry after the engine fails to load the reference", async () => {
        chooseLanguage("it");
        let failed = false;
        stubFetch({
            "GET /openapi.json": () => {
                if (failed) return { body: { paths: {} } };
                failed = true;
                return { status: 503, body: { detail: "Offline" } };
            },
        });
        render(<ApiReference />);
        fireEvent.click(screen.getByRole("button", { name: "Documentazione API" }));
        expect(await screen.findByRole("alert")).toHaveTextContent("Offline");
        fireEvent.click(screen.getByRole("button", { name: "Riprova" }));
        expect(
            await screen.findByRole("searchbox", { name: "Cerca nell’API" })
        ).toBeInTheDocument();
    });
});

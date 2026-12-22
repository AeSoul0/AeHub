/**
 * @file frontend/tests/documentIndexing.test.tsx
 * @description Z7 (ADR-069): indexing in the background on the DOCUMENTI
 * page. A job already running shows when the page opens, its bar follows
 * the backend, it can be stopped, and the end says what changed.
 */
import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import IndexProgress from "@/components/control-plane/documents/IndexProgress";
import { chooseLanguage } from "@/lib/i18n";

import { stubFetch } from "./helpers";

const REPORT = {
    root: "/work",
    root_exists: true,
    folders: [],
    added: ["a.md", "b.md"],
    updated: [],
    removed: [],
    failed: [],
    unchanged: 0,
    pending: 3,
    truncated: false,
    busy: false,
};

function job(state: string, done: number, extra: Record<string, unknown> = {}) {
    return {
        state,
        done,
        total: 5,
        current: state === "running" ? `file${done}.md` : null,
        started_at: "2026-12-02T10:00:00+00:00",
        finished_at: null,
        report: null,
        error: null,
        ...extra,
    };
}

describe("indexing in the background", () => {
    beforeEach(() => chooseLanguage("it"));

    it("follows a running job and stops it", async () => {
        let current = job("running", 1);
        stubFetch({
            "GET /api/documents/index": () => ({ body: current }),
            "DELETE /api/documents/index": () => {
                current = job("cancelled", 2, { report: REPORT });
                return { body: job("running", 2) };
            },
        });
        const ended: Array<[unknown, string]> = [];

        render(
            <IndexProgress
                disabled={false}
                onFinished={(report, state) => ended.push([report, state])}
                onError={() => undefined}
            />
        );

        expect(await screen.findByText("Indicizzazione: 1 di 5 file")).toBeInTheDocument();
        expect(screen.getByText(/file1\.md/)).toBeInTheDocument();
        expect(screen.getByRole("progressbar")).toHaveAttribute("value", "1");

        current = job("running", 3);
        expect(
            await screen.findByText("Indicizzazione: 3 di 5 file", {}, { timeout: 3000 })
        ).toBeInTheDocument();

        fireEvent.click(screen.getByRole("button", { name: "Ferma l'indicizzazione" }));
        expect(
            await screen.findByRole("button", { name: "Sincronizza ora" }, { timeout: 3000 })
        ).toBeInTheDocument();
        expect(ended).toEqual([[REPORT, "cancelled"]]);
        expect(screen.queryByRole("progressbar")).toBeNull();
    });

    it("starts a job and reports a failure", async () => {
        let current = job("idle", 0);
        stubFetch({
            "GET /api/documents/index": () => ({ body: current }),
            "POST /api/documents/index": () => {
                current = job("failed", 0, { error: "OSError" });
                return { body: job("running", 0) };
            },
        });
        const ended: string[] = [];

        render(
            <IndexProgress
                disabled={false}
                onFinished={(_report, state) => ended.push(state)}
                onError={() => undefined}
            />
        );

        fireEvent.click(await screen.findByRole("button", { name: "Sincronizza ora" }));
        expect(await screen.findByText("Indicizzazione: 0 di 5 file")).toBeInTheDocument();
        expect(
            await screen.findByRole("button", { name: "Sincronizza ora" }, { timeout: 3000 })
        ).toBeInTheDocument();
        expect(ended).toEqual(["failed"]);
    });
});

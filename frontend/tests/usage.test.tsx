/**
 * @file frontend/tests/usage.test.tsx
 * @description USAGE (roadmap point 7): the limits each provider reports and
 * what ÆHub used of each model, with the edge cases said plainly: a price
 * not configured ("prezzo sconosciuto", never the estimate), a plan's model
 * ("nel piano"), a model no chain names any more (provider "non
 * disponibile"), nothing used, an unreadable spending ledger, a failed read
 * and its retry, another period, Read again with the time of the reading.
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import UsagePage from "@/app/control-plane/usage/page";
import { chooseLanguage } from "@/lib/i18n";
import type { Schemas } from "@/lib/api/types";

import { stubFetch, type StubReply } from "./helpers";

type ModelUsage = Schemas["ModelUsage"];

function row(overrides: Partial<ModelUsage>): ModelUsage {
    return {
        provider: "openai",
        model: "gpt-5.5",
        plan: false,
        calls: 3,
        input_tokens: 12000,
        total_tokens: 15000,
        cost: 0.0123,
        priced: true,
        last_at: "2026-12-15T10:30:00+00:00",
        ...overrides,
    };
}

const ROWS: ModelUsage[] = [
    row({}),
    row({ provider: "openrouter", model: "qwen/qwen3", priced: false, cost: 0.5 }),
    row({ provider: "chatgpt", model: "gpt-5.5-codex", plan: true, priced: true, cost: 0 }),
    row({ provider: null, model: "old-model", last_at: null }),
];

function stats(days: number, rows: ModelUsage[] = ROWS, month: number | null = 1.25) {
    return {
        days,
        inferences_per_day: {},
        cost_by_session: {},
        cost_by_role: {},
        cost_by_model: {},
        runs: [],
        failed_tool_calls: { total: 0, by_tool: {} },
        cost_estimated: false,
        budget: { period: "2026-12", month_spent: month, monthly_budget: 30, max_run_cost: 2 },
        efficiency: {},
        usage_by_model: rows,
        read_at: "2026-12-15T11:05:00+00:00",
    };
}

function routes(answer: (url: URL) => StubReply) {
    return stubFetch({
        "GET /api/settings/provider-limits": () => ({ status: 200, body: { providers: [] } }),
        "GET /api/runs/stats": answer,
    });
}

const table = () => screen.getByRole("table");
const cells = (name: string) =>
    within(within(table()).getByText(name).closest("tr") as HTMLElement)
        .getAllByRole("cell")
        .map((cell) => cell.textContent);

beforeEach(() => chooseLanguage("it"));

describe("USAGE", () => {
    it("shows the providers' limits and what each model used, never a guessed price", async () => {
        routes((url) => ({ status: 200, body: stats(Number(url.searchParams.get("days"))) }));
        render(<UsagePage />);

        expect(await screen.findByRole("heading", { name: "UTILIZZO" })).toBeInTheDocument();
        expect(screen.getByRole("region", { name: "Limiti per provider" })).toBeInTheDocument();
        await screen.findByRole("table");

        expect(cells("gpt-5.5")).toEqual([
            "OpenAI",
            "gpt-5.5",
            "3",
            "12.000 / 15.000",
            "$0.0123",
            expect.stringMatching(/15\/12/),
        ]);
        expect(cells("qwen/qwen3")[4]).toBe("prezzo sconosciuto");
        expect(cells("gpt-5.5-codex").slice(0, 1)).toEqual(["Piano ChatGPT"]);
        expect(cells("gpt-5.5-codex")[4]).toBe("nel piano");
        expect(cells("old-model")[0]).toBe("non disponibile");
        expect(cells("old-model")[5]).toBe("non disponibile");
        expect(screen.getByText("Questo mese: $1.25 del budget di $30.00.")).toBeInTheDocument();
        expect(screen.getByText(/^letto alle /)).toBeInTheDocument();
    });

    it("reads another period, and again on request", async () => {
        const fetch = routes((url) => ({
            status: 200,
            body: stats(Number(url.searchParams.get("days"))),
        }));
        render(<UsagePage />);
        await screen.findByRole("table");
        const asked = () =>
            fetch.mock.calls
                .map(([url]) => new URL(String(url)))
                .filter((url) => url.pathname === "/api/runs/stats")
                .map((url) => url.searchParams.get("days"));
        expect(asked()).toEqual(["30"]);

        fireEvent.change(screen.getByLabelText("Periodo"), { target: { value: "7" } });
        await waitFor(() => expect(asked()).toEqual(["30", "7"]));
        expect(await screen.findByRole("heading", { name: /ultimi 7 giorni/ })).toBeInTheDocument();

        fireEvent.click(screen.getByRole("button", { name: "Leggi di nuovo" }));
        await waitFor(() => expect(asked()).toEqual(["30", "7", "7"]));
    });

    it("says when nothing was used and when the month cannot be read", async () => {
        routes(() => ({ status: 200, body: stats(30, [], null) }));
        render(<UsagePage />);
        expect(
            await screen.findByText("In questo periodo nessun modello è stato chiamato.")
        ).toBeInTheDocument();
        expect(screen.queryByRole("table")).toBeNull();
        expect(screen.getByText(/Questo mese: non disponibile/)).toBeInTheDocument();
    });

    it("says why the usage could not be read, and reads it again", async () => {
        let fail = true;
        routes(() =>
            fail
                ? { status: 503, body: { detail: "Database non raggiungibile" } }
                : { status: 200, body: stats(30) }
        );
        render(<UsagePage />);
        expect(await screen.findByText(/Database non raggiungibile/)).toBeInTheDocument();
        expect(screen.getByText(/Non è stato possibile leggere l'utilizzo/)).toBeInTheDocument();
        fail = false;
        fireEvent.click(screen.getByRole("button", { name: "Riprova" }));
        expect(await screen.findByRole("table")).toBeInTheDocument();
    });

    it("speaks English too", async () => {
        chooseLanguage("en");
        routes(() => ({ status: 200, body: stats(30) }));
        render(<UsagePage />);
        expect(await screen.findByRole("heading", { name: "USAGE" })).toBeInTheDocument();
        await screen.findByRole("table");
        expect(cells("qwen/qwen3")[4]).toBe("price unknown");
        expect(cells("gpt-5.5-codex")[4]).toBe("in the plan");
        expect(cells("old-model")[0]).toBe("not available");
    });
});

/**
 * @file frontend/tests/prices.test.tsx
 * @description Where the prices come from (roadmap point 8, ADR-107): the
 * In use column of SETTINGS → Prices (yours, LiteLLM's, the plan's, or
 * "price unknown", never the estimate) and the line about LiteLLM's table
 * (updated, never, offline and unexpected keep the last copy, off), with
 * Update now and its failure.
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import PriceUpdates from "@/components/control-plane/PriceUpdates";
import { PriceTable, priceInUse } from "@/components/control-plane/SettingsPanels";
import type { RoutedModel } from "@/lib/api/settings";
import { chooseLanguage } from "@/lib/i18n";

import { stubFetch } from "./helpers";

const WORDS = {
    yours: "tuo",
    litellm: "LiteLLM",
    inPlan: "nel piano",
    unknownPrice: "prezzo sconosciuto",
};

function model(name: string, price: RoutedModel["price"]): RoutedModel {
    return { model: name, providers: ["openai"], roles: ["architect"], priced: false, price };
}

function catalogState(overrides: Record<string, unknown> = {}) {
    return {
        enabled: true,
        state: "ok",
        updated_at: 1_765_800_000,
        models: 271,
        source_url:
            "https://raw.githubusercontent.com/BerriAI/litellm/main/model_prices_and_context_window.json",
        ...overrides,
    };
}

beforeEach(() => chooseLanguage("it"));

describe("the price in use", () => {
    it("says whose it is, and unknown when there is none", () => {
        expect(priceInUse({ input: 1, output: 2, source: "manual" }, WORDS)).toBe("$1 / $2 · tuo");
        expect(priceInUse({ input: 5, output: 30, source: "litellm" }, WORDS)).toBe(
            "$5 / $30 · LiteLLM"
        );
        expect(priceInUse({ input: null, output: null, source: "plan" }, WORDS)).toBe("nel piano");
        expect(priceInUse({ input: null, output: null, source: null }, WORDS)).toBe(
            "prezzo sconosciuto"
        );
        // From an older backend, or a half answer: unknown, never a number.
        expect(priceInUse(undefined, WORDS)).toBe("prezzo sconosciuto");
        expect(priceInUse({ input: 5, output: null, source: "litellm" }, WORDS)).toBe(
            "prezzo sconosciuto"
        );
    });

    it("is a column of the price table", () => {
        render(
            <PriceTable
                models={[
                    model("gpt-5.5", { input: 5, output: 30, source: "litellm" }),
                    model("qwen3", { input: null, output: null, source: null }),
                ]}
                pricesJson=""
                busy={false}
                onSave={() => undefined}
            />
        );
        expect(screen.getByRole("columnheader", { name: "In uso" })).toBeInTheDocument();
        expect(screen.getByText("$5 / $30 · LiteLLM")).toBeInTheDocument();
        expect(screen.getByText("prezzo sconosciuto")).toBeInTheDocument();
    });
});

describe("prices from LiteLLM", () => {
    it.each([
        [{}, /Prezzi da LiteLLM: aggiornati .+, 271 modelli/],
        [{ state: "never", updated_at: null, models: 0 }, /non ancora scaricati/],
        [{ state: "offline" }, /restano in uso gli ultimi prezzi scaricati/],
        [{ state: "unexpected" }, /non sembrava giusta/],
    ])("says where the prices stand (%o)", async (overrides, line) => {
        stubFetch({
            "GET /api/settings/prices": () => ({ body: catalogState(overrides) }),
        });
        render(<PriceUpdates onUpdated={() => undefined} />);
        expect(await screen.findByText(line)).toBeInTheDocument();
        expect(screen.getByRole("link", { name: "fonte" })).toHaveAttribute(
            "href",
            expect.stringContaining("litellm")
        );
        expect(screen.getByRole("button", { name: "Aggiorna ora" })).toBeInTheDocument();
    });

    it("offers no update when it is off", async () => {
        stubFetch({
            "GET /api/settings/prices": () => ({
                body: catalogState({ enabled: false, state: "off" }),
            }),
        });
        render(<PriceUpdates onUpdated={() => undefined} />);
        expect(await screen.findByText(/sono spenti/)).toBeInTheDocument();
        expect(screen.queryByRole("button")).toBeNull();
    });

    it("updates now, and the table reads the new prices", async () => {
        const fetch = stubFetch({
            "GET /api/settings/prices": () => ({
                body: catalogState({ state: "never", updated_at: null }),
            }),
            "POST /api/settings/prices/refresh": () => ({
                body: catalogState({ models: 300 }),
            }),
        });
        const updated = vi.fn();
        render(<PriceUpdates onUpdated={updated} />);
        fireEvent.click(await screen.findByRole("button", { name: "Aggiorna ora" }));
        expect(await screen.findByText(/300 modelli/)).toBeInTheDocument();
        expect(updated).toHaveBeenCalledTimes(1);
        expect(fetch.mock.calls.filter(([, init]) => init?.method === "POST")).toHaveLength(1);
    });

    it("says why an update failed and keeps the line", async () => {
        stubFetch({
            "GET /api/settings/prices": () => ({ body: catalogState() }),
            "POST /api/settings/prices/refresh": () => ({
                status: 403,
                body: { detail: "Solo un amministratore può cambiare le impostazioni." },
            }),
        });
        const updated = vi.fn();
        render(<PriceUpdates onUpdated={updated} />);
        fireEvent.click(await screen.findByRole("button", { name: "Aggiorna ora" }));
        expect(await screen.findByRole("alert")).toHaveTextContent(/Solo un amministratore/);
        expect(screen.getByText(/271 modelli/)).toBeInTheDocument();
        await waitFor(() => expect(updated).not.toHaveBeenCalled());
    });

    it("stays out of the way when its state cannot be read", async () => {
        stubFetch({ "GET /api/settings/prices": () => ({ status: 500, body: { detail: "no" } }) });
        const { container } = render(<PriceUpdates onUpdated={() => undefined} />);
        await new Promise((resolve) => setTimeout(resolve, 20));
        expect(container).toBeEmptyDOMElement();
    });
});

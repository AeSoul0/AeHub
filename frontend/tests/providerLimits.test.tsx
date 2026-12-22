/**
 * @file frontend/tests/providerLimits.test.tsx
 * @description Limits per provider on SETTINGS (ADR-099): the ChatGPT
 * plan's windows, OpenRouter's credit, Anthropic's rate limits, "not
 * available" said plainly, refused keys, offline, unexpected answers, and
 * Check again.
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import ProviderLimitsCard, {
    type ProviderLimits,
} from "@/components/control-plane/ProviderLimitsCard";
import { chooseLanguage } from "@/lib/i18n";
import LimitsChip from "@/components/nucleo/LimitsChip";

import { stubFetch } from "./helpers";

type Limit = ProviderLimits["providers"][number];

function limit(overrides: Partial<Limit>): Limit {
    return {
        provider: "openai",
        kind: "credit",
        state: "unavailable",
        reason: "no_balance_endpoint",
        balance: null,
        windows: [],
        at: null,
        source: "",
        manage_url: null,
        ...overrides,
    };
}

const PROVIDERS: Limit[] = [
    limit({
        provider: "chatgpt",
        kind: "plan",
        state: "ok",
        reason: "",
        windows: [
            {
                name: "primary",
                used_percent: 40,
                window_minutes: 300,
                resets_in_seconds: 3600,
                limit: null,
                remaining: null,
                resets_at: null,
            },
            {
                name: "secondary",
                used_percent: 10,
                window_minutes: 10080,
                resets_in_seconds: 300000,
                limit: null,
                remaining: null,
                resets_at: null,
            },
        ],
        at: 1_700_000_000,
        source: "headers",
        manage_url: "https://chatgpt.com/settings/usage",
    }),
    limit({
        provider: "anthropic",
        windows: [
            {
                name: "requests",
                used_percent: 2,
                limit: 50,
                remaining: 49,
                window_minutes: null,
                resets_in_seconds: null,
                resets_at: "2026-12-13T15:31:00Z",
            },
        ],
        at: 1_700_000_000,
        source: "anthropic-sdk",
    }),
    limit({ provider: "openai" }),
    limit({
        provider: "openrouter",
        state: "ok",
        reason: "",
        balance: {
            currency: "USD",
            remaining: 12.5,
            limit: 20,
            used: 7.5,
            used_month: 7.5,
            resets: "monthly",
        },
        at: 1_700_000_000,
    }),
];

beforeEach(() => chooseLanguage("en"));
afterEach(() => vi.unstubAllGlobals());

describe("Limits per provider", () => {
    it("shows each provider's limits, and says plainly what is not available", async () => {
        stubFetch({
            "GET /api/settings/provider-limits": () => ({
                status: 200,
                body: { providers: PROVIDERS },
            }),
        });

        render(<ProviderLimitsCard />);

        const plan = await screen.findByRole("group", { name: "ChatGPT plan" });
        expect(
            within(plan).getByRole("progressbar", { name: "5 hours: 60% left" })
        ).toBeInTheDocument();
        expect(
            within(plan).getByRole("progressbar", { name: "Week: 90% left" })
        ).toBeInTheDocument();
        expect(within(plan).getByRole("link", { name: "Manage usage" })).toHaveAttribute(
            "href",
            "https://chatgpt.com/settings/usage"
        );

        const anthropic = screen.getByRole("group", { name: "Anthropic" });
        expect(anthropic).toHaveTextContent("not available");
        expect(anthropic).toHaveTextContent("no official endpoint for the credit left");
        expect(anthropic).toHaveTextContent("Requests per minute · 49 of 50 left");

        expect(screen.getByRole("group", { name: "OpenAI" })).toHaveTextContent(
            "no official endpoint for the credit left"
        );
        expect(screen.getByRole("group", { name: "OpenRouter" })).toHaveTextContent(
            "$12.50 left of $20.00 · $7.50 used · $7.50 this month"
        );
    });

    it("the ChatGPT plan with no reported windows is not available, with the usage page", async () => {
        stubFetch({
            "GET /api/settings/provider-limits": () => ({
                status: 200,
                body: {
                    providers: [
                        limit({
                            provider: "chatgpt",
                            kind: "plan",
                            reason: "no_official_endpoint",
                            manage_url: "https://chatgpt.com/settings/usage",
                        }),
                    ],
                },
            }),
        });

        render(<ProviderLimitsCard />);

        const plan = await screen.findByRole("group", { name: "ChatGPT plan" });
        expect(plan).toHaveTextContent("not available");
        expect(plan).toHaveTextContent("OpenAI gives apps no endpoint");
        expect(within(plan).queryByRole("progressbar")).not.toBeInTheDocument();
    });

    it("tells a refused key, offline and an unexpected answer apart", async () => {
        stubFetch({
            "GET /api/settings/provider-limits": () => ({
                status: 200,
                body: {
                    providers: [
                        limit({ provider: "openrouter", state: "unauthorized", reason: "401" }),
                        limit({ provider: "groq", state: "offline", reason: "ConnectError" }),
                        limit({ provider: "google", state: "unexpected", reason: "shape" }),
                        limit({
                            provider: "chatgpt",
                            state: "signed_out",
                            reason: "subscription_sharing_invalid_user",
                        }),
                    ],
                },
            }),
        });

        render(<ProviderLimitsCard />);

        expect(await screen.findByRole("group", { name: "OpenRouter" })).toHaveTextContent(
            "key refused"
        );
        expect(screen.getByRole("group", { name: "OpenRouter" })).toHaveTextContent(
            "refused or has expired"
        );
        expect(screen.getByRole("group", { name: "Groq" })).toHaveTextContent("Not reachable now");
        expect(screen.getByRole("group", { name: "Google Gemini" })).toHaveTextContent(
            "cannot read"
        );
        expect(screen.getByRole("group", { name: "ChatGPT plan" })).toHaveTextContent(
            "OpenAI ended the sign-in"
        );
    });

    it("says when no provider is in use, and Check again asks the providers again", async () => {
        const fetchMock = stubFetch({
            "GET /api/settings/provider-limits": () => ({ status: 200, body: { providers: [] } }),
        });

        render(<ProviderLimitsCard />);
        expect(await screen.findByText(/No provider in use yet/)).toBeInTheDocument();

        fireEvent.click(screen.getByRole("button", { name: "Check again" }));
        await waitFor(() =>
            expect(
                fetchMock.mock.calls.some(([url]) => String(url).endsWith("?refresh=true"))
            ).toBe(true)
        );
    });

    it("shows the error when the limits cannot be loaded", async () => {
        stubFetch({
            "GET /api/settings/provider-limits": () => ({
                status: 500,
                body: { detail: "boom" },
            }),
        });

        render(<ProviderLimitsCard />);

        expect(await screen.findByRole("alert")).toHaveTextContent("Not loaded:");
    });

    it("speaks Italian", async () => {
        chooseLanguage("it");
        stubFetch({
            "GET /api/settings/provider-limits": () => ({
                status: 200,
                body: { providers: [limit({ provider: "groq" })] },
            }),
        });

        render(<ProviderLimitsCard />);

        expect(await screen.findByRole("group", { name: "Groq" })).toHaveTextContent(
            "non disponibile"
        );
        expect(screen.getByRole("heading", { name: "Limiti per provider" })).toBeInTheDocument();
    });
});

describe("Limits next to the engine status", () => {
    it("keeps plan quotas visible when the settings request fails and closes with Escape", async () => {
        stubFetch({
            "GET /api/settings": () => ({ status: 500, body: {} }),
            "GET /api/settings/provider-limits": () => ({
                status: 200,
                body: { providers: [PROVIDERS[0], limit({ provider: "vibe", kind: "plan" })] },
            }),
        });
        render(<LimitsChip />);
        const toggle = screen.getByText("Limits");
        fireEvent.click(toggle);
        const plan = await screen.findByRole("group", { name: "ChatGPT plan" });
        expect(within(plan).getByRole("progressbar", { name: "5 hours: 60% left" })).toHaveValue(
            60
        );
        expect(screen.getByRole("group", { name: "Mistral plan (Vibe)" })).toHaveTextContent(
            "not available"
        );
        fireEvent.keyDown(toggle, { key: "Escape" });
        expect(toggle.closest("details")).not.toHaveAttribute("open");
    });
});
